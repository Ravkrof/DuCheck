"""
File endpoints for the shared dataset.

    POST   /api/files/preview         inspect CSVs without storing them
    POST   /api/files/upload          add one or more CSVs and re-run detection
    GET    /api/files                 every stored file: who, when, row counts
    POST   /api/files/delete          remove several files at once
    DELETE /api/files/{file_id}       remove one file
    GET    /api/files/retention       retention window + cutoff date
    POST   /api/files/retention/run   (admin) purge expired rows now
"""
from __future__ import annotations

from typing import List

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from core.auth import CurrentUser, get_current_user, require_admin
from core.database import db_read
from core.dataset import (
    DatasetError,
    Upload,
    dataset_totals,
    delete_files,
    ingest_files,
    preview_upload,
    purge_expired,
    retention_info,
)

router = APIRouter(prefix="/api/files", tags=["files"])


async def _read_uploads(files: List[UploadFile]) -> List[Upload]:
    if not files:
        raise HTTPException(400, "No files uploaded")
    out = []
    for f in files:
        out.append(Upload(filename=f.filename or "file.csv", raw=await f.read()))
    return out


@router.post("/preview")
async def preview_files(
    files: List[UploadFile] = File(...),
    user: CurrentUser = Depends(get_current_user),
):
    uploads = await _read_uploads(files)
    previews = await run_in_threadpool(lambda: [preview_upload(u.filename, u.raw) for u in uploads])
    total_records = sum(p["records"] for p in previews)
    return {
        "total_files": len(previews),
        "total_records": total_records,
        "avg_records": round(total_records / len(previews), 2) if previews else 0,
        "files": previews,
        "retention": retention_info(),
    }


@router.post("/upload")
async def upload_files(
    files: List[UploadFile] = File(...),
    note: str = Form(""),
    user: CurrentUser = Depends(get_current_user),
):
    """Add files to the shared dataset. Detection then re-runs across all
    stored data, so the new rows are checked against every team's history."""
    uploads = await _read_uploads(files)
    return await run_in_threadpool(
        ingest_files, uploads, user_id=user.id, username=user.username, note=note,
    )


@router.get("")
def list_files(user: CurrentUser = Depends(get_current_user)):
    with db_read() as conn:
        rows = conn.execute(
            """
            WITH rc AS (
                SELECT file_id, COUNT(*) AS c, MIN(invoice_date_iso) AS mn, MAX(invoice_date_iso) AS mx
                  FROM records GROUP BY file_id
            ), dc AS (
                SELECT file_id, COUNT(*) AS c, SUM(edited) AS e FROM duplicate_records GROUP BY file_id
            )
            SELECT f.id, f.filename, f.source_name, f.note, f.record_count, f.skipped_old, f.purged_count,
                   f.column_count, f.size_bytes, f.uploaded_at, f.uploaded_by, f.uploaded_by_name,
                   COALESCE(rc.c, 0) AS stored_count, rc.mn AS min_invoice_date, rc.mx AS max_invoice_date,
                   COALESCE(dc.c, 0) AS duplicate_count, COALESCE(dc.e, 0) AS reviewed_count
              FROM uploaded_files f
              LEFT JOIN rc ON rc.file_id = f.id
              LEFT JOIN dc ON dc.file_id = f.id
             ORDER BY f.uploaded_at DESC, f.id DESC
            """
        ).fetchall()
    files = []
    for r in rows:
        d = dict(r)
        d["can_delete"] = user.role == "admin" or d["uploaded_by"] == user.id
        files.append(d)
    return {"files": files, "retention": retention_info(), **dataset_totals()}


class DeleteRequest(BaseModel):
    ids: List[int] = Field(..., min_length=1)


def _delete(ids: List[int], user: CurrentUser):
    try:
        return delete_files(ids, user_id=user.id, username=user.username, is_admin=user.role == "admin")
    except DatasetError as e:
        raise HTTPException(e.status, str(e))


@router.post("/delete")
async def delete_many(body: DeleteRequest, user: CurrentUser = Depends(get_current_user)):
    return await run_in_threadpool(_delete, body.ids, user)


@router.delete("/{file_id}")
async def delete_one(file_id: int, user: CurrentUser = Depends(get_current_user)):
    return await run_in_threadpool(_delete, [file_id], user)


@router.get("/retention")
def get_retention(user: CurrentUser = Depends(get_current_user)):
    return retention_info()


@router.post("/retention/run")
async def run_retention(admin: CurrentUser = Depends(require_admin)):
    return await run_in_threadpool(lambda: purge_expired(user_id=admin.id, username=admin.username))
