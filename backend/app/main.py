from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.api import analytics, jobs, music, posts, profile, publishing, references, system, templates, videos
from app.core.config import BACKEND_DIR, get_settings
from app.core.logging import configure_logging
from app.services import storage

log = logging.getLogger(__name__)


def run_migrations() -> None:
    from alembic import command
    from alembic.config import Config

    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.attributes["skip_logging"] = True
    command.upgrade(cfg, "head")


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    configure_logging(settings.log_level)
    storage.media_root()
    if settings.secret_key in ("dev-insecure-change-me", "change-me"):
        log.warning("SECRET_KEY is the default value; set a random SECRET_KEY before connecting Facebook.")
    if settings.auto_migrate:
        run_migrations()
    from app.api.deps import ensure_defaults
    from app.db import SessionLocal

    with SessionLocal() as db:
        ensure_defaults(db)
    worker = None
    if settings.run_worker_in_process:
        from app.services.jobs import Worker

        worker = Worker()
        worker.start()
    log.info("Content Factory ready (Claude configured: %s, Meta OAuth configured: %s)",
             settings.claude_configured, settings.meta_oauth_configured)
    yield
    if worker:
        worker.stop()


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(title="Content Factory", version="1.0.0", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[o.strip() for o in settings.cors_origins.split(",") if o.strip()],
        allow_methods=["*"], allow_headers=["*"],
    )
    for r in (system, profile, references, templates, music, posts, videos, jobs, publishing, analytics):
        app.include_router(r.router)

    @app.exception_handler(storage.StorageError)
    async def _storage_error(_: Request, exc: storage.StorageError):
        return JSONResponse({"detail": str(exc)}, status_code=400)

    app.mount("/media", StaticFiles(directory=str(storage.media_root()), check_dir=False), name="media")

    # Serve the built frontend when present (production / Docker); Vite serves it in development.
    dist = BACKEND_DIR.parent / "frontend" / "dist"
    if dist.exists():
        app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

        @app.get("/{path:path}", include_in_schema=False)
        async def spa(path: str):
            if path.startswith(("api/", "media/")):
                return JSONResponse({"detail": "Not Found"}, status_code=404)
            f = (dist / path).resolve()
            if path and f.is_file() and dist.resolve() in f.parents:
                return FileResponse(f)
            return FileResponse(dist / "index.html")

    return app


app = create_app()
