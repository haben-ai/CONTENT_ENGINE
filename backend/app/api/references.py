from __future__ import annotations

import hashlib
import io

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from PIL import Image, UnidentifiedImageError
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api import serializers as ser
from app.api.deps import ensure_defaults, get_or_404, read_upload
from app.db import get_db
from app.models import JobType, ReferenceScreenshot, StyleProfile, VideoTemplate
from app.services import jobs, storage, style
from app.services.claude import get_claude

router = APIRouter(prefix="/api", tags=["references"])
MIME = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}


@router.get("/references")
def list_references(db: Session = Depends(get_db)) -> list[dict]:
    return [ser.screenshot(s) for s in db.scalars(select(ReferenceScreenshot).order_by(ReferenceScreenshot.id.desc()))]


@router.post("/references")
async def upload_references(files: list[UploadFile] = File(...), db: Session = Depends(get_db)) -> dict:
    created, duplicates = [], []
    for f in files:
        data, ext = await read_upload(f, set(MIME))
        digest = hashlib.sha256(data).hexdigest()
        existing = db.scalar(select(ReferenceScreenshot).where(ReferenceScreenshot.sha256 == digest))
        if existing:
            duplicates.append(ser.screenshot(existing))
            continue
        try:
            img = Image.open(io.BytesIO(data))
            img.load()
        except (UnidentifiedImageError, OSError) as exc:
            raise HTTPException(400, f"{f.filename} is not a valid image") from exc
        rel, _ = storage.save_bytes(data, "screenshots", ext)
        s = ReferenceScreenshot(file_path=rel, original_filename=f.filename or "screenshot", mime_type=MIME[ext],
                                sha256=digest, width=img.width, height=img.height)
        db.add(s)
        db.flush()
        created.append(ser.screenshot(s))
    db.commit()
    return {"created": created, "duplicates": duplicates}


@router.delete("/references/{sid}")
def delete_reference(sid: int, db: Session = Depends(get_db)) -> dict:
    s = get_or_404(db, ReferenceScreenshot, sid)
    path = s.file_path
    db.delete(s)
    db.commit()
    storage.delete(path)
    return {"deleted": sid}


class AnalyzeRequest(BaseModel):
    screenshot_ids: list[int] = Field(min_length=1, max_length=style.MAX_IMAGES)
    name: str | None = Field(default=None, max_length=120)
    force: bool = False


@router.post("/styles/analyze")
def analyze(body: AnalyzeRequest, db: Session = Depends(get_db)) -> dict:
    screens = list(db.scalars(select(ReferenceScreenshot).where(ReferenceScreenshot.id.in_(body.screenshot_ids))))
    if len(screens) != len(set(body.screenshot_ids)):
        raise HTTPException(404, "One or more screenshots were not found")
    if not body.force:
        cached = db.scalar(select(StyleProfile).where(
            StyleProfile.source_hash == style.source_hash(screens, get_claude().model)))
        if cached:
            return {"cached": True, "style_profile": ser.style_profile(cached), "job": None}
    job = jobs.enqueue(db, JobType.analyze_style, body.model_dump())
    db.commit()
    return {"cached": False, "style_profile": None, "job": ser.job(job)}


@router.get("/styles")
def list_styles(db: Session = Depends(get_db)) -> list[dict]:
    return [ser.style_profile(s) for s in db.scalars(select(StyleProfile).order_by(StyleProfile.id.desc()))]


class StyleUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    properties: dict | None = None


@router.put("/styles/{sid}")
def update_style(sid: int, body: StyleUpdate, db: Session = Depends(get_db)) -> dict:
    s = get_or_404(db, StyleProfile, sid)
    if body.name:
        s.name = body.name
    if body.properties is not None:
        s.properties = {**(s.properties or {}), **body.properties}
        s.manually_edited = True
    db.commit()
    return ser.style_profile(s)


@router.delete("/styles/{sid}")
def delete_style(sid: int, db: Session = Depends(get_db)) -> dict:
    db.delete(get_or_404(db, StyleProfile, sid))
    db.commit()
    return {"deleted": sid}


class ApplyRequest(BaseModel):
    template_id: int | None = None   # default: the page's default template
    set_as_page_style: bool = True


@router.post("/styles/{sid}/apply")
def apply_style(sid: int, body: ApplyRequest, db: Session = Depends(get_db)) -> dict:
    s = get_or_404(db, StyleProfile, sid)
    prof = ensure_defaults(db)
    tid = body.template_id or prof.default_template_id
    t = get_or_404(db, VideoTemplate, tid) if tid else None
    if t is None:
        raise HTTPException(400, "No template to apply the style to")
    style.apply_to_template(t, s)
    if body.set_as_page_style:
        prof.style_profile_id = s.id
    db.commit()
    return {"template": ser.template(t), "profile": ser.profile(prof)}
