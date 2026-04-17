from __future__ import annotations

import io
import json
import os
import tempfile
from typing import List

import pandas as pd
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel

from core.auth import CurrentUser, get_current_user
from core.database import db_read, db_write, log_action, now_iso
from core.duplicate_detection import (
    DEFAULT_RULES,
    add_counterpart_source_details,
    add_group_ids,
    aggregate_dataframes,
    apply_all_rules,
    invoice_amount_numeric,
    read_csv_file,
    rule6_below_threshold_mask,
)

router = APIRouter(prefix="/api/files", tags=["files"])


# -----------------------------------------------------------
# Helpers
# -----------------------------------------------------------
CANONICAL_DATA_COLS = [
    ("business_unit", "Business Unit"),
    ("unique_invoice_id", "Unique Invoice ID/Reference"),
    ("invoice_number", "Invoice Number"),
    ("invoice_date", "Invoice Date"),
    ("invoice_amount", "Invoice Amount"),
    ("vendor_number", "Vendor Number"),
    ("payment_id", "Payment ID/Reference"),
    ("payment_date", "Payment Date"),
    ("payment_amount", "Payment Amount"),
    ("source_file_name", "Source_file_name"),
    ("gin_num", "GIN_Num"),
]


def _amount_to_float(x) -> float | None:
    if x is None:
        return None
    try:
        s = str(x).replace(",", "").replace("$", "").strip()
        if s == "" or s.lower() == "nan":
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


def _series_or_blank(df: pd.DataFrame, col: str) -> pd.Series:
    if col in df.columns:
        return df[col]
    return pd.Series([None] * len(df), index=df.index)


# -----------------------------------------------------------
# Response models
# -----------------------------------------------------------
class PreviewFileInfo(BaseModel):
    filename: str
    records: int
    columns: int
    size_bytes: int
    error: str | None = None


class PreviewResponse(BaseModel):
    total_files: int
    total_records: int
    avg_records: float
    files: List[PreviewFileInfo]


class ProcessResponse(BaseModel):
    session_id: int
    total_records: int
    duplicate_count: int


# -----------------------------------------------------------
# /preview : examine uploaded files without committing them
# -----------------------------------------------------------
@router.post("/preview", response_model=PreviewResponse)
async def preview_files(
    files: List[UploadFile] = File(...),
    user: CurrentUser = Depends(get_current_user),
):
    if not files:
        raise HTTPException(400, "No files uploaded")

    previews: List[PreviewFileInfo] = []
    total_records = 0
    for f in files:
        try:
            raw = await f.read()
            await f.seek(0)
        except Exception as e:
            previews.append(PreviewFileInfo(filename=f.filename or "unknown", records=0, columns=0,
                                            size_bytes=0, error=str(e)))
            continue

        try:
            df = read_csv_file(io.BytesIO(raw))
            previews.append(PreviewFileInfo(
                filename=f.filename or "unknown",
                records=int(len(df)),
                columns=int(df.shape[1]),
                size_bytes=int(len(raw)),
            ))
            total_records += int(len(df))
        except Exception as e:
            previews.append(PreviewFileInfo(
                filename=f.filename or "unknown",
                records=0, columns=0, size_bytes=int(len(raw)), error=str(e),
            ))

    avg = round(total_records / len(files), 2) if files else 0
    return PreviewResponse(total_files=len(files), total_records=total_records, avg_records=avg, files=previews)


# -----------------------------------------------------------
# /process : run detection and persist results (new session)
# -----------------------------------------------------------
@router.post("/process", response_model=ProcessResponse)
async def process_files(
    files: List[UploadFile] = File(...),
    label: str = Form(""),
    user: CurrentUser = Depends(get_current_user),
):
    if not files:
        raise HTTPException(400, "No files uploaded")

    dataframes = []
    file_meta = []
    for f in files:
        raw = await f.read()
        source_name = (f.filename or "file.csv").rsplit(".", 1)[0]
        try:
            df = read_csv_file(io.BytesIO(raw))
        except Exception as e:
            raise HTTPException(400, f"Failed to read {f.filename}: {e}")
        dataframes.append((df, source_name))
        file_meta.append({
            "filename": f.filename,
            "source_name": source_name,
            "record_count": int(len(df)),
            "column_count": int(df.shape[1]),
            "size_bytes": int(len(raw)),
        })

    combined = aggregate_dataframes(dataframes)
    violations = apply_all_rules(combined, DEFAULT_RULES)

    # Build violations with group ids + counterpart source info
    violations = add_group_ids(violations, row_id_col="Row_Index")
    violations = add_counterpart_source_details(
        violations,
        source_lookup_df=combined,
        row_id_col="Row_Index",
        lookup_row_id_col="Row_Index",
    )

    # Threshold tagging for Rule_6 < $10,000
    threshold_mask = rule6_below_threshold_mask(violations)
    actions = pd.Series(["Positive"] * len(violations), index=violations.index)
    actions.loc[threshold_mask] = "Below Threshold"
    ts_col = pd.Series([""] * len(violations), index=violations.index)
    ts_col.loc[threshold_mask] = "Below $10,000 (Rule_6)"
    violations = violations.assign(Action=actions, Threshold_Status=ts_col)

    # Persist into a new session — run all writes in one serialized transaction.
    total_records = int(len(combined))
    dup_count = int(len(violations))

    with db_write() as conn:
        # Deactivate previous active sessions (keep them in history)
        conn.execute("UPDATE upload_sessions SET is_active = 0 WHERE is_active = 1")
        cur = conn.execute(
            "INSERT INTO upload_sessions(created_by, label, total_records, duplicate_count, status, is_active) "
            "VALUES (?, ?, ?, ?, 'complete', 1)",
            (user.id, label or f"Session {now_iso()}", total_records, dup_count),
        )
        session_id = cur.lastrowid

        for meta in file_meta:
            conn.execute(
                "INSERT INTO source_files(session_id, filename, source_name, record_count, column_count, size_bytes) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (session_id, meta["filename"], meta["source_name"], meta["record_count"],
                 meta["column_count"], meta["size_bytes"]),
            )

        # Persist full combined dataset (for subsequent re-runs + dashboards)
        combined_rows = _combined_rows_for_db(combined, session_id)
        conn.executemany(
            "INSERT INTO combined_records(session_id, row_index, business_unit, currency, unique_invoice_id, "
            "invoice_number, invoice_date, invoice_amount, vendor_number, payment_id, payment_date, "
            "payment_amount, source_file_name, gin_num) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            combined_rows,
        )

        # Persist duplicate records
        dup_rows = _duplicate_rows_for_db(violations, session_id)
        conn.executemany(
            "INSERT INTO duplicate_records(session_id, row_index, group_id, action, role, comments, "
            "threshold_status, broken_rules, broken_rules_with_source, business_unit, unique_invoice_id, "
            "invoice_number, invoice_date, invoice_amount, vendor_number, payment_id, payment_date, "
            "payment_amount, source_file_name, gin_num, updated_by) "
            "VALUES (?, ?, ?, ?, '', '', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            dup_rows,
        )

    log_action(user_id=user.id, username=user.username, action="process_files",
               entity="session", entity_id=str(session_id),
               details=f"{len(file_meta)} files / {total_records} rows / {dup_count} duplicates")

    return ProcessResponse(session_id=session_id, total_records=total_records, duplicate_count=dup_count)


# -----------------------------------------------------------
# /append : add a new file and re-run detection against the
# currently active session (persistent base set)
# -----------------------------------------------------------
@router.post("/append", response_model=ProcessResponse)
async def append_file(
    file: UploadFile = File(...),
    user: CurrentUser = Depends(get_current_user),
):
    raw = await file.read()
    source_name = (file.filename or "file.csv").rsplit(".", 1)[0]
    try:
        new_df = read_csv_file(io.BytesIO(raw))
    except Exception as e:
        raise HTTPException(400, f"Failed to read {file.filename}: {e}")

    with db_read() as conn:
        active = conn.execute(
            "SELECT id FROM upload_sessions WHERE is_active = 1 ORDER BY id DESC LIMIT 1"
        ).fetchone()
    if not active:
        raise HTTPException(400, "No active base session found. Process initial files first.")
    active_session_id = active["id"]

    # Pull existing combined dataset back into a DataFrame so we can
    # re-run the full detection against the new + existing rows.
    with db_read() as conn:
        rows = conn.execute(
            "SELECT row_index, business_unit, unique_invoice_id, invoice_number, invoice_date, "
            "invoice_amount, vendor_number, payment_id, payment_date, payment_amount, "
            "source_file_name, gin_num FROM combined_records WHERE session_id = ? ORDER BY row_index",
            (active_session_id,),
        ).fetchall()

    existing = pd.DataFrame([dict(r) for r in rows])
    existing = existing.rename(columns={
        "business_unit": "Business Unit",
        "unique_invoice_id": "Unique Invoice ID/Reference",
        "invoice_number": "Invoice Number",
        "invoice_date": "Invoice Date",
        "invoice_amount": "Invoice Amount",
        "vendor_number": "Vendor Number",
        "payment_id": "Payment ID/Reference",
        "payment_date": "Payment Date",
        "payment_amount": "Payment Amount",
        "source_file_name": "Source_file_name",
        "gin_num": "GIN_Num",
        "row_index": "Row_Index",
    })

    # Aggregate: keep existing rows as-is, append new file
    combined = aggregate_dataframes([(existing, "__EXISTING__"), (new_df, source_name)])
    # Replace the temporary source tag for existing rows with their original one
    # (we preserved the original Source_file_name in a column already)
    if "Source_file_name" in existing.columns:
        existing_mask = combined["Source_file_name"] == "__EXISTING__"
        combined.loc[existing_mask, "Source_file_name"] = existing["Source_file_name"].values
    combined["Row_Index"] = range(len(combined))

    violations = apply_all_rules(combined, DEFAULT_RULES)
    violations = add_group_ids(violations, row_id_col="Row_Index")
    violations = add_counterpart_source_details(violations, source_lookup_df=combined, row_id_col="Row_Index")
    threshold_mask = rule6_below_threshold_mask(violations)
    actions = pd.Series(["Positive"] * len(violations), index=violations.index)
    actions.loc[threshold_mask] = "Below Threshold"
    ts = pd.Series([""] * len(violations), index=violations.index)
    ts.loc[threshold_mask] = "Below $10,000 (Rule_6)"
    violations = violations.assign(Action=actions, Threshold_Status=ts)

    # Preserve user-edited role/comments from the existing session (by matching
    # invoice_number + source + row data, since row_index has been re-numbered).
    with db_read() as conn:
        saved_edits = conn.execute(
            "SELECT invoice_number, source_file_name, role, comments, action "
            "FROM duplicate_records WHERE session_id = ? AND (role != '' OR comments != '' OR action != 'Positive')",
            (active_session_id,),
        ).fetchall()
    saved_map = {}
    for r in saved_edits:
        key = (str(r["invoice_number"] or ""), str(r["source_file_name"] or ""))
        saved_map[key] = {"role": r["role"] or "", "comments": r["comments"] or "", "action": r["action"]}

    total_records = int(len(combined))
    dup_count = int(len(violations))

    with db_write() as conn:
        # Deactivate old and create a new session
        conn.execute("UPDATE upload_sessions SET is_active = 0 WHERE is_active = 1")
        cur = conn.execute(
            "INSERT INTO upload_sessions(created_by, label, total_records, duplicate_count, status, is_active) "
            "VALUES (?, ?, ?, ?, 'complete', 1)",
            (user.id, f"Appended {file.filename}", total_records, dup_count),
        )
        new_session_id = cur.lastrowid

        # Carry forward original source files from the previous session
        prev_files = conn.execute(
            "SELECT filename, source_name, record_count, column_count, size_bytes FROM source_files WHERE session_id = ?",
            (active_session_id,),
        ).fetchall()
        for pf in prev_files:
            conn.execute(
                "INSERT INTO source_files(session_id, filename, source_name, record_count, column_count, size_bytes) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (new_session_id, pf["filename"], pf["source_name"], pf["record_count"],
                 pf["column_count"], pf["size_bytes"]),
            )
        conn.execute(
            "INSERT INTO source_files(session_id, filename, source_name, record_count, column_count, size_bytes) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (new_session_id, file.filename, source_name, int(len(new_df)), int(new_df.shape[1]), int(len(raw))),
        )

        combined_rows = _combined_rows_for_db(combined, new_session_id)
        conn.executemany(
            "INSERT INTO combined_records(session_id, row_index, business_unit, currency, unique_invoice_id, "
            "invoice_number, invoice_date, invoice_amount, vendor_number, payment_id, payment_date, "
            "payment_amount, source_file_name, gin_num) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            combined_rows,
        )

        dup_rows = _duplicate_rows_for_db(violations, new_session_id)
        # Apply preserved edits where invoice# + source match
        patched_rows = []
        for row in dup_rows:
            # row positional: session_id, row_index, group_id, action, threshold_status, broken_rules, bws,
            # business_unit, unique_invoice_id, invoice_number, invoice_date, invoice_amount,
            # vendor_number, payment_id, payment_date, payment_amount, source_file_name, gin_num, updated_by
            (sess, rix, gid, act, tst, br, bws, bu, uiid, invn, invd, inva, vn, pid, pd_, pa, src, gin, ub) = row
            key = (str(invn or ""), str(src or ""))
            saved = saved_map.get(key)
            if saved:
                # Only override action if the user actively set one (not the default)
                if saved["action"] in ("Positive", "False Positive", "Below Threshold"):
                    act = saved["action"]
                patched_rows.append((sess, rix, gid, act, saved["role"], saved["comments"], tst, br, bws,
                                     bu, uiid, invn, invd, inva, vn, pid, pd_, pa, src, gin, ub))
            else:
                patched_rows.append((sess, rix, gid, act, "", "", tst, br, bws,
                                     bu, uiid, invn, invd, inva, vn, pid, pd_, pa, src, gin, ub))

        conn.executemany(
            "INSERT INTO duplicate_records(session_id, row_index, group_id, action, role, comments, "
            "threshold_status, broken_rules, broken_rules_with_source, business_unit, unique_invoice_id, "
            "invoice_number, invoice_date, invoice_amount, vendor_number, payment_id, payment_date, "
            "payment_amount, source_file_name, gin_num, updated_by) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            patched_rows,
        )

    log_action(user_id=user.id, username=user.username, action="append_file",
               entity="session", entity_id=str(new_session_id),
               details=f"appended {file.filename} ({len(new_df)} rows)")
    return ProcessResponse(session_id=new_session_id, total_records=total_records, duplicate_count=dup_count)


# -----------------------------------------------------------
# Internal: row-to-DB transformers
# -----------------------------------------------------------
def _combined_rows_for_db(combined: pd.DataFrame, session_id: int):
    """Build tuple rows matching the combined_records INSERT signature."""
    rows = []
    bu = _series_or_blank(combined, "Business Unit")
    cur = _series_or_blank(combined, "Currency")
    uiid = _series_or_blank(combined, "Unique Invoice ID/Reference")
    invn = _series_or_blank(combined, "Invoice Number")
    invd = _series_or_blank(combined, "Invoice Date")
    inva = _series_or_blank(combined, "Invoice Amount")
    vn = _series_or_blank(combined, "Vendor Number")
    pid = _series_or_blank(combined, "Payment ID/Reference")
    pd_ = _series_or_blank(combined, "Payment Date")
    pa = _series_or_blank(combined, "Payment Amount")
    src = _series_or_blank(combined, "Source_file_name")
    gin = _series_or_blank(combined, "GIN_Num")
    ri = _series_or_blank(combined, "Row_Index")

    for i in combined.index:
        rows.append((
            session_id,
            int(ri.loc[i]) if pd.notna(ri.loc[i]) else 0,
            _to_str(bu.loc[i]),
            _to_str(cur.loc[i]),
            _to_str(uiid.loc[i]),
            _to_str(invn.loc[i]),
            _to_str(invd.loc[i]),
            _amount_to_float(inva.loc[i]),
            _to_str(vn.loc[i]),
            _to_str(pid.loc[i]),
            _to_str(pd_.loc[i]),
            _amount_to_float(pa.loc[i]),
            _to_str(src.loc[i]),
            _to_str(gin.loc[i]),
        ))
    return rows


def _duplicate_rows_for_db(violations: pd.DataFrame, session_id: int):
    """Build tuple rows for duplicate_records INSERT."""
    rows = []
    bu = _series_or_blank(violations, "Business Unit")
    uiid = _series_or_blank(violations, "Unique Invoice ID/Reference")
    invn = _series_or_blank(violations, "Invoice Number")
    invd = _series_or_blank(violations, "Invoice Date")
    inva = _series_or_blank(violations, "Invoice Amount")
    vn = _series_or_blank(violations, "Vendor Number")
    pid = _series_or_blank(violations, "Payment ID/Reference")
    pd_ = _series_or_blank(violations, "Payment Date")
    pa = _series_or_blank(violations, "Payment Amount")
    src = _series_or_blank(violations, "Source_file_name")
    gin = _series_or_blank(violations, "GIN_Num")
    ri = _series_or_blank(violations, "Row_Index")
    gid = _series_or_blank(violations, "Group_ID")
    act = _series_or_blank(violations, "Action")
    tst = _series_or_blank(violations, "Threshold_Status")
    br = _series_or_blank(violations, "broken_rules")
    bws = _series_or_blank(violations, "broken_rules_with_source")

    for i in violations.index:
        rows.append((
            session_id,                                             # session_id
            int(ri.loc[i]) if pd.notna(ri.loc[i]) else 0,           # row_index
            int(gid.loc[i]) if pd.notna(gid.loc[i]) else None,      # group_id
            _to_str(act.loc[i]) or "Positive",                      # action
            _to_str(tst.loc[i]),                                    # threshold_status
            _to_str(br.loc[i]),                                     # broken_rules
            _to_str(bws.loc[i]),                                    # broken_rules_with_source
            _to_str(bu.loc[i]),
            _to_str(uiid.loc[i]),
            _to_str(invn.loc[i]),
            _to_str(invd.loc[i]),
            _amount_to_float(inva.loc[i]),
            _to_str(vn.loc[i]),
            _to_str(pid.loc[i]),
            _to_str(pd_.loc[i]),
            _amount_to_float(pa.loc[i]),
            _to_str(src.loc[i]),
            _to_str(gin.loc[i]),
            None,                                                   # updated_by
        ))
    return rows
