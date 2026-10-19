"""
Shared historical dataset for DuCheck.

There are no sessions. Every team uploads CSV files into one shared
dataset, and duplicate detection always runs across *everything* currently
stored, so a new file is checked against all historical data (and against
the other files uploaded with it).

Lifecycle:
    ingest_files()   : add one or more CSVs, then re-run detection
    delete_files()   : remove files (and all their rows), then re-run detection
    purge_expired()  : drop rows older than the retention window (16 months
                       by default), then re-run detection
    rebuild_duplicates(): recompute duplicate_records from all records,
                       carrying review edits (action / role / comments)
                       forward by record id

All of these take `_dataset_lock`, so concurrent uploads from different
teams are applied one after another and the duplicate table never reflects
a half-applied change.
"""
from __future__ import annotations

import hashlib
import io
import logging
import os
import threading
from dataclasses import dataclass
from datetime import date
from typing import Dict, Iterable, List, Optional

import pandas as pd

from core.database import (
    LEGACY_DUPLICATES_TABLE,
    db_read,
    db_write,
    log_action,
    now_iso,
    table_names,
)
from core.duplicate_detection import (
    DEFAULT_RULES,
    add_counterpart_source_details,
    add_group_ids,
    apply_all_rules,
    read_csv_file,
    rule6_below_threshold_mask,
)

logger = logging.getLogger("ducheck.dataset")

RETENTION_MONTHS = int(os.environ.get("DUCHECK_RETENTION_MONTHS", "16"))
RETENTION_CHECK_HOURS = float(os.environ.get("DUCHECK_RETENTION_CHECK_HOURS", "6"))

_dataset_lock = threading.Lock()

# CSV header -> records column. Headers are matched case-insensitively.
FIELD_MAP = [
    ("Business Unit", "business_unit"),
    ("Currency", "currency"),
    ("Unique Invoice ID/Reference", "unique_invoice_id"),
    ("Invoice Number", "invoice_number"),
    ("Invoice Date", "invoice_date"),
    ("Invoice Amount", "invoice_amount"),
    ("Vendor Number", "vendor_number"),
    ("Payment ID/Reference", "payment_id"),
    ("Payment Date", "payment_date"),
    ("Payment Amount", "payment_amount"),
]
REQUIRED_COLUMNS = ["Invoice Number", "Invoice Date", "Invoice Amount", "Vendor Number"]
_AMOUNT_COLS = {"invoice_amount", "payment_amount"}


class DatasetError(Exception):
    """Raised for user-facing problems (bad request / permission)."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


# ---------------------------------------------------------------------------
# Value helpers
# ---------------------------------------------------------------------------
def _amount_to_float(x) -> Optional[float]:
    if x is None:
        return None
    try:
        s = str(x).replace(",", "").replace("$", "").strip()
        if s == "" or s.lower() in ("nan", "<na>", "none"):
            return None
        return float(s)
    except Exception:
        return None


def _to_str(x) -> str:
    if x is None:
        return ""
    try:
        if pd.isna(x):
            return ""
    except Exception:
        pass
    return str(x)


def _none_if_na(x):
    try:
        if pd.isna(x):
            return None
    except Exception:
        pass
    return x


def retention_cutoff(today: Optional[date] = None) -> date:
    """Rows dated before this day are older than the retention window."""
    today = today or date.today()
    return (pd.Timestamp(today) - pd.DateOffset(months=RETENTION_MONTHS)).date()


def retention_info() -> dict:
    return {"months": RETENTION_MONTHS, "cutoff": retention_cutoff().isoformat()}


def parse_invoice_dates(values: Iterable) -> pd.Series:
    """Parse raw Invoice Date strings to 'YYYY-MM-DD' (None if unparseable).
    Ambiguous dates such as 03/04/2025 are read month-first."""
    s = pd.Series(list(values), dtype="object").map(_to_str).str.strip()
    try:
        parsed = pd.to_datetime(s, errors="coerce", format="mixed")
    except Exception:
        parsed = s.map(lambda v: pd.to_datetime(v, errors="coerce"))
    out = []
    for v in parsed:
        try:
            out.append(None if pd.isna(v) else pd.Timestamp(v).strftime("%Y-%m-%d"))
        except Exception:
            out.append(None)
    return pd.Series(out, index=s.index, dtype="object")


# ---------------------------------------------------------------------------
# CSV parsing
# ---------------------------------------------------------------------------
@dataclass
class ParsedFile:
    frame: pd.DataFrame        # records columns + invoice_date_iso + gin_num
    column_count: int


def parse_upload(raw: bytes) -> ParsedFile:
    """Read a CSV into the records layout. Raises ValueError with a readable
    message when the file can't be used."""
    df = read_csv_file(io.BytesIO(raw), as_text=True)
    lookup = {str(c).strip().lower(): c for c in df.columns}
    missing = [c for c in REQUIRED_COLUMNS if c.lower() not in lookup]
    if missing:
        found = ", ".join(str(c) for c in df.columns[:20])
        raise ValueError(f"Missing required column(s): {', '.join(missing)}. Columns found: {found}")
    if len(df) == 0:
        raise ValueError("File has no data rows")

    out = pd.DataFrame(index=df.index)
    for header, col in FIELD_MAP:
        src = lookup.get(header.lower())
        out[col] = df[src] if src is not None else None
    # Same GIN_Num derivation as the original app: digits of Invoice Number.
    out["gin_num"] = out["invoice_number"].astype(str).str.replace(r"[^0-9]", "", regex=True)
    out.loc[out["invoice_number"].isna(), "gin_num"] = ""
    out["invoice_date_iso"] = parse_invoice_dates(out["invoice_date"]).values
    return ParsedFile(frame=out, column_count=int(df.shape[1]))


def _existing_hashes() -> Dict[str, dict]:
    with db_read() as conn:
        rows = conn.execute(
            "SELECT id, filename, content_hash, uploaded_at, uploaded_by_name "
            "FROM uploaded_files WHERE content_hash IS NOT NULL"
        ).fetchall()
    return {r["content_hash"]: dict(r) for r in rows}


def _identical_message(match: dict) -> str:
    when = (match.get("uploaded_at") or "")[:16].replace("T", " ")
    who = match.get("uploaded_by_name") or "unknown"
    return f"Identical file already in the database: '{match['filename']}' (uploaded by {who}, {when} UTC)"


def preview_upload(filename: str, raw: bytes) -> dict:
    """Describe a file without storing it."""
    info = {
        "filename": filename, "records": 0, "columns": 0, "size_bytes": len(raw),
        "error": None, "warning": None, "min_date": None, "max_date": None,
        "old_records": 0,
    }
    try:
        parsed = parse_upload(raw)
    except Exception as e:
        info["error"] = str(e)
        return info
    frame = parsed.frame
    cutoff = retention_cutoff().isoformat()
    dates = frame["invoice_date_iso"].dropna()
    info.update(
        records=int(len(frame)),
        columns=parsed.column_count,
        min_date=dates.min() if len(dates) else None,
        max_date=dates.max() if len(dates) else None,
        old_records=int((dates < cutoff).sum()),
    )
    match = _existing_hashes().get(hashlib.sha256(raw).hexdigest())
    if match:
        info["warning"] = _identical_message(match) + " — it will be skipped."
    elif info["old_records"] == info["records"]:
        info["warning"] = f"Every row is dated before {cutoff} (older than {RETENTION_MONTHS} months) — nothing will be stored."
    elif info["old_records"]:
        info["warning"] = f"{info['old_records']:,} row(s) dated before {cutoff} will be skipped (older than {RETENTION_MONTHS} months)."
    return info


# ---------------------------------------------------------------------------
# Ingest
# ---------------------------------------------------------------------------
@dataclass
class Upload:
    filename: str
    raw: bytes


_RECORD_INSERT = (
    "INSERT INTO records(file_id, business_unit, currency, unique_invoice_id, invoice_number, "
    "invoice_date, invoice_date_iso, invoice_amount, vendor_number, payment_id, payment_date, "
    "payment_amount, source_file_name, gin_num) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
)


def _record_rows(frame: pd.DataFrame, file_id: int, source_name: str):
    for r in frame.itertuples(index=False):
        yield (
            file_id,
            _to_str(r.business_unit),
            _to_str(r.currency),
            _to_str(r.unique_invoice_id),
            _to_str(r.invoice_number),
            _to_str(r.invoice_date),
            r.invoice_date_iso,
            _amount_to_float(r.invoice_amount),
            _to_str(r.vendor_number),
            _to_str(r.payment_id),
            _to_str(r.payment_date),
            _amount_to_float(r.payment_amount),
            source_name,
            _to_str(r.gin_num),
        )


def ingest_files(uploads: List[Upload], *, user_id: int, username: str, note: str = "") -> dict:
    """Add files to the shared dataset and re-run detection across all data.

    Each file is reported individually: `added`, `skipped` (identical to a
    file already stored, or every row past retention) or `error`.
    """
    cutoff = retention_cutoff().isoformat()
    note = (note or "").strip()[:200]
    results: List[dict] = []

    with _dataset_lock:
        existing = _existing_hashes()
        seen_in_batch: Dict[str, str] = {}
        prepared = []

        for up in uploads:
            res = {
                "filename": up.filename, "status": "error", "message": "", "file_id": None,
                "records_read": 0, "records_added": 0, "skipped_old": 0, "duplicates": 0,
            }
            results.append(res)
            digest = hashlib.sha256(up.raw).hexdigest()
            if digest in existing:
                res.update(status="skipped", message=_identical_message(existing[digest]))
                continue
            if digest in seen_in_batch:
                res.update(status="skipped", message=f"Same content as '{seen_in_batch[digest]}' in this upload")
                continue
            try:
                parsed = parse_upload(up.raw)
            except Exception as e:
                res["message"] = str(e)
                continue

            frame = parsed.frame
            dates = frame["invoice_date_iso"]
            # Rows with an unparseable date are kept (they fall back to the
            # upload date for retention purposes).
            keep = dates.isna() | (dates.fillna("") >= cutoff)
            res["records_read"] = int(len(frame))
            res["skipped_old"] = int((~keep).sum())
            if not keep.any():
                res.update(status="skipped", message=(
                    f"All {len(frame):,} rows are dated before {cutoff} "
                    f"(older than {RETENTION_MONTHS} months)"
                ))
                continue
            seen_in_batch[digest] = up.filename
            prepared.append((up, digest, frame[keep], parsed.column_count, res))

        if prepared:
            with db_write() as conn:
                for up, digest, frame, column_count, res in prepared:
                    source_name = (up.filename or "file.csv").rsplit(".", 1)[0]
                    cur = conn.execute(
                        "INSERT INTO uploaded_files(filename, source_name, note, content_hash, record_count, "
                        "skipped_old, column_count, size_bytes, uploaded_at, uploaded_by, uploaded_by_name) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (up.filename, source_name, note, digest, res["records_read"], res["skipped_old"],
                         column_count, len(up.raw), now_iso(), user_id, username),
                    )
                    file_id = cur.lastrowid
                    conn.executemany(_RECORD_INSERT, _record_rows(frame, file_id, source_name))
                    res.update(status="added", file_id=file_id, records_added=int(len(frame)))
                    if res["skipped_old"]:
                        res["message"] = f"{res['skipped_old']:,} row(s) older than {RETENTION_MONTHS} months skipped"

            _rebuild_duplicates_locked()

            new_ids = [res["file_id"] for *_, res in prepared]
            with db_read() as conn:
                marks = ",".join("?" * len(new_ids))
                counts = conn.execute(
                    f"SELECT file_id, COUNT(*) AS c FROM duplicate_records WHERE file_id IN ({marks}) GROUP BY file_id",
                    new_ids,
                ).fetchall()
            by_file = {r["file_id"]: int(r["c"]) for r in counts}
            for *_, res in prepared:
                res["duplicates"] = by_file.get(res["file_id"], 0)

    for res in results:
        log_action(
            user_id=user_id, username=username, action=f"upload_{res['status']}",
            entity="file", entity_id=str(res["file_id"]) if res["file_id"] else None,
            details=(
                f"{res['filename']}: {res['records_added']} rows added, {res['duplicates']} flagged"
                if res["status"] == "added" else f"{res['filename']}: {res['message']}"
            ),
        )
    return {"files": results, **dataset_totals()}


def dataset_totals() -> dict:
    with db_read() as conn:
        row = conn.execute(
            "SELECT (SELECT COUNT(*) FROM uploaded_files) AS files, "
            "       (SELECT COUNT(*) FROM records) AS records, "
            "       (SELECT COUNT(*) FROM duplicate_records) AS duplicates"
        ).fetchone()
    return {"total_files": int(row["files"]), "total_records": int(row["records"]),
            "total_duplicates": int(row["duplicates"])}


# ---------------------------------------------------------------------------
# Delete files
# ---------------------------------------------------------------------------
def delete_files(file_ids: List[int], *, user_id: int, username: str, is_admin: bool) -> dict:
    """Remove files and every row that came from them, then re-detect.
    Non-admins may only delete files they uploaded."""
    ids = sorted({int(i) for i in file_ids})
    if not ids:
        raise DatasetError("No files selected")

    with _dataset_lock:
        marks = ",".join("?" * len(ids))
        with db_write() as conn:
            rows = conn.execute(
                f"SELECT f.id, f.filename, f.uploaded_by, f.uploaded_by_name, "
                f"       (SELECT COUNT(*) FROM records r WHERE r.file_id = f.id) AS stored "
                f"  FROM uploaded_files f WHERE f.id IN ({marks})",
                ids,
            ).fetchall()
            if not rows:
                raise DatasetError("Files not found", status=404)
            if not is_admin:
                others = [r["filename"] for r in rows if r["uploaded_by"] != user_id]
                if others:
                    raise DatasetError(
                        "You can only remove files you uploaded. Ask an admin to remove: " + ", ".join(others),
                        status=403,
                    )
            reviewed = conn.execute(
                f"SELECT COUNT(*) FROM duplicate_records WHERE edited = 1 AND file_id IN ({marks})", ids,
            ).fetchone()[0]
            # ON DELETE CASCADE removes records, and through them duplicate_records.
            conn.execute(f"DELETE FROM uploaded_files WHERE id IN ({marks})", ids)

        _rebuild_duplicates_locked()

    removed_records = sum(int(r["stored"]) for r in rows)
    for r in rows:
        log_action(
            user_id=user_id, username=username, action="delete_file", entity="file",
            entity_id=str(r["id"]),
            details=f"{r['filename']} (uploaded by {r['uploaded_by_name'] or 'unknown'}): {r['stored']} rows removed",
        )
    return {
        "removed_files": len(rows),
        "removed_records": removed_records,
        "removed_reviewed": int(reviewed),
        **dataset_totals(),
    }


# ---------------------------------------------------------------------------
# Retention
# ---------------------------------------------------------------------------
# A row's age is its parsed Invoice Date, or its file's upload date when the
# Invoice Date could not be parsed.
_EXPIRED_SQL = (
    "SELECT r.id FROM records r JOIN uploaded_files f ON f.id = r.file_id "
    "WHERE COALESCE(r.invoice_date_iso, substr(f.uploaded_at, 1, 10)) < ?"
)


def purge_expired(*, user_id: Optional[int] = None, username: str = "system") -> dict:
    """Delete every row older than the retention window. Files left with no
    rows are removed too. Re-detects only if something was removed."""
    cutoff = retention_cutoff().isoformat()
    with _dataset_lock:
        with db_write() as conn:
            per_file = conn.execute(
                f"SELECT r.file_id, COUNT(*) AS c FROM records r WHERE r.id IN ({_EXPIRED_SQL}) GROUP BY r.file_id",
                (cutoff,),
            ).fetchall()
            if not per_file:
                return {"cutoff": cutoff, "removed_records": 0, "removed_files": 0}
            conn.execute(f"DELETE FROM records WHERE id IN ({_EXPIRED_SQL})", (cutoff,))
            conn.executemany(
                "UPDATE uploaded_files SET purged_count = purged_count + ? WHERE id = ?",
                [(int(r["c"]), int(r["file_id"])) for r in per_file],
            )
            touched = [int(r["file_id"]) for r in per_file]
            marks = ",".join("?" * len(touched))
            emptied = conn.execute(
                f"SELECT id, filename FROM uploaded_files f WHERE f.id IN ({marks}) "
                f"AND NOT EXISTS (SELECT 1 FROM records r WHERE r.file_id = f.id)",
                touched,
            ).fetchall()
            if emptied:
                conn.execute(f"DELETE FROM uploaded_files WHERE id IN ({','.join('?' * len(emptied))})",
                             [r["id"] for r in emptied])

        _rebuild_duplicates_locked()

    removed = sum(int(r["c"]) for r in per_file)
    log_action(
        user_id=user_id, username=username, action="retention_purge", entity="records",
        details=(
            f"Removed {removed} rows dated before {cutoff} ({RETENTION_MONTHS}-month retention); "
            f"files emptied and removed: {', '.join(r['filename'] for r in emptied) or 'none'}"
        ),
    )
    logger.info("Retention purge removed %s rows and %s files (cutoff %s)", removed, len(emptied), cutoff)
    return {"cutoff": cutoff, "removed_records": removed, "removed_files": len(emptied)}


def start_retention_worker() -> threading.Thread:
    """Background thread: purge + full re-detect once at startup, then purge
    every RETENTION_CHECK_HOURS so data ages out without anyone uploading."""
    stop = threading.Event()

    def run():
        first = True
        while True:
            try:
                result = purge_expired()
                if first and result["removed_records"] == 0:
                    # Startup re-detect picks up rule/exclusion-list changes.
                    rebuild_duplicates()
            except Exception:
                logger.exception("Retention / re-detection run failed")
            first = False
            if stop.wait(max(RETENTION_CHECK_HOURS, 0.05) * 3600):
                return

    t = threading.Thread(target=run, name="ducheck-retention", daemon=True)
    t.stop_event = stop  # type: ignore[attr-defined]
    t.start()
    return t


# ---------------------------------------------------------------------------
# Detection over the whole dataset
# ---------------------------------------------------------------------------
_RECORD_COLS = [
    "id", "file_id", "business_unit", "currency", "unique_invoice_id", "invoice_number",
    "invoice_date", "invoice_amount", "vendor_number", "payment_id", "payment_date",
    "payment_amount", "source_file_name", "gin_num", "uploaded_by_name", "uploaded_at",
]

_DUP_INSERT = (
    "INSERT INTO duplicate_records(id, file_id, group_id, action, role, comments, threshold_status, "
    "broken_rules, broken_rules_with_source, business_unit, unique_invoice_id, invoice_number, "
    "invoice_date, invoice_amount, vendor_number, payment_id, payment_date, payment_amount, "
    "source_file_name, gin_num, uploaded_by_name, uploaded_at, edited, updated_at, updated_by, version) "
    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
)


def _load_records() -> pd.DataFrame:
    with db_read() as conn:
        rows = conn.execute(
            "SELECT r.id, r.file_id, r.business_unit, r.currency, r.unique_invoice_id, r.invoice_number, "
            "       r.invoice_date, r.invoice_amount, r.vendor_number, r.payment_id, r.payment_date, "
            "       r.payment_amount, r.source_file_name, r.gin_num, f.uploaded_by_name, f.uploaded_at "
            "  FROM records r JOIN uploaded_files f ON f.id = r.file_id ORDER BY r.id"
        ).fetchall()
    return pd.DataFrame.from_records([tuple(r) for r in rows], columns=_RECORD_COLS)


def _detect(records: pd.DataFrame) -> pd.DataFrame:
    """Run the 6 rules over all stored rows. The frame is laid out with the
    canonical headers (S No first) so rule column positions resolve exactly
    as in the original app; Row_Index / S No are the stable record ids."""
    def blank_to_na(col: str) -> pd.Series:
        # Stored blanks are "", but the original app read empty CSV cells as
        # NaN, which the rules never match on. Restore that.
        s = records[col]
        return s.mask(s.fillna("") == "")

    det = pd.DataFrame({
        "S No": records["id"],
        "Currency": blank_to_na("currency"),
        "Business Unit": blank_to_na("business_unit"),
        "Unique Invoice ID/Reference": blank_to_na("unique_invoice_id"),
        "Invoice Number": blank_to_na("invoice_number").astype("string"),
        "Invoice Date": blank_to_na("invoice_date"),
        "Invoice Amount": records["invoice_amount"],
        "Vendor Number": blank_to_na("vendor_number").astype("string"),
        "Payment ID/Reference": blank_to_na("payment_id"),
        "Payment Date": blank_to_na("payment_date"),
        "Payment Amount": records["payment_amount"],
        "Source_file_name": records["source_file_name"],
        # Blank Invoice Number -> missing GIN_Num (never matches), as the
        # original app does; "INV-X" style numbers still give GIN "".
        "GIN_Num": records["gin_num"].mask(records["invoice_number"].fillna("") == ""),
        "Row_Index": records["id"],
    })
    violations = apply_all_rules(det, DEFAULT_RULES)
    if violations.empty:
        return violations
    violations = add_group_ids(violations, row_id_col="Row_Index")
    # Every counterpart of a flagged row is itself flagged, so the
    # violations frame is a complete lookup for source names.
    violations = add_counterpart_source_details(violations, source_lookup_df=violations, row_id_col="Row_Index")
    below = rule6_below_threshold_mask(violations)
    violations["Action"] = "Positive"
    violations.loc[below, "Action"] = "Below Threshold"
    violations["Threshold_Status"] = ""
    violations.loc[below, "Threshold_Status"] = "Below $10,000 (Rule_6)"
    return violations


def _rebuild_duplicates_locked() -> int:
    records = _load_records()
    violations = _detect(records) if not records.empty else pd.DataFrame()

    rows = []
    if not violations.empty:
        meta = records.loc[violations.index]
        ts = now_iso()
        for v, m in zip(violations.itertuples(index=False), meta.itertuples(index=False)):
            rows.append([
                int(m.id), int(m.file_id), _none_if_na(v.Group_ID), v.Action, "", "", v.Threshold_Status,
                v.broken_rules, v.broken_rules_with_source,
                m.business_unit, m.unique_invoice_id, m.invoice_number, m.invoice_date,
                _none_if_na(m.invoice_amount), m.vendor_number, m.payment_id, m.payment_date,
                _none_if_na(m.payment_amount), m.source_file_name, m.gin_num,
                m.uploaded_by_name, m.uploaded_at, 0, ts, None, 1,
            ])
        for r in rows:
            if r[2] is not None:
                r[2] = int(r[2])

    with db_write() as conn:
        # Read edits inside the same write transaction that replaces the
        # table, so an edit saved while detection was running is not lost.
        edits = {
            int(e["id"]): e for e in conn.execute(
                "SELECT id, action, role, comments, updated_at, updated_by, version "
                "FROM duplicate_records WHERE edited = 1"
            ).fetchall()
        }
        for r in rows:
            e = edits.get(r[0])
            if e is not None:
                r[3], r[4], r[5] = e["action"], e["role"] or "", e["comments"] or ""
                r[22], r[23], r[24], r[25] = 1, e["updated_at"], e["updated_by"], e["version"]
        conn.execute("DELETE FROM duplicate_records")
        conn.executemany(_DUP_INSERT, rows)
    return len(rows)


def rebuild_duplicates() -> int:
    with _dataset_lock:
        return _rebuild_duplicates_locked()


# ---------------------------------------------------------------------------
# One-time migration from the old session-based schema
# ---------------------------------------------------------------------------
def migrate_legacy_sessions() -> bool:
    """Copy the old *active* session (its files, rows and review edits) into
    the shared dataset, then drop the session tables. Returns True if a
    migration ran. Older, inactive sessions were superseded snapshots of the
    same data and are not copied."""
    with db_read() as conn:
        names = table_names(conn)
    if "upload_sessions" not in names:
        return False

    files = rows_moved = edits_moved = 0
    with _dataset_lock, db_write() as conn:
        active = conn.execute(
            "SELECT us.id, us.created_by, u.username FROM upload_sessions us "
            "LEFT JOIN users u ON u.id = us.created_by WHERE us.is_active = 1 ORDER BY us.id DESC LIMIT 1"
        ).fetchone()
        if active and "combined_records" in names:
            sid = active["id"]
            note = f"Migrated from session #{sid}"
            file_ids: Dict[str, int] = {}

            def add_file(filename, source_name, record_count=0, column_count=0, size_bytes=0, uploaded_at=None):
                cur = conn.execute(
                    "INSERT INTO uploaded_files(filename, source_name, note, record_count, column_count, "
                    "size_bytes, uploaded_at, uploaded_by, uploaded_by_name) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (filename, source_name, note, record_count, column_count, size_bytes,
                     uploaded_at or now_iso(), active["created_by"], active["username"]),
                )
                file_ids[source_name] = cur.lastrowid

            if "source_files" in names:
                for sf in conn.execute(
                    "SELECT filename, source_name, record_count, column_count, size_bytes, uploaded_at "
                    "FROM source_files WHERE session_id = ? ORDER BY id", (sid,),
                ).fetchall():
                    if sf["source_name"] not in file_ids:
                        add_file(sf["filename"], sf["source_name"], sf["record_count"],
                                 sf["column_count"], sf["size_bytes"], sf["uploaded_at"])

            legacy_rows = conn.execute(
                "SELECT row_index, business_unit, currency, unique_invoice_id, invoice_number, invoice_date, "
                "invoice_amount, vendor_number, payment_id, payment_date, payment_amount, source_file_name, gin_num "
                "FROM combined_records WHERE session_id = ? ORDER BY row_index", (sid,),
            ).fetchall()
            isos = parse_invoice_dates([r["invoice_date"] for r in legacy_rows]).tolist()
            row_to_record: Dict[int, tuple] = {}
            for r, iso in zip(legacy_rows, isos):
                src = r["source_file_name"] or "unknown"
                if src not in file_ids:
                    add_file(src, src)
                fid = file_ids[src]
                cur = conn.execute(_RECORD_INSERT, (
                    fid, r["business_unit"], r["currency"], r["unique_invoice_id"], r["invoice_number"],
                    r["invoice_date"], iso, r["invoice_amount"], r["vendor_number"], r["payment_id"],
                    r["payment_date"], r["payment_amount"], src, r["gin_num"],
                ))
                row_to_record[int(r["row_index"])] = (cur.lastrowid, fid)
            rows_moved = len(legacy_rows)
            files = len(file_ids)

            if LEGACY_DUPLICATES_TABLE in names:
                # Placeholder rows flagged edited=1; the next re-detection
                # fills in the data and keeps the edits where still flagged.
                for e in conn.execute(
                    f"SELECT row_index, action, role, comments, updated_at, updated_by FROM {LEGACY_DUPLICATES_TABLE} "
                    "WHERE session_id = ? AND (COALESCE(role, '') != '' OR COALESCE(comments, '') != '' "
                    "OR updated_by IS NOT NULL)", (sid,),
                ).fetchall():
                    target = row_to_record.get(int(e["row_index"]))
                    if not target:
                        continue
                    conn.execute(
                        "INSERT OR IGNORE INTO duplicate_records(id, file_id, action, role, comments, edited, "
                        "updated_at, updated_by, version) VALUES (?, ?, ?, ?, ?, 1, ?, ?, 1)",
                        (target[0], target[1], e["action"] or "Positive", e["role"] or "", e["comments"] or "",
                         e["updated_at"] or now_iso(), e["updated_by"]),
                    )
                    edits_moved += 1

        for t in (LEGACY_DUPLICATES_TABLE, "combined_records", "source_files", "upload_sessions"):
            conn.execute(f"DROP TABLE IF EXISTS {t}")

    log_action(
        user_id=None, username="system", action="migrate_sessions", entity="database",
        details=f"Moved {files} files, {rows_moved} rows and {edits_moved} review edits into the shared dataset",
    )
    logger.info("Migrated legacy session data: %s files, %s rows, %s edits", files, rows_moved, edits_moved)
    return True
