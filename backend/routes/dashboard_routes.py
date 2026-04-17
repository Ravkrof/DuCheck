from __future__ import annotations

import re
from collections import defaultdict
from typing import List

from fastapi import APIRouter, Depends, HTTPException

from core.auth import CurrentUser, get_current_user
from core.database import db_read
from core.duplicate_detection import DEFAULT_RULES

router = APIRouter(prefix="/api/dashboard", tags=["dashboard"])


def _active_session_id() -> int | None:
    with db_read() as conn:
        row = conn.execute(
            "SELECT id FROM upload_sessions WHERE is_active = 1 ORDER BY id DESC LIMIT 1"
        ).fetchone()
    return int(row["id"]) if row else None


@router.get("/stats")
def stats(user: CurrentUser = Depends(get_current_user)):
    sid = _active_session_id()
    if sid is None:
        return {
            "session": None,
            "totals": {"files": 0, "total_records": 0, "duplicates": 0, "clean": 0, "duplicate_pct": 0.0},
            "by_source": [],
            "by_rule": [],
            "by_action": [],
            "rules": [{"name": r["name"], "description": r["description"]} for r in DEFAULT_RULES],
        }

    with db_read() as conn:
        session = conn.execute(
            "SELECT id, created_at, label, total_records, duplicate_count FROM upload_sessions WHERE id = ?",
            (sid,),
        ).fetchone()

        sources = conn.execute(
            "SELECT source_name, filename, record_count, column_count, size_bytes FROM source_files WHERE session_id = ?",
            (sid,),
        ).fetchall()

        combined_totals = conn.execute(
            "SELECT source_file_name AS src, COUNT(*) AS c FROM combined_records WHERE session_id = ? GROUP BY source_file_name",
            (sid,),
        ).fetchall()

        dup_by_src = conn.execute(
            "SELECT source_file_name AS src, COUNT(*) AS c FROM duplicate_records WHERE session_id = ? GROUP BY source_file_name",
            (sid,),
        ).fetchall()

        dup_rules_rows = conn.execute(
            "SELECT broken_rules FROM duplicate_records WHERE session_id = ?",
            (sid,),
        ).fetchall()

        dup_actions = conn.execute(
            "SELECT action, COUNT(*) AS c FROM duplicate_records WHERE session_id = ? GROUP BY action",
            (sid,),
        ).fetchall()

        total_dupes = conn.execute(
            "SELECT COUNT(*) AS c FROM duplicate_records WHERE session_id = ?", (sid,),
        ).fetchone()["c"]

    combined_map = {r["src"]: r["c"] for r in combined_totals}
    dup_map = {r["src"]: r["c"] for r in dup_by_src}

    by_source = []
    total_records_all = 0
    for src, total in combined_map.items():
        dc = int(dup_map.get(src, 0))
        by_source.append({
            "source": src,
            "total": int(total),
            "duplicates": dc,
            "clean": int(total) - dc,
            "duplicate_pct": round((dc / total * 100) if total else 0.0, 2),
        })
        total_records_all += int(total)
    by_source.sort(key=lambda x: x["duplicates"], reverse=True)

    # Rules breakdown
    rule_counts: dict = defaultdict(int)
    rule_desc = {r["name"]: r["description"] for r in DEFAULT_RULES}
    for r in dup_rules_rows:
        s = r["broken_rules"] or ""
        for entry in s.split(";"):
            if ":" in entry:
                rule_name = entry.split(":", 1)[0]
                rule_counts[rule_name] += 1

    by_rule = [
        {"name": name, "description": rule_desc.get(name, name), "count": int(rule_counts.get(name, 0))}
        for name in rule_desc.keys()
    ]
    by_rule.sort(key=lambda x: x["count"], reverse=True)

    by_action = [{"action": r["action"], "count": int(r["c"])} for r in dup_actions]

    dup_pct = round((total_dupes / total_records_all * 100) if total_records_all else 0.0, 2)

    return {
        "session": dict(session) if session else None,
        "sources": [dict(s) for s in sources],
        "totals": {
            "files": len(sources),
            "total_records": total_records_all,
            "duplicates": int(total_dupes),
            "clean": total_records_all - int(total_dupes),
            "duplicate_pct": dup_pct,
        },
        "by_source": by_source,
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
