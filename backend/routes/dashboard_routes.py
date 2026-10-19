from __future__ import annotations

from collections import defaultdict

from fastapi import APIRouter, Depends

from core.auth import CurrentUser, get_current_user
from core.database import db_read
from core.dataset import retention_info
from core.duplicate_detection import DEFAULT_RULES

router = APIRouter(prefix="/api/dashboard", tags=["dashboard"])


def _pct(part: int, whole: int) -> float:
    return round((part / whole * 100) if whole else 0.0, 2)


@router.get("/stats")
def stats(user: CurrentUser = Depends(get_current_user)):
    """Statistics across the whole shared dataset (every team's files)."""
    with db_read() as conn:
        by_file_rows = conn.execute(
            """
            WITH rc AS (SELECT file_id, COUNT(*) AS c FROM records GROUP BY file_id),
                 dc AS (SELECT file_id, COUNT(*) AS c FROM duplicate_records GROUP BY file_id)
            SELECT f.id, f.filename, f.source_name, f.uploaded_at, f.uploaded_by_name,
                   COALESCE(rc.c, 0) AS total, COALESCE(dc.c, 0) AS duplicates
              FROM uploaded_files f
              LEFT JOIN rc ON rc.file_id = f.id
              LEFT JOIN dc ON dc.file_id = f.id
            """
        ).fetchall()

        by_uploader_rows = conn.execute(
            """
            WITH rc AS (SELECT file_id, COUNT(*) AS c FROM records GROUP BY file_id),
                 dc AS (SELECT file_id, COUNT(*) AS c FROM duplicate_records GROUP BY file_id)
            SELECT COALESCE(f.uploaded_by_name, 'unknown') AS name, COUNT(*) AS files,
                   COALESCE(SUM(rc.c), 0) AS records, COALESCE(SUM(dc.c), 0) AS duplicates,
                   MAX(f.uploaded_at) AS last_upload
              FROM uploaded_files f
              LEFT JOIN rc ON rc.file_id = f.id
              LEFT JOIN dc ON dc.file_id = f.id
             GROUP BY COALESCE(f.uploaded_by_name, 'unknown')
             ORDER BY records DESC
            """
        ).fetchall()

        # Records and duplicates per invoice month (rows whose Invoice Date
        # could not be parsed are grouped under "Unknown").
        month_rows = conn.execute(
            """
            SELECT COALESCE(substr(r.invoice_date_iso, 1, 7), 'Unknown') AS month,
                   COUNT(*) AS total, COUNT(d.id) AS duplicates
              FROM records r LEFT JOIN duplicate_records d ON d.id = r.id
             GROUP BY month ORDER BY month
            """
        ).fetchall()

        date_range = conn.execute(
            "SELECT MIN(invoice_date_iso) AS oldest, MAX(invoice_date_iso) AS newest FROM records"
        ).fetchone()
        last_upload = conn.execute(
            "SELECT filename, uploaded_at, uploaded_by_name FROM uploaded_files ORDER BY uploaded_at DESC, id DESC LIMIT 1"
        ).fetchone()

        dup_rules_rows = conn.execute("SELECT broken_rules FROM duplicate_records").fetchall()
        dup_actions = conn.execute(
            "SELECT action, COUNT(*) AS c FROM duplicate_records GROUP BY action"
        ).fetchall()

    by_file = []
    total_records = 0
    total_dupes = 0
    for r in by_file_rows:
        total, dc = int(r["total"]), int(r["duplicates"])
        by_file.append({
            "file_id": r["id"],
            "source": r["filename"],
            "uploaded_at": r["uploaded_at"],
            "uploaded_by": r["uploaded_by_name"],
            "total": total,
            "duplicates": dc,
            "clean": total - dc,
            "duplicate_pct": _pct(dc, total),
        })
        total_records += total
        total_dupes += dc
    by_file.sort(key=lambda x: x["duplicates"], reverse=True)

    by_uploader = [
        {
            "name": r["name"], "files": int(r["files"]), "records": int(r["records"]),
            "duplicates": int(r["duplicates"]), "last_upload": r["last_upload"],
        }
        for r in by_uploader_rows
    ]

    by_month = [
        {"month": r["month"], "total": int(r["total"]), "duplicates": int(r["duplicates"]),
         "clean": int(r["total"]) - int(r["duplicates"])}
        for r in month_rows
    ]

    # Rules breakdown
    rule_counts: dict = defaultdict(int)
    rule_desc = {r["name"]: r["description"] for r in DEFAULT_RULES}
    for r in dup_rules_rows:
        s = r["broken_rules"] or ""
        for entry in s.split(";"):
            if ":" in entry:
                rule_counts[entry.split(":", 1)[0]] += 1

    by_rule = [
        {"name": name, "description": rule_desc.get(name, name), "count": int(rule_counts.get(name, 0))}
        for name in rule_desc.keys()
    ]
    by_rule.sort(key=lambda x: x["count"], reverse=True)

    by_action = [{"action": r["action"], "count": int(r["c"])} for r in dup_actions]

    return {
        "totals": {
            "files": len(by_file),
            "contributors": len(by_uploader),
            "total_records": total_records,
            "duplicates": total_dupes,
            "clean": total_records - total_dupes,
            "duplicate_pct": _pct(total_dupes, total_records),
        },
        "retention": {
            **retention_info(),
            "oldest_invoice_date": date_range["oldest"],
            "newest_invoice_date": date_range["newest"],
        },
        "last_upload": dict(last_upload) if last_upload else None,
        "by_source": by_file,
        "by_uploader": by_uploader,
        "by_month": by_month,
        "by_rule": by_rule,
        "by_action": by_action,
        "rules": [{"name": r["name"], "description": r["description"]} for r in DEFAULT_RULES],
    }


@router.get("/audit")
def audit(limit: int = 200, user: CurrentUser = Depends(get_current_user)):
    with db_read() as conn:
        rows = conn.execute(
            "SELECT id, ts, username, action, entity, entity_id, details "
            "FROM audit_log ORDER BY id DESC LIMIT ?",
            (max(1, min(limit, 1000)),),
        ).fetchall()
    return [dict(r) for r in rows]
