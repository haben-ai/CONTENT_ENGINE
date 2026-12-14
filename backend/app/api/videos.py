from __future__ import annotations

import re
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api import serializers as ser
from app.api.deps import get_or_404
from app.db import get_db
from app.models import (
    ApprovalStatus, GeneratedPost, JobType, MusicTrack, PostStatus, RenderedVideo, RenderStatus,
)
from app.services import jobs, production, storage
from app.services.handlers import enqueue_render

router = APIRouter(prefix="/api/videos", tags=["videos"])


class RenderOptions(BaseModel):
    # default: post/page default music; track: one track for all; rotate: cycle through tracks; none: silent
    music_mode: Literal["default", "track", "rotate", "none"] = "default"
    music_track_ids: list[int] = Field(default_factory=list)
    template_id: int | None = None
    duration_seconds: float | None = Field(default=None, ge=3, le=600)
    volume: float | None = Field(default=None, ge=0, le=2)
    fade_in_seconds: float | None = Field(default=None, ge=0, le=30)
    fade_out_seconds: float | None = Field(default=None, ge=0, le=30)


class RenderRequest(RenderOptions):
    post_ids: list[int] = Field(min_length=1, max_length=200)


def queue_renders(db: Session, posts: list[GeneratedPost], opts: RenderOptions) -> list[RenderedVideo]:
    if opts.music_mode in ("track", "rotate") and not opts.music_track_ids:
        raise HTTPException(400, "Select at least one music track")
    for mid in opts.music_track_ids:
        get_or_404(db, MusicTrack, mid)
    created = []
    for i, p in enumerate(posts):
        music_id = None
        if opts.music_mode == "track":
            music_id = opts.music_track_ids[0]
        elif opts.music_mode == "rotate":
            music_id = opts.music_track_ids[i % len(opts.music_track_ids)]
        try:
            v = production.create_render(
                db, p, music_track_id=music_id, template_id=opts.template_id,
                duration=opts.duration_seconds, volume=opts.volume, fade_in=opts.fade_in_seconds,
                fade_out=opts.fade_out_seconds, no_music=opts.music_mode == "none")
        except production.ProductionError as exc:
            raise HTTPException(400, f"Post {p.id}: {exc}") from exc
        enqueue_render(db, v)
        created.append(v)
    return created


@router.post("/render")
def render(body: RenderRequest, db: Session = Depends(get_db)) -> dict:
    posts = list(db.scalars(select(GeneratedPost).where(GeneratedPost.id.in_(body.post_ids))
                           .order_by(GeneratedPost.id)))
    if len(posts) != len(set(body.post_ids)):
        raise HTTPException(404, "One or more posts not found")
    not_approved = [p.id for p in posts if p.status != PostStatus.approved.value]
    if not_approved:
        raise HTTPException(400, f"Approve these posts before rendering: {not_approved}")
    busy = [p.id for p in posts if jobs.active_job_for(db, post_id=p.id, job_type=JobType.render_video)]
    if busy:
        raise HTTPException(409, f"Already rendering: {busy}")
    videos = queue_renders(db, posts, body)
    db.commit()
    return {"videos": [ser.video_summary(v) for v in videos]}


@router.get("")
def list_videos(status: str | None = None, approval_status: str | None = None, latest_only: bool = True,
                db: Session = Depends(get_db)) -> list[dict]:
    q = select(RenderedVideo)
    if status:
        q = q.where(RenderedVideo.status.in_(status.split(",")))
    if approval_status:
        q = q.where(RenderedVideo.approval_status.in_(approval_status.split(",")))
    videos = list(db.scalars(q.order_by(RenderedVideo.id.desc()).limit(500)))
    if latest_only:
        seen: set[int] = set()
        videos = [v for v in videos if not (v.post_id in seen or seen.add(v.post_id))]
    return [ser.video(v) for v in videos]


@router.get("/{vid}")
def get_video(vid: int, db: Session = Depends(get_db)) -> dict:
    return ser.video(get_or_404(db, RenderedVideo, vid))


def _set_approval(db: Session, vid: int, status: ApprovalStatus) -> dict:
    v = get_or_404(db, RenderedVideo, vid)
    if v.status != RenderStatus.rendered.value:
        raise HTTPException(400, "Only successfully rendered videos can be reviewed")
    v.approval_status = status.value
    db.commit()
    return ser.video(v)


@router.post("/{vid}/approve")
def approve(vid: int, db: Session = Depends(get_db)) -> dict:
    return _set_approval(db, vid, ApprovalStatus.approved)


@router.post("/{vid}/reject")
def reject(vid: int, db: Session = Depends(get_db)) -> dict:
    return _set_approval(db, vid, ApprovalStatus.rejected)


class RerenderBody(BaseModel):
    music_track_id: int | None = None
    no_music: bool = False
    template_id: int | None = None
    duration_seconds: float | None = Field(default=None, ge=3, le=600)
    volume: float | None = Field(default=None, ge=0, le=2)
    fade_in_seconds: float | None = Field(default=None, ge=0, le=30)
    fade_out_seconds: float | None = Field(default=None, ge=0, le=30)


@router.post("/{vid}/rerender")
def rerender(vid: int, body: RerenderBody, db: Session = Depends(get_db)) -> dict:
    """Re-render with the post's current text and the given settings. Never regenerates text."""
    v = get_or_404(db, RenderedVideo, vid)
    if v.publications:
        raise HTTPException(400, "This video was already submitted to Facebook; render a new version from the post")
    if jobs.active_job_for(db, video_id=v.id):
        raise HTTPException(409, "This video is already rendering")
    if v.post.status != PostStatus.approved.value:
        raise HTTPException(400, "The post text was edited; approve it again before re-rendering")
    if body.music_track_id is not None:
        get_or_404(db, MusicTrack, body.music_track_id)
        v.music_track_id = body.music_track_id
    if body.no_music:
        v.music_track_id = None
    for field, attr in (("template_id", "template_id"), ("duration_seconds", "duration_seconds"),
                        ("volume", "audio_volume"), ("fade_in_seconds", "fade_in_seconds"),
                        ("fade_out_seconds", "fade_out_seconds")):
        val = getattr(body, field)
        if val is not None:
            setattr(v, attr, val)
    v.status, v.approval_status, v.progress, v.error = (
        RenderStatus.pending.value, ApprovalStatus.pending.value, 0, None)
    job = enqueue_render(db, v)
    db.commit()
    return {"video": ser.video(v), "job": ser.job(job)}


@router.get("/{vid}/download")
def download(vid: int, db: Session = Depends(get_db)) -> FileResponse:
    v = get_or_404(db, RenderedVideo, vid)
    if not v.video_path:
        raise HTTPException(404, "Video has not been rendered")
    path = storage.resolve(v.video_path)
    if not path.exists():
        raise HTTPException(404, "Video file is missing; re-render it")
    slug = re.sub(r"[^a-z0-9]+", "-", v.post.title.lower()).strip("-")[:50] or "video"
    return FileResponse(path, media_type="video/mp4", filename=f"{v.post_id:04d}-{slug}.mp4")


@router.delete("/{vid}")
def delete_video(vid: int, db: Session = Depends(get_db)) -> dict:
    v = get_or_404(db, RenderedVideo, vid)
    if v.publications:
        raise HTTPException(400, "Video has publication records and cannot be deleted")
    if jobs.active_job_for(db, video_id=v.id):
        raise HTTPException(409, "Video is rendering")
    d = storage.relative(storage.resolve(v.video_path).parent) if v.video_path else None
    db.delete(v)
    db.commit()
    storage.delete(d)
    return {"deleted": vid}
