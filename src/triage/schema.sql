CREATE TABLE feeders (
    feeder_id  TEXT PRIMARY KEY,
    substation TEXT NOT NULL,
    area       TEXT NOT NULL
);

CREATE TABLE transformers (
    transformer_id TEXT PRIMARY KEY,
    feeder_id      TEXT NOT NULL REFERENCES feeders
);

CREATE TABLE meters (
    meter_id       TEXT PRIMARY KEY,
    transformer_id TEXT NOT NULL REFERENCES transformers
);

-- No customer names, phones or addresses are stored.
CREATE TABLE accounts (
    account_id TEXT PRIMARY KEY,
    meter_id   TEXT NOT NULL REFERENCES meters
);

-- asset_id points at feeders or transformers, depending on asset_type.
CREATE TABLE outages (
    outage_id           TEXT PRIMARY KEY,
    asset_type          TEXT NOT NULL CHECK (asset_type IN ('feeder', 'transformer')),
    asset_id            TEXT NOT NULL,
    kind                TEXT NOT NULL CHECK (kind IN ('planned', 'unplanned')),
    status              TEXT NOT NULL CHECK (status IN ('scheduled', 'active', 'restored')),
    started_at          TEXT NOT NULL,
    expected_restore_at TEXT,
    restored_at         TEXT,
    cause               TEXT NOT NULL,
    CHECK ((status = 'restored') = (restored_at IS NOT NULL))
);

CREATE TABLE work_orders (
    work_order_id TEXT PRIMARY KEY,
    asset_type    TEXT NOT NULL CHECK (asset_type IN ('feeder', 'transformer')),
    asset_id      TEXT NOT NULL,
    outage_id     TEXT REFERENCES outages,
    status        TEXT NOT NULL CHECK (status IN ('open', 'in_progress', 'completed', 'cancelled')),
    priority      TEXT NOT NULL CHECK (priority IN ('P1', 'P2', 'P3', 'P4')),
    created_at    TEXT NOT NULL,
    completed_at  TEXT,
    description   TEXT NOT NULL,
    CHECK ((status = 'completed') = (completed_at IS NOT NULL))
);

CREATE TABLE meter_telemetry (
    meter_id TEXT NOT NULL REFERENCES meters,
    ts       TEXT NOT NULL,
    event    TEXT NOT NULL CHECK (event IN ('reading', 'last_gasp', 'power_restored')),
    voltage  REAL,
    PRIMARY KEY (meter_id, ts, event)
);

CREATE INDEX outages_by_asset ON outages (asset_type, asset_id);
CREATE INDEX work_orders_by_asset ON work_orders (asset_type, asset_id);
