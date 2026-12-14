from __future__ import annotations

from typing import TypeVar

from fastapi import HTTPException, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db import Base
from app.models import PageProfile, User, VideoTemplate
from app.services.templates import SOCIAL_POST_DEFAULTS

M = TypeVar("M", bound=Base)


def get_or_404(db: Session, model: type[M], obj_id: int) -> M:
    obj = db.get(model, obj_id)
    if obj is None:
        raise HTTPException(404, f"{model.__name__} {obj_id} not found")
    return obj


async def read_upload(file: UploadFile, allowed_ext: set[str]) -> tuple[bytes, str]:
    name = file.filename or "upload"
    ext = ("." + name.rsplit(".", 1)[-1].lower()) if "." in name else ""
    if ext not in allowed_ext:
        raise HTTPException(400, f"Unsupported file type '{ext}'. Allowed: {', '.join(sorted(allowed_ext))}")
    limit = get_settings().max_upload_mb * 1024 * 1024
    data = await file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(413, f"File exceeds {get_settings().max_upload_mb} MB")
    if not data:
        raise HTTPException(400, "Empty file")
    return data, ext


def ensure_defaults(db: Session) -> PageProfile:
    """Single-user installation: make sure the owner, a page profile and a template exist."""
    user = db.scalar(select(User).order_by(User.id))
    if user is None:
        user = User(display_name="Owner")
        db.add(user)
        db.flush()
    tmpl = db.scalar(select(VideoTemplate).order_by(VideoTemplate.id))
    if tmpl is None:
        tmpl = VideoTemplate(name="Reference text post", kind="social_post",
                             settings=dict(SOCIAL_POST_DEFAULTS), is_default=True)
        db.add(tmpl)
        db.flush()
    prof = db.scalar(select(PageProfile).order_by(PageProfile.id))
    if prof is None:
        prof = PageProfile(user_id=user.id, page_name="My Page", username="@mypage",
                           default_template_id=tmpl.id)
        db.add(prof)
        db.flush()
    from app.services.content import ensure_categories

    ensure_categories(db)
    db.commit()
    return prof
