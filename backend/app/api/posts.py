from __future__ import annotations

import uuid
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.api import serializers as ser
from app.api.deps import ensure_defaults, get_or_404
from app.api.videos import RenderOptions, queue_renders
from app.db import get_db
from app.models import ContentCategory, GeneratedPost, JobType, MusicTrack, PostStatus, VideoTemplate
from app.services import content, jobs
from app.services.claude import ClaudeError, get_claude

router = APIRouter(prefix="/api", tags=["content"])


def _claude_call(fn, *args):
    try:
        return fn(*args)
    except ClaudeError as exc:
        raise HTTPException(502, str(exc)) from exc


# --------------------------------------------------------------------------- categories


@router.get("/categories")
def list_categories(db: Session = Depends(get_db)) -> list[dict]:
    ensure_defaults(db)
    counts = dict(db.execute(select(GeneratedPost.category_id, func.count()).group_by(GeneratedPost.category_id)).all())
    return [{"id": c.id, "name": c.name, "description": c.description, "is_builtin": c.is_builtin,
             "post_count": counts.get(c.id, 0)}
            for c in db.scalars(select(ContentCategory).order_by(ContentCategory.is_builtin.desc(), ContentCategory.name))]


class CategoryBody(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    description: str | None = Field(default=None, max_length=500)


@router.post("/categories")
def create_category(body: CategoryBody, db: Session = Depends(get_db)) -> dict:
    c = content.get_or_create_category(db, body.name)
    if body.description:
        c.description = body.description
    db.commit()
    return {"id": c.id, "name": c.name, "description": c.description, "is_builtin": c.is_builtin}


# --------------------------------------------------------------------------- generation


@router.post("/posts/generate")
def generate(params: content.GenerationParams, db: Session = Depends(get_db)) -> dict:
    prof = ensure_defaults(db)
    params.page_profile_id = params.page_profile_id or prof.id
    prof.last_generation_params = params.model_dump()
    batch_id = uuid.uuid4().hex[:12]
    job = jobs.enqueue(db, JobType.generate_posts, {"params": params.model_dump(), "batch_id": batch_id})
    db.commit()
    return {"batch_id": batch_id, "job": ser.job(job)}


@router.post("/posts/generate/repeat")
def generate_repeat(db: Session = Depends(get_db)) -> dict:
    prof = ensure_defaults(db)
    if not prof.last_generation_params:
        raise HTTPException(400, "No previous batch settings saved yet")
    return generate(content.GenerationParams(**prof.last_generation_params), db)


# --------------------------------------------------------------------------- CRUD


@router.get("/posts")
def list_posts(status: str | None = None, batch_id: str | None = None, category_id: int | None = None,
               q: str | None = None, limit: int = 200, db: Session = Depends(get_db)) -> list[dict]:
    query = select(GeneratedPost)
    if status:
        query = query.where(GeneratedPost.status.in_(status.split(",")))
    if batch_id:
        query = query.where(GeneratedPost.batch_id == batch_id)
    if category_id:
        query = query.where(GeneratedPost.category_id == category_id)
    if q:
        like = f"%{q}%"
        query = query.where(or_(GeneratedPost.title.ilike(like), GeneratedPost.full_text.ilike(like)))
    posts = db.scalars(query.order_by(GeneratedPost.id.desc()).limit(min(limit, 500)))
    return [ser.post(p) for p in posts]


@router.get("/posts/{pid}")
def get_post(pid: int, db: Session = Depends(get_db)) -> dict:
    return ser.post(get_or_404(db, GeneratedPost, pid))


class PostUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=300)
    paragraphs: list[str] | None = Field(default=None, min_length=1, max_length=12)
    facebook_caption: str | None = Field(default=None, max_length=2200)
    hashtags: list[str] | None = Field(default=None, max_length=30)
    category: str | None = Field(default=None, min_length=2, max_length=80)
    music_track_id: int | None = None
    template_id: int | None = None
    duration_seconds: float | None = Field(default=None, ge=3, le=600)
    clear_music: bool = False


@router.put("/posts/{pid}")
def update_post(pid: int, body: PostUpdate, db: Session = Depends(get_db)) -> dict:
    p = get_or_404(db, GeneratedPost, pid)
    if body.paragraphs is not None:
        if not any(x.strip() for x in body.paragraphs):
            raise HTTPException(400, "Post text cannot be empty")
        if [x.strip() for x in body.paragraphs if x.strip()] != p.paragraphs:
            content.apply_text(p, body.paragraphs)
            if p.status == PostStatus.approved.value:
                p.status = PostStatus.draft.value  # edited text needs re-approval
    if body.title is not None:
        p.title = body.title
    if body.facebook_caption is not None:
        p.facebook_caption = body.facebook_caption
    if body.hashtags is not None:
        p.hashtags = content.normalize_hashtags(body.hashtags)
    if body.category:
        p.category_id = content.get_or_create_category(db, body.category).id
    if body.music_track_id is not None:
        get_or_404(db, MusicTrack, body.music_track_id)
        p.music_track_id = body.music_track_id
    if body.clear_music:
        p.music_track_id = None
    if body.template_id is not None:
        get_or_404(db, VideoTemplate, body.template_id)
        p.template_id = body.template_id
    if body.duration_seconds is not None:
        p.duration_seconds = body.duration_seconds
    db.commit()
    return ser.post(p)


@router.delete("/posts/{pid}")
def delete_post(pid: int, db: Session = Depends(get_db)) -> dict:
    from app.services import storage

    p = get_or_404(db, GeneratedPost, pid)
    if any(pub for v in p.videos for pub in v.publications):
        raise HTTPException(400, "Post has publications; reject it instead of deleting")
    dirs = {storage.relative(storage.resolve(v.video_path).parent) for v in p.videos if v.video_path}
    db.delete(p)
    db.commit()
    for d in dirs:
        storage.delete(d)
    return {"deleted": pid}


# --------------------------------------------------------------------------- review actions


def _set_status(db: Session, p: GeneratedPost, status: PostStatus) -> None:
    p.status = status.value
    if status == PostStatus.approved:
        prof = ensure_defaults(db)
        if prof.auto_render_on_approval and not p.videos and not jobs.active_job_for(
                db, post_id=p.id, job_type=JobType.render_video):
            queue_renders(db, [p], RenderOptions())


@router.post("/posts/{pid}/approve")
def approve(pid: int, db: Session = Depends(get_db)) -> dict:
    p = get_or_404(db, GeneratedPost, pid)
    _set_status(db, p, PostStatus.approved)
    db.commit()
    return ser.post(p)


@router.post("/posts/{pid}/reject")
def reject(pid: int, db: Session = Depends(get_db)) -> dict:
    p = get_or_404(db, GeneratedPost, pid)
    _set_status(db, p, PostStatus.rejected)
    db.commit()
    return ser.post(p)


@router.post("/posts/{pid}/regenerate")
def regenerate(pid: int, db: Session = Depends(get_db)) -> dict:
    p = get_or_404(db, GeneratedPost, pid)
    _claude_call(content.regenerate_post, db, get_claude(), p)
    db.commit()
    return ser.post(p)


class ImproveBody(BaseModel):
    instruction: str = Field(default="", max_length=1000)


@router.post("/posts/{pid}/improve")
def improve(pid: int, body: ImproveBody, db: Session = Depends(get_db)) -> dict:
    p = get_or_404(db, GeneratedPost, pid)
    _claude_call(content.improve_post, db, get_claude(), p, body.instruction)
    db.commit()
    return ser.post(p)


@router.post("/posts/{pid}/caption")
def caption(pid: int, db: Session = Depends(get_db)) -> dict:
    p = get_or_404(db, GeneratedPost, pid)
    _claude_call(content.generate_caption, db, get_claude(), p)
    db.commit()
    return ser.post(p)


@router.post("/posts/{pid}/review")
def review(pid: int, db: Session = Depends(get_db)) -> dict:
    p = get_or_404(db, GeneratedPost, pid)
    _claude_call(content.review_post, db, get_claude(), p)
    db.commit()
    return ser.post(p)


class BulkBody(BaseModel):
    post_ids: list[int] = Field(min_length=1, max_length=200)
    action: Literal["approve", "reject", "delete"]


@router.post("/posts/bulk")
def bulk(body: BulkBody, db: Session = Depends(get_db)) -> dict:
    from app.services import storage

    posts = list(db.scalars(select(GeneratedPost).where(GeneratedPost.id.in_(body.post_ids))))
    done, dirs = [], set()
    for p in posts:
        if body.action == "delete":
            if any(v.publications for v in p.videos):
                continue
            dirs |= {storage.relative(storage.resolve(v.video_path).parent) for v in p.videos if v.video_path}
            db.delete(p)
        else:
            _set_status(db, p, PostStatus.approved if body.action == "approve" else PostStatus.rejected)
        done.append(p.id)
    db.commit()
    for d in dirs:
        storage.delete(d)
    return {"action": body.action, "post_ids": done}
