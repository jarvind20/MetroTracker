"""Database tables. All times are Unix seconds (UTC) unless named otherwise."""
import sqlite3

SCHEMA = """
CREATE TABLE IF NOT EXISTS schedule (
    trip_id TEXT, stop_id TEXT, route_id TEXT,
    station TEXT, direction INTEGER,
    arrival_offset INTEGER,           -- seconds after the start of the service day
    PRIMARY KEY (trip_id, stop_id)
) WITHOUT ROWID;

-- One row per train per stop. Each poll overwrites the prediction, so the
-- last one written before the train arrives is our estimate of the arrival.
CREATE TABLE IF NOT EXISTS arrivals (
    service_date TEXT, trip_id TEXT, stop_id TEXT,
    route_id TEXT, station TEXT, direction INTEGER,
    scheduled INTEGER,
    predicted INTEGER,
    first_seen INTEGER, last_seen INTEGER,
    PRIMARY KEY (service_date, trip_id, stop_id)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS arrivals_scheduled ON arrivals (scheduled);

-- Every trip seen, including canceled and unscheduled ones with no delay value.
CREATE TABLE IF NOT EXISTS trips (
    service_date TEXT, trip_id TEXT, route_id TEXT, relationship TEXT,
    first_seen INTEGER, last_seen INTEGER,
    PRIMARY KEY (service_date, trip_id)
) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS incidents (
    incident_id TEXT, date_updated TEXT, type TEXT, lines TEXT, description TEXT,
    first_seen INTEGER, last_seen INTEGER,
    PRIMARY KEY (incident_id, date_updated)
);

CREATE TABLE IF NOT EXISTS weather (
    observed_at TEXT PRIMARY KEY, temp_c REAL, wind_kmh REAL,
    precip_mm_last_hour REAL, conditions TEXT
);

-- One row per fetch, so gaps in the data can be told apart from quiet service.
CREATE TABLE IF NOT EXISTS polls (
    at INTEGER, source TEXT, ok INTEGER, rows INTEGER, error TEXT
);
"""


def connect(path):
    conn = sqlite3.connect(path, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.executescript(SCHEMA)
    return conn
