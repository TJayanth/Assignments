"""Build the synthetic operations database. The same seed gives the same data."""

import argparse
import json
import random
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = ROOT / "src" / "triage" / "schema.sql"
CASES = ROOT / "data" / "cases.json"
DEFAULT_DB = ROOT / "generated" / "ops.db"
DEFAULT_SEED = 42

FEEDER_COUNT = 32
TRANSFORMERS_PER_FEEDER = 2
METERS_PER_TRANSFORMER = 5
PAST_OUTAGE_COUNT = 12

SUBSTATIONS = ["Northgate", "Riverside", "Hillview", "Eastfield"]
CAUSES = ["tree contact on overhead line", "blown fuse", "cable fault", "equipment failure"]


def load_cases(path=CASES):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def transformer_id(feeder_id, index=0):
    # Numbering chosen so that the first transformer on F-17 is TX-221.
    return f"TX-{221 + TRANSFORMERS_PER_FEEDER * (int(feeder_id[2:]) - 17) + index}"


def fmt(moment):
    return moment.isoformat(timespec="minutes")


def scenarios_by_feeder(cases):
    return {c["scenario"]["feeder"]: c["scenario"] for c in cases if c["scenario"]}


def build_topology(db, rng, cases):
    """Insert feeders, transformers, meters and accounts; return (meter, transformer, feeder)."""
    fixed_meters, fixed_accounts, reserved = {}, {}, set()
    for case in cases:
        if case["image_truth"] and case["image_truth"]["meter_id"]:
            reserved.add(case["image_truth"]["meter_id"])
        scenario = case["scenario"]
        if not scenario:
            continue
        names = [scenario["meter_id"], scenario.get("neighbour_meter_id")]
        fixed_meters[transformer_id(scenario["feeder"])] = [n for n in names if n]
        reserved.update(n for n in names if n)
        if scenario.get("account_id"):
            fixed_accounts[scenario["meter_id"]] = scenario["account_id"]

    meter_total = FEEDER_COUNT * TRANSFORMERS_PER_FEEDER * METERS_PER_TRANSFORMER
    meter_pool = [n for n in range(10000, 100000) if f"MTR-{n}" not in reserved]
    account_pool = [n for n in range(10000, 100000) if f"ACC-{n}" not in fixed_accounts.values()]
    meter_ids = iter(f"MTR-{n}" for n in rng.sample(meter_pool, meter_total))
    account_ids = iter(f"ACC-{n}" for n in rng.sample(account_pool, meter_total))

    meters = []
    for f in range(1, FEEDER_COUNT + 1):
        feeder = f"F-{f:02d}"
        substation = SUBSTATIONS[(f - 1) % len(SUBSTATIONS)]
        db.execute("INSERT INTO feeders VALUES (?, ?, ?)",
                   (feeder, substation, f"{substation} Zone {(f - 1) // len(SUBSTATIONS) + 1}"))
        for t in range(TRANSFORMERS_PER_FEEDER):
            transformer = transformer_id(feeder, t)
            db.execute("INSERT INTO transformers VALUES (?, ?)", (transformer, feeder))
            named = fixed_meters.get(transformer, [])
            for m in range(METERS_PER_TRANSFORMER):
                meter = named[m] if m < len(named) else next(meter_ids)
                db.execute("INSERT INTO meters VALUES (?, ?)", (meter, transformer))
                db.execute("INSERT INTO accounts VALUES (?, ?)",
                           (fixed_accounts.get(meter) or next(account_ids), meter))
                meters.append((meter, transformer, feeder))
    return meters


def telemetry_rows(rng, at, meter, transformer, feeder, scenario):
    """Readings every 15 minutes from 12:00 to 20:00, with the scenario's power losses applied."""
    def reading(moment):
        return (meter, moment, "reading", round(rng.uniform(226.0, 238.0), 1))

    first = at("12:00") + timedelta(minutes=rng.randrange(15))
    rows = [reading(first + timedelta(minutes=15 * i)) for i in range(32)]
    if not scenario:
        return rows

    def lose_power(since, until=None):
        kept = [r for r in rows if r[1] < since or (until and r[1] >= until)]
        kept.append((meter, since, "last_gasp", None))
        if until:
            kept.append((meter, until, "power_restored", None))
        return kept

    for outage in scenario.get("outages", []):
        covered = outage.get("asset", "feeder") == "feeder" or transformer == transformer_id(feeder)
        if covered and outage.get("telemetry", True):
            until = at(outage["to"]) + timedelta(minutes=1) if "to" in outage else None
            # An outage that began before the data window has its last gasp outside it.
            rows = lose_power(at(outage["from"]), until)

    for change in scenario.get("telemetry", []):
        in_scope = (meter == scenario["meter_id"] if change["scope"] == "meter"
                    else transformer == transformer_id(feeder))
        if not in_scope:
            continue
        if "lost_at" in change:
            rows = lose_power(at(change["lost_at"]))
        else:
            last = at(change["last_reading"])
            # Drop readings closer to the last one than the 15-minute interval.
            earlier = last - timedelta(minutes=15)
            rows = [r for r in rows
                    if r[1] < last and (r[2] != "reading" or r[1] <= earlier)] + [reading(last)]
    return rows


def build_records(db, at, cases):
    for case in cases:
        scenario = case["scenario"] or {}

        def asset(record):
            kind = record.get("asset", "feeder")
            return kind, (scenario["feeder"] if kind == "feeder"
                          else transformer_id(scenario["feeder"]))

        def when(record, key):
            return fmt(at(record[key])) if key in record else None

        for o in scenario.get("outages", []):
            db.execute("INSERT INTO outages VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                       (o["id"], *asset(o), o.get("kind", "unplanned"), o["status"], when(o, "from"),
                        when(o, "expected_restore"), when(o, "to"),
                        o.get("cause", "tree contact on overhead line")))
        for w in scenario.get("work_orders", []):
            kind, asset_id = asset(w)
            db.execute("INSERT INTO work_orders VALUES (?, ?, ?, ?, ?, 'P2', ?, ?, ?)",
                       (w["id"], kind, asset_id, w.get("outage"), w["status"], when(w, "created"),
                        when(w, "completed"), f"Restore supply on {kind} {asset_id}"))


def build_history(db, rng, day, cases):
    """Older, closed records on feeders that no case uses."""
    used = scenarios_by_feeder(cases)
    spare = [f"F-{f:02d}" for f in range(1, FEEDER_COUNT + 1) if f"F-{f:02d}" not in used]
    for i in range(PAST_OUTAGE_COUNT):
        feeder = rng.choice(spare)
        start = day - timedelta(days=rng.randrange(7, 43)) + timedelta(minutes=rng.randrange(1440))
        end = start + timedelta(minutes=rng.randrange(30, 241))
        cause = rng.choice(CAUSES)
        outage_id = f"OUT-{801 + i}"
        db.execute("INSERT INTO outages VALUES (?, 'feeder', ?, 'unplanned', 'restored', ?, ?, ?, ?)",
                   (outage_id, feeder, fmt(start), fmt(end), fmt(end), cause))
        db.execute("INSERT INTO work_orders VALUES (?, 'feeder', ?, ?, 'completed', ?, ?, ?, ?)",
                   (f"WO-{4001 + i}", feeder, outage_id, rng.choice(["P2", "P3"]),
                    fmt(start + timedelta(minutes=5)), fmt(end),
                    f"Repair {cause} on feeder {feeder}"))


def generate(db_path=DEFAULT_DB, seed=DEFAULT_SEED, cases_path=CASES):
    spec = load_cases(cases_path)
    cases = spec["cases"]
    day = datetime.fromisoformat(spec["date"])

    def at(clock):
        hour, minute = map(int, clock.split(":"))
        return day + timedelta(hours=hour, minutes=minute)

    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    db_path.unlink(missing_ok=True)
    rng = random.Random(seed)
    scenarios = scenarios_by_feeder(cases)

    with closing(sqlite3.connect(db_path)) as db:
        db.execute("PRAGMA foreign_keys = ON")
        db.executescript(SCHEMA.read_text(encoding="utf-8"))
        for meter, transformer, feeder in build_topology(db, rng, cases):
            rows = telemetry_rows(rng, at, meter, transformer, feeder, scenarios.get(feeder))
            db.executemany("INSERT INTO meter_telemetry VALUES (?, ?, ?, ?)",
                           [(m, fmt(ts), event, volts) for m, ts, event, volts in rows
                            if ts >= at("12:00")])
        build_records(db, at, cases)
        build_history(db, rng, day, cases)
        db.commit()
    return db_path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    args = parser.parse_args()

    path = generate(args.db, args.seed)
    with closing(sqlite3.connect(path)) as db:
        for table in ("feeders", "transformers", "meters", "accounts",
                      "outages", "work_orders", "meter_telemetry"):
            count = db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            print(f"{table:16}{count:>7}")
    print(f"Written to {path} (seed {args.seed})")

    from render_images import DEFAULT_OUT, render  # here because render_images imports this module
    print(f"{len(render())} images written to {DEFAULT_OUT}")


if __name__ == "__main__":
    main()
