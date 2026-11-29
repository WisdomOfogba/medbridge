"""SQLite storage. Writes use BEGIN IMMEDIATE so only one writer runs at a time
(the SQLite equivalent of the PRD's row locks, NFR-03)."""
import os
import sqlite3
from contextlib import contextmanager

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS facilities (
    id INTEGER PRIMARY KEY,
    code TEXT UNIQUE NOT NULL,
    name TEXT NOT NULL,
    city TEXT NOT NULL,
    lat REAL NOT NULL,
    lon REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY,
    username TEXT UNIQUE NOT NULL,
    full_name TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('pharmacist','facility_admin','platform_admin')),
    facility_id INTEGER REFERENCES facilities(id)
);
CREATE TABLE IF NOT EXISTS items (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    unit TEXT NOT NULL,
    controlled INTEGER NOT NULL DEFAULT 0,
    temp_sensitive INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS batches (
    id INTEGER PRIMARY KEY,
    item_id INTEGER NOT NULL REFERENCES items(id),
    facility_id INTEGER NOT NULL REFERENCES facilities(id),
    batch_no TEXT,
    expiry TEXT,
    nafdac_no TEXT,
    storage_ok INTEGER NOT NULL DEFAULT 1,
    packaging_ok INTEGER NOT NULL DEFAULT 1,
    recalled INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','quarantined','disposed')),
    quantity INTEGER NOT NULL CHECK (quantity >= 0),
    reserved INTEGER NOT NULL DEFAULT 0 CHECK (reserved >= 0),
    CHECK (reserved <= quantity)
);
CREATE TABLE IF NOT EXISTS dispensing_records (
    facility_id INTEGER NOT NULL,
    item_id INTEGER NOT NULL,
    day TEXT NOT NULL,
    quantity INTEGER NOT NULL,
    stockout INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (facility_id, item_id, day)
);
CREATE TABLE IF NOT EXISTS facility_item_settings (
    facility_id INTEGER NOT NULL,
    item_id INTEGER NOT NULL,
    lead_time_days INTEGER NOT NULL,
    safety_days INTEGER NOT NULL,
    season_factor REAL NOT NULL DEFAULT 1.0,
    confirmed_incoming INTEGER NOT NULL DEFAULT 0,
    qty_per_case INTEGER,
    PRIMARY KEY (facility_id, item_id)
);
CREATE TABLE IF NOT EXISTS weather_daily (
    city TEXT NOT NULL,
    day TEXT NOT NULL,
    tmax REAL, tmin REAL, rh_min REAL, precip REAL, dust REAL,
    source TEXT NOT NULL,
    fetched_at TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (city, day, source)
);
CREATE TABLE IF NOT EXISTS news_signals (
    id INTEGER PRIMARY KEY,
    headline TEXT NOT NULL,
    source TEXT NOT NULL,
    city TEXT NOT NULL,
    signal TEXT NOT NULL,
    uplift_pct REAL,
    start_day TEXT NOT NULL,
    end_day TEXT NOT NULL,
    simulated INTEGER NOT NULL DEFAULT 1,
    created_by INTEGER,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS alert_actions (
    id INTEGER PRIMARY KEY,
    facility_id INTEGER NOT NULL,
    item_id INTEGER NOT NULL,
    action TEXT NOT NULL CHECK (action IN ('acknowledged','dismissed','drafted_order')),
    reason TEXT,
    user_id INTEGER,
    at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS procurement_drafts (
    id INTEGER PRIMARY KEY,
    facility_id INTEGER NOT NULL,
    item_id INTEGER NOT NULL,
    shortfall INTEGER NOT NULL,
    text TEXT NOT NULL,
    created_by INTEGER,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS agent_runs (
    id INTEGER PRIMARY KEY,
    user_id INTEGER,
    facility_id INTEGER,
    goal TEXT,
    steps_json TEXT,
    outcome TEXT,
    at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS audit_events (
    id INTEGER PRIMARY KEY,
    at TEXT NOT NULL DEFAULT (datetime('now')),
    user_id INTEGER,
    actor TEXT NOT NULL DEFAULT 'user',
    action TEXT NOT NULL,
    entity TEXT,
    entity_id INTEGER,
    detail TEXT
);
-- NFR-05: history is append-only.
CREATE TRIGGER IF NOT EXISTS audit_no_update BEFORE UPDATE ON audit_events
BEGIN SELECT RAISE(ABORT, 'audit_events is append-only'); END;
CREATE TRIGGER IF NOT EXISTS audit_no_delete BEFORE DELETE ON audit_events
BEGIN SELECT RAISE(ABORT, 'audit_events is append-only'); END;
"""


class Conn(sqlite3.Connection):
    """sqlite3 connection that can carry small attributes (e.g. facility ids in tests)."""


def connect(path: str | None = None) -> sqlite3.Connection:
    path = path or config.DB_PATH
    if path != ":memory:":
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    conn = sqlite3.connect(path, isolation_level=None, check_same_thread=False, timeout=10, factory=Conn)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)


@contextmanager
def tx(conn: sqlite3.Connection):
    """Exclusive write transaction: all-or-nothing, one writer at a time."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    else:
        conn.execute("COMMIT")


def audit(conn, action: str, entity: str | None = None, entity_id: int | None = None,
          detail: str | None = None, user_id: int | None = None, actor: str = "user") -> None:
    conn.execute(
        "INSERT INTO audit_events (user_id, actor, action, entity, entity_id, detail) VALUES (?,?,?,?,?,?)",
        (user_id, actor, action, entity, entity_id, detail),
    )
