from __future__ import annotations

import shutil

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api import serializers as ser
from app.core.config import get_settings
from app.db import get_db
from app.models import (
    ApprovalStatus, GeneratedPost, PostStatus, PublishedPost, PublishStatus, RenderedVideo,
    RenderStatus, WorkflowJob,
)
from app.services import storage

router = APIRouter(prefix="/api", tags=["system"])


@router.get("/health")
def health() -> dict:
    return {"ok": True}


@router.get("/system/status")
def system_status() -> dict:
    s = get_settings()
    return {
        "claude": {"configured": s.claude_configured, "auth": s.claude_auth, "model": s.claude_model, "effort": s.claude_effort,
                   "fallbacks": s.claude_fallbacks},
        "meta": {"oauth_configured": s.meta_oauth_configured, "graph_version": s.meta_graph_version,
                 "redirect_uri": s.meta_redirect_uri},
        "ffmpeg": bool(shutil.which(s.ffmpeg_path)), "ffprobe": bool(shutil.which(s.ffprobe_path)),
        "database": "sqlite" if s.is_sqlite else "postgresql",
        "worker_in_process": s.run_worker_in_process,
    }


@router.get("/dashboard")
def dashboard(db: Session = Depends(get_db)) -> dict:
    def count(q) -> int:
        return db.scalar(select(func.count()).select_from(q.subquery())) or 0

    posts_by_status = dict(db.execute(select(GeneratedPost.status, func.count()).group_by(GeneratedPost.status)).all())
    stats = {
        "total_posts": sum(posts_by_status.values()),
        "draft_posts": posts_by_status.get(PostStatus.draft.value, 0),
        "approved_posts": posts_by_status.get(PostStatus.approved.value, 0),
        "rejected_posts": posts_by_status.get(PostStatus.rejected.value, 0),
        "videos_rendered": count(select(RenderedVideo.id).where(RenderedVideo.status == RenderStatus.rendered.value)),
        "videos_rendering": count(select(RenderedVideo.id).where(RenderedVideo.status.in_(["pending", "rendering"]))),
        "videos_failed": count(select(RenderedVideo.id).where(RenderedVideo.status == RenderStatus.failed.value)),
        "videos_awaiting_approval": count(select(RenderedVideo.id).where(
            RenderedVideo.status == RenderStatus.rendered.value,
            RenderedVideo.approval_status == ApprovalStatus.pending.value)),
        "scheduled_posts": count(select(PublishedPost.id).where(PublishedPost.status == PublishStatus.scheduled.value)),
        "published_posts": count(select(PublishedPost.id).where(PublishedPost.status == PublishStatus.published.value)),
        "publish_failed": count(select(PublishedPost.id).where(PublishedPost.status == PublishStatus.failed.value)),
    }
    recent_jobs = db.scalars(select(WorkflowJob).order_by(WorkflowJob.id.desc()).limit(15))
    recent_posts = db.scalars(select(GeneratedPost).order_by(GeneratedPost.updated_at.desc()).limit(12))
    stages: dict[str, int] = {}
    for p in db.scalars(select(GeneratedPost)):
        st = ser.workflow_stage(p)
        stages[st] = stages.get(st, 0) + 1
    return {"stats": stats, "stages": stages,
            "recent_jobs": [ser.job(j) for j in recent_jobs],
            "recent_posts": [ser.post(p) for p in recent_posts]}


@router.post("/system/cleanup")
def cleanup(dry_run: bool = True, db: Session = Depends(get_db)) -> dict:
    """Remove files no database row references, and the files of rejected videos."""
    referenced: set[str] = set()
    rejected_dirs: set[str] = set()
    for v in db.scalars(select(RenderedVideo)):
        paths = [v.video_path, v.image_path, v.thumbnail_path]
        dirs = {storage.relative(storage.resolve(p).parent) for p in paths if p}
        if v.approval_status == ApprovalStatus.rejected.value and not v.publications:
            rejected_dirs |= dirs
        else:
            referenced |= dirs
    # Never touch the output directory of a render that is still in progress.
    busy = {f"video_{i}_" for i in db.scalars(select(RenderedVideo.id).where(
        RenderedVideo.status.in_([RenderStatus.pending.value, RenderStatus.rendering.value])))}
    root = storage.media_root()
    orphan_dirs = [storage.relative(d) for d in (root / "renders").iterdir()
                   if d.is_dir() and storage.relative(d) not in referenced
                   and not any(d.name.startswith(b) for b in busy)]
    tmp_files = [storage.relative(f) for f in (root / "tmp").iterdir()]
    targets = sorted(set(orphan_dirs) | (rejected_dirs - referenced)) + tmp_files
    freed = sum(storage.dir_size(t) if storage.resolve(t).is_dir() else storage.resolve(t).stat().st_size
                for t in targets if storage.resolve(t).exists())
    if not dry_run:
        for t in targets:
            storage.delete(t)
        for v in db.scalars(select(RenderedVideo).where(RenderedVideo.approval_status == ApprovalStatus.rejected.value)):
            if v.video_path and not storage.resolve(v.video_path).exists():
                v.video_path = v.image_path = v.thumbnail_path = None
        db.commit()
    return {"dry_run": dry_run, "items": len(targets), "bytes": freed, "paths": targets[:100]}
