-- SQLite schema for the monitoring store. Instants are UTC text 'YYYY-MM-DDTHH:MM:SSZ'.
-- Money is stored as integer cents. Business dates are local dates 'YYYY-MM-DD'.

CREATE TABLE IF NOT EXISTS required_regions (
    region TEXT PRIMARY KEY
);

-- Every log line ever accepted. event_id makes re-delivery idempotent.
CREATE TABLE IF NOT EXISTS events (
    event_id      TEXT PRIMARY KEY,
    received_at   TEXT NOT NULL,
    emitted_at    TEXT NOT NULL,
    type          TEXT NOT NULL,
    business_date TEXT,
    payload       TEXT NOT NULL,
    applied_seq   INTEGER NOT NULL
);

-- Business dates the monitor is responsible for.
CREATE TABLE IF NOT EXISTS tracked_dates (
    business_date TEXT PRIMARY KEY
);

-- Source manifest: what the upstream system says it sent, per region.
CREATE TABLE IF NOT EXISTS manifests (
    business_date       TEXT NOT NULL,
    region              TEXT NOT NULL,
    expected_rows       INTEGER NOT NULL CHECK (expected_rows >= 0),
    control_total_cents INTEGER NOT NULL,
    received_at         TEXT NOT NULL,
    PRIMARY KEY (business_date, region)
);

-- One row per loaded partition. A reload replaces the partition.
CREATE TABLE IF NOT EXISTS partitions (
    business_date TEXT NOT NULL,
    region        TEXT NOT NULL,
    load_id       TEXT NOT NULL,
    loaded_at     TEXT NOT NULL,
    PRIMARY KEY (business_date, region)
);

-- Loaded rows. Deliberately no UNIQUE on order_id: duplicates must be stored
-- so the uniqueness check can see them.
CREATE TABLE IF NOT EXISTS sales (
    business_date TEXT NOT NULL,
    region        TEXT NOT NULL,
    load_id       TEXT NOT NULL,
    line_no       INTEGER NOT NULL,
    order_id      TEXT,
    order_ts_utc  TEXT,
    amount_cents  INTEGER,
    customer_id   TEXT,
    PRIMARY KEY (load_id, line_no)
);
CREATE INDEX IF NOT EXISTS sales_by_partition ON sales (business_date, region);

-- Upstream "job finished" signals. Repeats are kept; only the first matters for freshness.
CREATE TABLE IF NOT EXISTS success_markers (
    event_id      TEXT PRIMARY KEY,
    business_date TEXT NOT NULL,
    run_id        TEXT NOT NULL,
    received_at   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS incidents (
    incident_id   TEXT PRIMARY KEY,
    dataset       TEXT NOT NULL,
    business_date TEXT NOT NULL,
    seq           INTEGER NOT NULL,
    status        TEXT NOT NULL CHECK (status IN ('open', 'resolved')),
    opened_at     TEXT NOT NULL,
    resolved_at   TEXT,
    causes        TEXT NOT NULL,
    UNIQUE (dataset, business_date, seq)
);

CREATE TABLE IF NOT EXISTS incident_log (
    incident_id TEXT NOT NULL,
    at          TEXT NOT NULL,
    action      TEXT NOT NULL,
    detail      TEXT NOT NULL
);

-- Local outbox. Nothing is sent anywhere; the UNIQUE key is the alert dedup rule.
CREATE TABLE IF NOT EXISTS alerts (
    incident_id TEXT NOT NULL,
    kind        TEXT NOT NULL CHECK (kind IN ('opened', 'resolved')),
    at          TEXT NOT NULL,
    message     TEXT NOT NULL,
    UNIQUE (incident_id, kind)
);
