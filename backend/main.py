"""
DuCheck FastAPI server.

Run:
    uvicorn main:app --host 0.0.0.0 --port 8000 --reload
"""
from __future__ import annotations

import logging
import os
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, JSONResponse

from core.auth import seed_default_admin_if_empty
from core.database import init_db, log_action
from core.dataset import migrate_legacy_sessions, start_retention_worker
from routes.auth_routes import router as auth_router
from routes.dashboard_routes import router as dashboard_router
from routes.duplicates_routes import router as duplicates_router
from routes.files_routes import router as files_router


# ----------- logging -----------
BACKEND_DIR = Path(__file__).resolve().parent
LOG_DIR = BACKEND_DIR / "logs"
LOG_DIR.mkdir(exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler(LOG_DIR / "ducheck.log", encoding="utf-8"),
    ],
)
logger = logging.getLogger("ducheck")


# ----------- app -----------
app = FastAPI(title="DuCheck", version="3.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # tighten in production
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Assets: brand logo and other static resources
ASSETS_DIR = BACKEND_DIR / "assets"
ASSETS_DIR.mkdir(exist_ok=True)
app.mount("/assets", StaticFiles(directory=str(ASSETS_DIR)), name="assets")

app.include_router(auth_router)
app.include_router(files_router)
app.include_router(duplicates_router)
app.include_router(dashboard_router)


@app.on_event("startup")
def on_startup():
    init_db()
    seed_default_admin_if_empty()
    migrate_legacy_sessions()
    # Purges rows older than the retention window and re-runs detection,
    # now and then every DUCHECK_RETENTION_CHECK_HOURS.
    start_retention_worker()
    logger.info("DuCheck backend ready. DB initialised.")
    log_action(user_id=None, username="system", action="startup", entity="server",
               details=f"assets={ASSETS_DIR}")


@app.get("/api/health")
def health():
    return {"ok": True, "name": "DuCheck", "version": app.version}


@app.exception_handler(Exception)
async def global_exc_handler(request, exc):
    logger.exception("Unhandled error on %s %s", request.method, request.url.path)
    return JSONResponse(status_code=500, content={"detail": "Internal server error"})


# Optionally serve the built React app if the frontend has been compiled
FRONT_BUILD = BACKEND_DIR.parent / "frontend" / "dist"
if FRONT_BUILD.is_dir():
    app.mount("/app-assets", StaticFiles(directory=str(FRONT_BUILD / "app-assets")), name="front-assets")

    @app.get("/")
    def serve_index():
        return FileResponse(FRONT_BUILD / "index.html")

    @app.get("/{path:path}")
    def spa_fallback(path: str):
        candidate = FRONT_BUILD / path
        if candidate.is_file():
            return FileResponse(candidate)
        return FileResponse(FRONT_BUILD / "index.html")
