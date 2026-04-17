"""
Endpoints for the duplicate records grid.

The most important endpoint here is `POST /api/duplicates/query`:

    - Server-side pagination
    - Server-side sorting
    - Per-column multi-value filters with OR semantics within a column
      (AND semantics across columns)
    - Typed filters: numeric columns compare numerically (so `group_id = 2`
      does NOT match 20, 12, 200, …); text columns use substring match.
    - Operators for numeric filters: `>`, `>=`, `<`, `<=`, `=`, `!=` and
      `a-b` range shorthand. Plain numbers are treated as exact equality.

This endpoint is the hot path for the UI grid; the schema indexes (see
`core/database.py`) were chosen to match its filter/sort patterns.
"""
from __future__ import annotations

import csv
import io
import re
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from core.auth import CurrentUser, get_current_user
from core.database import db_read, db_write, log_action

router = APIRouter(prefix="/api/duplicates", tags=["duplicates"])

ACTION_OPTIONS = {"Positive", "False Positive", "Below Threshold"}
ROLE_OPTIONS = {"", "Maker", "Checker"}

# Columns the grid may filter / sort on, plus their SQL names and data type.
# The type controls how values are matched: numeric columns do typed
# comparison, text columns do substring match.
_COLUMN_SPECS: Dict[str, Dict[str, str]] = {
    "id":                       {"sql": "id",                       "type": "number"},
    "row_index":                {"sql": "row_index",                "type": "number"},
    "group_id":                 {"sql": "group_id",                 "type": "number"},
    "action":                   {"sql": "action",                   "type": "text"},
    "role":                     {"sql": "role",                     "type": "text"},
    "comments":                 {"sql": "comments",                 "type": "text"},
    "threshold_status":         {"sql": "threshold_status",         "type": "text"},
    "broken_rules":             {"sql": "broken_rules",             "type": "text"},
    "broken_rules_with_source": {"sql": "broken_rules_with_source", "type": "text"},
    "business_unit":            {"sql": "business_unit",            "type": "text"},
    "unique_invoice_id":        {"sql": "unique_invoice_id",        "type": "text"},
    "invoice_number":           {"sql": "invoice_number",           "type": "text"},
    "invoice_date":             {"sql": "invoice_date",             "type": "text"},
    "invoice_amount":           {"sql": "invoice_amount",           "type": "number"},
    "vendor_number":            {"sql": "vendor_number",            "type": "text"},
    "payment_id":               {"sql": "payment_id",               "type": "text"},
    "payment_date":             {"sql": "payment_date",             "type": "text"},
    "payment_amount":           {"sql": "payment_amount",           "type": "number"},
    "source_file_name":         {"sql": "source_file_name",         "type": "text"},
    "gin_num":                  {"sql": "gin_num",                  "type": "text"},
    "updated_at":               {"sql": "updated_at",               "type": "text"},
    "version":                  {"sql": "version",                  "type": "number"},
}
_DEFAULT_PAGE_SIZE = 200
_MAX_PAGE_SIZE = 2000


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _get_active_session_id() -> Optional[int]:
    with db_read() as conn:
        row = conn.execute(
            "SELECT id FROM upload_sessions WHERE is_active = 1 "
            "ORDER BY id DESC LIMIT 1"
        ).fetchone()
    return int(row["id"]) if row else None


_NUMERIC_OPERATORS = ("<=", ">=", "!=", "==", "<>", "=", "<", ">")


def _parse_numeric_clause(raw: str) -> Optional[tuple]:
    """Parse a single numeric filter chip into `(sql_fragment, params)`.

    Supports: `>10`, `>=10`, `<10`, `<=10`, `=10`, `==10`, `!=10`, `<>10`,
    `10-20` range, or plain `10` (exact match).
    """
    s = raw.strip()
    if not s:
        return None

    # Range: `a-b`, supporting leading sign on `a`.
    m = re.match(r"^(-?\d+(?:\.\d+)?)\s*-\s*(-?\d+(?:\.\d+)?)$", s)
    if m:
        lo, hi = float(m.group(1)), float(m.group(2))
        if lo > hi:
            lo, hi = hi, lo
        return ("(? <= ? AND ? <= ?)", None)  # placeholder replaced below

    for op in _NUMERIC_OPERATORS:
        if s.startswith(op):
            num_part = s[len(op):].strip()
            try:
                v = float(num_part)
            except ValueError:
                return None
            norm = "=" if op in ("=", "==") else ("<>" if op == "!=" else op)
            return (f"{{col}} {norm} ?", (v,))

    try:
        v = float(s)
    except ValueError:
        return None
    # Accept both int and float equality.
    return ("{col} = ?", (v,))


def _numeric_clause(col: str, raw: str) -> Optional[tuple]:
    """Build a SQL clause + params for a single numeric filter chip."""
    s = raw.strip()
    if not s:
        return None

    # Range: `a-b`
    m = re.match(r"^(-?\d+(?:\.\d+)?)\s*-\s*(-?\d+(?:\.\d+)?)$", s)
    if m:
        lo, hi = float(m.group(1)), float(m.group(2))
        if lo > hi:
            lo, hi = hi, lo
        return (f"({col} BETWEEN ? AND ?)", [lo, hi])

    for op in _NUMERIC_OPERATORS:
        if s.startswith(op):
            num_part = s[len(op):].strip()
            try:
                v = float(num_part)
            except ValueError:
                return None
            norm = "=" if op in ("=", "==") else ("<>" if op == "!=" else op)
            return (f"({col} {norm} ?)", [v])

    try:
        v = float(s)
    except ValueError:
        return None
    return (f"({col} = ?)", [v])


def _text_clause(col: str, raw: str) -> Optional[tuple]:
    """Build an ILIKE-style LOWER() substring clause for text columns."""
    s = raw.strip()
    if not s:
        return None
    # `=val` on a text column = exact (case-insensitive) match
    if s.startswith("="):
        return (f"LOWER(COALESCE({col}, '')) = ?", [s[1:].strip().lower()])
    if s.startswith("!=") or s.startswith("<>"):
        return (
            f"LOWER(COALESCE({col}, '')) NOT LIKE ?",
            [f"%{s[2:].strip().lower()}%"],
        )
    return (f"LOWER(COALESCE({col}, '')) LIKE ?", [f"%{s.lower()}%"])


def _build_where_for_filter(
    col: str,
    spec: Dict[str, str],
    values: List[str],
) -> Optional[tuple]:
    """Combine all per-column chips into a single SQL OR clause."""
    if not values:
        return None
    sql_col = spec["sql"]
    pieces: List[str] = []
    params: List[Any] = []
    builder = _numeric_clause if spec["type"] == "number" else _text_clause
    for raw in values:
        res = builder(sql_col, raw)
        if res is None:
            continue
        frag, frag_params = res
        pieces.append(frag)
        params.extend(frag_params)
    if not pieces:
        return None
    return ("(" + " OR ".join(pieces) + ")", params)


def _row_to_dict(row) -> Dict[str, Any]:
    d = dict(row)
    # SQLite stores NUMERIC as int or float — convert to native for JSON.
    for k in ("invoice_amount", "payment_amount"):
        v = d.get(k)
        if v is None:
            continue
        try:
            d[k] = float(v)
        except Exception:
            pass
    return d


# ---------------------------------------------------------------------------
# API models
# ---------------------------------------------------------------------------
class ColumnFilter(BaseModel):
    """Per-column filter with OR-semantics over its values."""

    values: List[str] = Field(default_factory=list)


class QueryRequest(BaseModel):
    session_id: Optional[int] = None
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=_DEFAULT_PAGE_SIZE, ge=1, le=_MAX_PAGE_SIZE)
    sort_by: Optional[str] = "group_id"
    sort_dir: str = Field(default="asc", pattern="^(?i)(asc|desc)$")
    global_search: Optional[str] = None
    filters: Dict[str, ColumnFilter] = Field(default_factory=dict)


class QueryResponse(BaseModel):
    session_id: Optional[int]
    page: int
    page_size: int
    total: int
    total_filtered: int
    rows: List[Dict[str, Any]]


class DuplicateEdit(BaseModel):
    id: int
    action: Optional[str] = None
    role: Optional[str] = None
    comments: Optional[str] = None
    version: int = Field(..., description="Optimistic concurrency token")


class BulkEditRequest(BaseModel):
    edits: List[DuplicateEdit]


class BulkEditResponse(BaseModel):
    applied: int
    conflicts: List[int]
    updated: List[dict]


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------
@router.get("/active")
def get_active_session(user: CurrentUser = Depends(get_current_user)):
    """Return metadata about the active session — **without** the records
    themselves. The grid fetches records via `/query` so we never ship
    thousands of rows we don't need."""
    sid = _get_active_session_id()
    if sid is None:
        return {"session": None, "sources": [], "totals": None}

    with db_read() as conn:
        session = conn.execute(
            "SELECT id, created_at, created_by, label, total_records, duplicate_count "
            "FROM upload_sessions WHERE id = ?",
            (sid,),
        ).fetchone()
        sources = conn.execute(
            "SELECT filename, source_name, record_count, column_count, size_bytes, uploaded_at "
            "FROM source_files WHERE session_id = ? ORDER BY id",
            (sid,),
        ).fetchall()
        totals_row = conn.execute(
            "SELECT COUNT(*) AS duplicates, "
            "       SUM(CASE WHEN action = 'Positive' THEN 1 ELSE 0 END) AS positive, "
            "       SUM(CASE WHEN action = 'False Positive' THEN 1 ELSE 0 END) AS false_positive, "
            "       SUM(CASE WHEN action = 'Below Threshold' THEN 1 ELSE 0 END) AS below_threshold "
            "  FROM duplicate_records WHERE session_id = ?",
            (sid,),
        ).fetchone()

    return {
        "session": dict(session) if session else None,
        "sources": [dict(s) for s in sources],
        "totals": dict(totals_row) if totals_row else None,
    }


@router.post("/query", response_model=QueryResponse)
def query_duplicates(req: QueryRequest, user: CurrentUser = Depends(get_current_user)):
    """Paginated, filtered, sorted duplicate records for the grid."""
    sid = req.session_id or _get_active_session_id()
    if sid is None:
        return QueryResponse(
            session_id=None, page=1, page_size=req.page_size,
            total=0, total_filtered=0, rows=[],
        )

    where_sql = ["session_id = ?"]
    where_params: List[Any] = [sid]

    # Column filters
    for col_key, cf in req.filters.items():
        spec = _COLUMN_SPECS.get(col_key)
        if not spec or not cf.values:
            continue
        built = _build_where_for_filter(col_key, spec, cf.values)
        if built is None:
            continue
        frag, params = built
        where_sql.append(frag)
        where_params.extend(params)

    # Global search (only scans text-ish columns to stay quick).
    if req.global_search and req.global_search.strip():
        needle = f"%{req.global_search.strip().lower()}%"
        text_cols = [
            "action", "role", "comments", "threshold_status",
            "broken_rules", "broken_rules_with_source", "business_unit",
            "unique_invoice_id", "invoice_number", "invoice_date",
            "vendor_number", "payment_id", "payment_date",
            "source_file_name", "gin_num",
        ]
        frags = [f"LOWER(COALESCE({c}, '')) LIKE ?" for c in text_cols]
        # Numeric-looking global searches also match the stringified amounts
        # and row/group ids.
        frags.extend([
            "CAST(row_index AS TEXT) LIKE ?",
            "CAST(group_id AS TEXT) LIKE ?",
            "CAST(invoice_amount AS TEXT) LIKE ?",
            "CAST(payment_amount AS TEXT) LIKE ?",
        ])
        where_sql.append("(" + " OR ".join(frags) + ")")
        where_params.extend([needle] * len(frags))

    where_clause = " AND ".join(where_sql)

    # Validate sort column; otherwise fall back to group_id.
    sort_key = req.sort_by or "group_id"
    if sort_key not in _COLUMN_SPECS:
        sort_key = "group_id"
    sort_sql_col = _COLUMN_SPECS[sort_key]["sql"]
    sort_dir = "DESC" if str(req.sort_dir).lower() == "desc" else "ASC"

    # When sorting by anything other than group_id/row_index, keep rows from
    # the same group together as a secondary key so the visual layout stays
    # consistent with the user's expectation ("same Group ID rows together").
    if sort_key == "group_id":
        order_by = (
            f"CASE WHEN group_id IS NULL THEN 1 ELSE 0 END, "
            f"group_id {sort_dir}, row_index ASC"
        )
    elif sort_key == "row_index":
        order_by = f"row_index {sort_dir}"
    else:
        order_by = (
            f"{sort_sql_col} {sort_dir}, "
            f"CASE WHEN group_id IS NULL THEN 1 ELSE 0 END, "
            f"group_id ASC, row_index ASC"
        )

    offset = (req.page - 1) * req.page_size

    with db_read() as conn:
        total = conn.execute(
            "SELECT COUNT(*) FROM duplicate_records WHERE session_id = ?",
            (sid,),
        ).fetchone()[0]
        total_filtered = conn.execute(
            f"SELECT COUNT(*) FROM duplicate_records WHERE {where_clause}",
            where_params,
        ).fetchone()[0]
        rows = conn.execute(
            f"""
            SELECT id, session_id, row_index, group_id, action, role, comments,
                   threshold_status, broken_rules, broken_rules_with_source,
                   business_unit, unique_invoice_id, invoice_number,
                   invoice_date, invoice_amount, vendor_number, payment_id,
                   payment_date, payment_amount, source_file_name, gin_num,
                   updated_at, version
              FROM duplicate_records
             WHERE {where_clause}
             ORDER BY {order_by}
             LIMIT ? OFFSET ?
            """,
            (*where_params, req.page_size, offset),
        ).fetchall()

    return QueryResponse(
        session_id=sid,
        page=req.page,
        page_size=req.page_size,
        total=int(total),
        total_filtered=int(total_filtered),
        rows=[_row_to_dict(r) for r in rows],
    )


@router.get("/sessions")
def list_sessions(user: CurrentUser = Depends(get_current_user)):
    with db_read() as conn:
        rows = conn.execute(
            "SELECT us.id, us.created_at, us.label, us.total_records, us.duplicate_count, us.is_active, "
            "u.username AS created_by FROM upload_sessions us "
            "LEFT JOIN users u ON u.id = us.created_by ORDER BY us.id DESC"
        ).fetchall()
    return [dict(r) for r in rows]


@router.post("/edits", response_model=BulkEditResponse)
def apply_edits(req: BulkEditRequest, user: CurrentUser = Depends(get_current_user)):
    if not req.edits:
        return BulkEditResponse(applied=0, conflicts=[], updated=[])

    conflicts: List[int] = []
    updated: List[dict] = []

    with db_write() as conn:
        for edit in req.edits:
            row = conn.execute(
                "SELECT id, action, role, comments, version FROM duplicate_records WHERE id = ?",
                (edit.id,),
            ).fetchone()
            if not row:
                conflicts.append(edit.id)
                continue
            if int(row["version"]) != int(edit.version):
                # Another user updated this record first.
                conflicts.append(edit.id)
                continue

            new_action = edit.action if edit.action is not None else row["action"]
            new_role = edit.role if edit.role is not None else row["role"]
            new_comments = edit.comments if edit.comments is not None else row["comments"]

            if new_action not in ACTION_OPTIONS:
                new_action = row["action"]
            if new_role not in ROLE_OPTIONS:
                new_role = row["role"]

            conn.execute(
                "UPDATE duplicate_records SET action = ?, role = ?, comments = ?, "
                "updated_at = strftime('%Y-%m-%dT%H:%M:%fZ','now'), updated_by = ?, "
                "version = version + 1 WHERE id = ?",
                (new_action, new_role or "", new_comments or "", user.id, edit.id),
            )
            refreshed = conn.execute(
                "SELECT id, action, role, comments, version, updated_at "
                "FROM duplicate_records WHERE id = ?",
                (edit.id,),
            ).fetchone()
            updated.append(dict(refreshed))

    log_action(
        user_id=user.id, username=user.username, action="edit_duplicates",
        entity="duplicate_records", entity_id=None,
        details=f"updated={len(updated)} conflicts={len(conflicts)}",
    )
    return BulkEditResponse(applied=len(updated), conflicts=conflicts, updated=updated)


@router.get("/export")
def export_csv(scope: str = Query("all"), user: CurrentUser = Depends(get_current_user)):
    sid = _get_active_session_id()
    if sid is None:
        raise HTTPException(404, "No active session")

    where = "session_id = ?"
    params: list = [sid]
    if scope == "active":
        where += " AND action = 'Positive'"
    elif scope == "false_positive":
        where += " AND action = 'False Positive'"
    elif scope == "below_threshold":
        where += " AND action = 'Below Threshold'"

    with db_read() as conn:
        rows = conn.execute(
            f"""
            SELECT row_index as "Row_Index", group_id as "Group_ID", action as "Action",
                   role as "Role", comments as "Comments", threshold_status as "Threshold_Status",
                   broken_rules, broken_rules_with_source, business_unit as "Business Unit",
                   unique_invoice_id as "Unique Invoice ID/Reference",
                   invoice_number as "Invoice Number", invoice_date as "Invoice Date",
                   invoice_amount as "Invoice Amount", vendor_number as "Vendor Number",
                   payment_id as "Payment ID/Reference", payment_date as "Payment Date",
                   payment_amount as "Payment Amount", source_file_name as "Source_file_name",
                   gin_num as "GIN_Num"
              FROM duplicate_records
             WHERE {where}
             ORDER BY CASE WHEN group_id IS NULL THEN 1 ELSE 0 END, group_id, row_index
            """,
            params,
        ).fetchall()

    def iter_csv():
        output = io.StringIO()
        writer = csv.writer(output)
        if rows:
            headers = list(rows[0].keys())
            writer.writerow(headers)
            yield output.getvalue()
            output.seek(0); output.truncate()
            for r in rows:
                writer.writerow([r[h] for h in headers])
                yield output.getvalue()
                output.seek(0); output.truncate()
        else:
            writer.writerow(["No records"])
            yield output.getvalue()

    log_action(
        user_id=user.id, username=user.username, action="export_csv",
        entity="session", entity_id=str(sid),
        details=f"scope={scope}; rows={len(rows)}",
    )
    return StreamingResponse(
        iter_csv(),
        media_type="text/csv",
        headers={
            "Content-Disposition": (
                f'attachment; filename="duplicates_{scope}_session{sid}.csv"'
            ),
        },
    )
