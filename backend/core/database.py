"""
SQLite database layer for DuCheck.

Design goals:
    - Safe concurrent reads while writes are serialised (WAL journal + a
      process-wide write lock).
    - Snappy queries on the `duplicate_records` grid even for large sessions,
      via covering indexes on the common filter / sort columns.
    - A single connection is opened per context-manager entry; reads run in
      parallel, writes are guarded by the module-level lock.

Tables:
    users             : application users (auth)
    audit_log         : append-only action log
    upload_sessions   : each batch upload / processing run
    source_files      : files tracked per upload session
    combined_records  : full aggregated input dataset (one row per input record)
    duplicate_records : the persistent, editable duplicate records table
"""
from __future__ import annotations

import os
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Iterator, Optional

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
DB_PATH = os.environ.get(
    "DUCHECK_DB_PATH",
    os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "ducheck.db",
    ),
)

# Writes are serialised with this lock to avoid SQLite "database is locked"
# errors when multiple workers call db_write() at the same time. Reads can
# run in parallel thanks to WAL journaling.
_write_lock = threading.Lock()


# ---------------------------------------------------------------------------
# Connection helpers
# ---------------------------------------------------------------------------
def _connect() -> sqlite3.Connection:
    """Create a fresh SQLite connection tuned for mixed read/write workloads."""
    conn = sqlite3.connect(
        DB_PATH,
        timeout=30.0,
        isolation_level=None,       # we control transactions manually
        check_same_thread=False,    # safe because of _write_lock
    )
    conn.row_factory = sqlite3.Row
    # --- PRAGMAs chosen for responsiveness ----------------------------------
    # WAL journaling lets readers proceed while a writer holds the lock.
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    conn.execute("PRAGMA busy_timeout=10000;")
    conn.execute("PRAGMA cache_size=-65536;")      # ~64 MB page cache
    conn.execute("PRAGMA mmap_size=268435456;")    # 256 MB memory-mapped I/O
    conn.execute("PRAGMA temp_store=MEMORY;")
    return conn


@contextmanager
def db_read() -> Iterator[sqlite3.Connection]:
    """Context manager for read-only operations."""
    conn = _connect()
    try:
        yield conn
    finally:
        conn.close()


@contextmanager
def db_write() -> Iterator[sqlite3.Connection]:
    """Context manager for write operations.

    Writes across threads are serialised behind a module-level lock; inside
    the lock an IMMEDIATE transaction is opened so we either commit or roll
    back cleanly. The `conn.in_transaction` guard protects us from attempting
    to COMMIT / ROLLBACK a transaction that was auto-closed by executescript.
    """
    with _write_lock:
        conn = _connect()
        try:
            conn.execute("BEGIN IMMEDIATE;")
            yield conn
            if conn.in_transaction:
                conn.execute("COMMIT;")
        except Exception:
            try:
                if conn.in_transaction:
                    conn.execute("ROLLBACK;")
            except Exception:
                pass
            raise
        finally:
            conn.close()


# ---------------------------------------------------------------------------
# Schema
# ---------------------------------------------------------------------------
_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT NOT NULL UNIQUE,
    email         TEXT,
    password_hash TEXT NOT NULL,
    role          TEXT NOT NULL DEFAULT 'user',
    created_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    last_login_at TEXT
);

CREATE TABLE IF NOT EXISTS audit_log (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    ts        TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    user_id   INTEGER,
    username  TEXT,
    action    TEXT NOT NULL,
    entity    TEXT,
    entity_id TEXT,
    details   TEXT
);
CREATE INDEX IF NOT EXISTS audit_log_ts_idx   ON audit_log(ts DESC);
CREATE INDEX IF NOT EXISTS audit_log_user_idx ON audit_log(user_id);

CREATE TABLE IF NOT EXISTS upload_sessions (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    created_by      INTEGER REFERENCES users(id) ON DELETE SET NULL,
    label           TEXT,
    total_records   INTEGER DEFAULT 0,
    duplicate_count INTEGER DEFAULT 0,
    status          TEXT NOT NULL DEFAULT 'complete',
    is_active       INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS upload_sessions_active_idx ON upload_sessions(is_active);

CREATE TABLE IF NOT EXISTS source_files (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id   INTEGER NOT NULL REFERENCES upload_sessions(id) ON DELETE CASCADE,
    filename     TEXT NOT NULL,
    source_name  TEXT NOT NULL,
    record_count INTEGER NOT NULL DEFAULT 0,
    column_count INTEGER NOT NULL DEFAULT 0,
    size_bytes   INTEGER NOT NULL DEFAULT 0,
    uploaded_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
CREATE INDEX IF NOT EXISTS source_files_session_idx ON source_files(session_id);

-- Full combined dataset (one row per record across all source files for the
-- active session). Used when a user appends another file and we re-run full
-- detection across the combined input.
CREATE TABLE IF NOT EXISTS combined_records (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id        INTEGER NOT NULL REFERENCES upload_sessions(id) ON DELETE CASCADE,
    row_index         INTEGER NOT NULL,
    business_unit     TEXT,
    currency          TEXT,
    unique_invoice_id TEXT,
    invoice_number    TEXT,
    invoice_date      TEXT,
    invoice_amount    REAL,
    vendor_number     TEXT,
    payment_id        TEXT,
    payment_date      TEXT,
    payment_amount    REAL,
    source_file_name  TEXT,
    gin_num           TEXT,
    UNIQUE(session_id, row_index)
);
CREATE INDEX IF NOT EXISTS combined_records_session_idx ON combined_records(session_id);
CREATE INDEX IF NOT EXISTS combined_records_source_idx  ON combined_records(session_id, source_file_name);

-- Durable, editable duplicate records table (main dataset shown in UI).
CREATE TABLE IF NOT EXISTS duplicate_records (
    id                       INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id               INTEGER NOT NULL REFERENCES upload_sessions(id) ON DELETE CASCADE,
    row_index                INTEGER NOT NULL,
    group_id                 INTEGER,
    action                   TEXT NOT NULL DEFAULT 'Positive',
    role                     TEXT DEFAULT '',
    comments                 TEXT DEFAULT '',
    threshold_status         TEXT DEFAULT '',
    broken_rules             TEXT,
    broken_rules_with_source TEXT,
    business_unit            TEXT,
    unique_invoice_id        TEXT,
    invoice_number           TEXT,
    invoice_date             TEXT,
    invoice_amount           REAL,
    vendor_number            TEXT,
    payment_id               TEXT,
    payment_date             TEXT,
    payment_amount           REAL,
    source_file_name         TEXT,
    gin_num                  TEXT,
    updated_at               TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_by               INTEGER,
    version                  INTEGER NOT NULL DEFAULT 1,
    UNIQUE(session_id, row_index)
);
CREATE INDEX IF NOT EXISTS duplicate_records_session_idx         ON duplicate_records(session_id);
CREATE INDEX IF NOT EXISTS duplicate_records_group_idx           ON duplicate_records(session_id, group_id);
CREATE INDEX IF NOT EXISTS duplicate_records_action_idx          ON duplicate_records(session_id, action);
CREATE INDEX IF NOT EXISTS duplicate_records_source_idx          ON duplicate_records(session_id, source_file_name);
CREATE INDEX IF NOT EXISTS duplicate_records_invoice_number_idx  ON duplicate_records(session_id, invoice_number);
CREATE INDEX IF NOT EXISTS duplicate_records_vendor_idx          ON duplicate_records(session_id, vendor_number);
CREATE INDEX IF NOT EXISTS duplicate_records_business_unit_idx   ON duplicate_records(session_id, business_unit);
CREATE INDEX IF NOT EXISTS duplicate_records_invoice_date_idx    ON duplicate_records(session_id, invoice_date);
CREATE INDEX IF NOT EXISTS duplicate_records_payment_id_idx      ON duplicate_records(session_id, payment_id);
CREATE INDEX IF NOT EXISTS duplicate_records_invoice_amount_idx  ON duplicate_records(session_id, invoice_amount);
CREATE INDEX IF NOT EXISTS duplicate_records_payment_amount_idx  ON duplicate_records(session_id, payment_amount);
CREATE INDEX IF NOT EXISTS duplicate_records_ordering_idx        ON duplicate_records(session_id, group_id, row_index);
"""


def init_db() -> None:
    """Create schema and indexes (idempotent)."""
    with db_write() as conn:
        conn.executescript(_SCHEMA_SQL)
    # Rebuild query-planner statistics so new indexes are used.
    try:
        with db_write() as conn:
            conn.execute("ANALYZE;")
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Logging helpers
# ---------------------------------------------------------------------------
def log_action(
    *,
    user_id: Optional[int],
    username: Optional[str],
    action: str,
    entity: Optional[str] = None,
    entity_id: Optional[str] = None,
    details: Optional[str] = None,
) -> None:
    """Append an entry to audit_log. Failures are swallowed so audit errors
    never take down the main request flow."""
    try:
        with db_write() as conn:
            conn.execute(
                "INSERT INTO audit_log(user_id, username, action, entity, entity_id, details) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (user_id, username, action, entity, entity_id, details),
            )
    except Exception:
        pass


def now_iso() -> str:
    """Return a UTC ISO-8601 timestamp with millisecond precision.

    Uses `datetime.now(timezone.utc)` because `datetime.utcnow()` is
    deprecated in Python 3.12+ and slated for removal in 3.14+.
    """
    ts = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
    # Normalise the trailing offset to 'Z' so downstream parsers see a
    # consistent shape regardless of Python version.
    if ts.endswith("+00:00"):
        ts = ts[:-6] + "Z"
    elif not ts.endswith("Z"):
        ts = ts + "Z"
    return ts
