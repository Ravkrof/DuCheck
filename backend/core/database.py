"""
SQLite database layer for DuCheck.

Design goals:
    - Safe concurrent reads while writes are serialised (WAL journal + a
      process-wide write lock).
    - Snappy queries on the `duplicate_records` grid even for a large shared dataset,
      via covering indexes on the common filter / sort columns.
    - A single connection is opened per context-manager entry; reads run in
      parallel, writes are guarded by the module-level lock.

There are no "sessions": every team uploads into the same shared dataset,
and duplicate detection always runs across everything currently stored.

Tables:
    users             : application users (auth)
    audit_log         : append-only action log
    uploaded_files    : one row per uploaded CSV (who, when, details)
    records           : every input invoice row, linked to the file it came from
    duplicate_records : the editable duplicate results; `id` == records.id so
                        review edits survive every re-detection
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

-- One row per uploaded CSV. Files are never grouped into sessions; each one
-- simply adds its rows to the shared dataset and can be removed on its own.
CREATE TABLE IF NOT EXISTS uploaded_files (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    filename         TEXT NOT NULL,
    source_name      TEXT NOT NULL,
    note             TEXT NOT NULL DEFAULT '',
    content_hash     TEXT,
    record_count     INTEGER NOT NULL DEFAULT 0,  -- rows read from the CSV
    skipped_old      INTEGER NOT NULL DEFAULT 0,  -- rows dropped at upload (already past retention)
    purged_count     INTEGER NOT NULL DEFAULT 0,  -- rows later removed by retention
    column_count     INTEGER NOT NULL DEFAULT 0,
    size_bytes       INTEGER NOT NULL DEFAULT 0,
    uploaded_at      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    uploaded_by      INTEGER REFERENCES users(id) ON DELETE SET NULL,
    uploaded_by_name TEXT
);
CREATE INDEX IF NOT EXISTS uploaded_files_hash_idx ON uploaded_files(content_hash);
CREATE INDEX IF NOT EXISTS uploaded_files_uploaded_at_idx ON uploaded_files(uploaded_at DESC);

-- The shared historical dataset: every stored input row from every file.
-- `invoice_date_iso` is the parsed Invoice Date (YYYY-MM-DD) used by the
-- retention purge; NULL when the raw value could not be parsed.
CREATE TABLE IF NOT EXISTS records (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    file_id           INTEGER NOT NULL REFERENCES uploaded_files(id) ON DELETE CASCADE,
    business_unit     TEXT,
    currency          TEXT,
    unique_invoice_id TEXT,
    invoice_number    TEXT,
    invoice_date      TEXT,
    invoice_date_iso  TEXT,
    invoice_amount    REAL,
    vendor_number     TEXT,
    payment_id        TEXT,
    payment_date      TEXT,
    payment_amount    REAL,
    source_file_name  TEXT,
    gin_num           TEXT
);
CREATE INDEX IF NOT EXISTS records_file_idx     ON records(file_id);
CREATE INDEX IF NOT EXISTS records_inv_date_idx ON records(invoice_date_iso);

-- Durable, editable duplicate records (main dataset shown in the UI).
-- `id` is the records.id of the flagged row, so it is stable across
-- re-detections and review edits (action / role / comments) carry over.
-- Data columns are denormalised from records/uploaded_files for fast grid
-- queries. `edited` = 1 once a user has changed action/role/comments.
CREATE TABLE IF NOT EXISTS duplicate_records (
    id                       INTEGER PRIMARY KEY REFERENCES records(id) ON DELETE CASCADE,
    file_id                  INTEGER NOT NULL,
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
    uploaded_by_name         TEXT,
    uploaded_at              TEXT,
    edited                   INTEGER NOT NULL DEFAULT 0,
    updated_at               TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_by               INTEGER,
    version                  INTEGER NOT NULL DEFAULT 1
);
CREATE INDEX IF NOT EXISTS dup_group_idx           ON duplicate_records(group_id, id);
CREATE INDEX IF NOT EXISTS dup_file_idx            ON duplicate_records(file_id);
CREATE INDEX IF NOT EXISTS dup_action_idx          ON duplicate_records(action);
CREATE INDEX IF NOT EXISTS dup_source_idx          ON duplicate_records(source_file_name);
CREATE INDEX IF NOT EXISTS dup_invoice_number_idx  ON duplicate_records(invoice_number);
CREATE INDEX IF NOT EXISTS dup_vendor_idx          ON duplicate_records(vendor_number);
CREATE INDEX IF NOT EXISTS dup_business_unit_idx   ON duplicate_records(business_unit);
CREATE INDEX IF NOT EXISTS dup_invoice_date_idx    ON duplicate_records(invoice_date);
CREATE INDEX IF NOT EXISTS dup_payment_id_idx      ON duplicate_records(payment_id);
CREATE INDEX IF NOT EXISTS dup_invoice_amount_idx  ON duplicate_records(invoice_amount);
CREATE INDEX IF NOT EXISTS dup_payment_amount_idx  ON duplicate_records(payment_amount);
CREATE INDEX IF NOT EXISTS dup_uploaded_by_idx     ON duplicate_records(uploaded_by_name);
"""

# Tables from the old session-based design. If they exist, init_db() moves
# the old duplicate_records table aside so the new schema can be created,
# and core.dataset.migrate_legacy_sessions() copies the data across.
LEGACY_DUPLICATES_TABLE = "legacy_duplicate_records"


def table_names(conn: sqlite3.Connection) -> set:
    rows = conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
    return {r["name"] for r in rows}


def _set_aside_legacy_duplicates(conn: sqlite3.Connection) -> None:
    """Rename a session-era duplicate_records table (it has a session_id
    column) and drop its indexes, whose names would clash with the new ones."""
    if "duplicate_records" not in table_names(conn):
        return
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(duplicate_records)").fetchall()}
    if "session_id" not in cols:
        return
    conn.execute(f"ALTER TABLE duplicate_records RENAME TO {LEGACY_DUPLICATES_TABLE}")
    idx_rows = conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'index' AND tbl_name = ? AND sql IS NOT NULL",
        (LEGACY_DUPLICATES_TABLE,),
    ).fetchall()
    for r in idx_rows:
        conn.execute(f'DROP INDEX IF EXISTS "{r["name"]}"')


def init_db() -> None:
    """Create schema and indexes (idempotent)."""
    with db_write() as conn:
        _set_aside_legacy_duplicates(conn)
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
