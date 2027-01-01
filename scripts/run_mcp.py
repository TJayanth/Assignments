"""Serve the four record lookups over MCP on stdio. An MCP client starts this script."""
import argparse
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import anyio  # noqa: E402

from generate_data import DEFAULT_DB  # noqa: E402
from triage import mcp_server  # noqa: E402
from triage.tools import Records  # noqa: E402

TIME_FORMAT = "%Y-%m-%dT%H:%M"


def report_time(text):
    """Records compares times as text, so only one layout is let through."""
    try:
        return datetime.strptime(text, TIME_FORMAT).isoformat(timespec="minutes")
    except ValueError:
        raise argparse.ArgumentTypeError("the report time must look like 2026-11-12T18:40") from None


def parse(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reported-at", required=True, type=report_time,
                        help="time the lookups are read at, for example 2026-11-12T18:40")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    args = parser.parse_args(argv)
    if not args.db.is_file():
        parser.error(f"{args.db} is missing: run scripts/generate_data.py first")
    return args


def main():
    args = parse()
    anyio.run(mcp_server.serve, Records(args.db, args.reported_at))


if __name__ == "__main__":
    main()
