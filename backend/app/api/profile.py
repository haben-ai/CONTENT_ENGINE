from __future__ import annotations

import io
from typing import Literal

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from PIL import Image, UnidentifiedImageError
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api import serializers as ser
from app.api.deps import ensure_defaults, read_upload
from app.db import get_db, utcnow
from app.models import MusicTrack, StyleProfile, VideoTemplate
from app.services import storage

router = APIRouter(prefix="/api/profile", tags=["profile"])
HEX = r"^#[0-9A-Fa-f]{6}$"


class ProfileUpdate(BaseModel):
    page_name: str | None = Field(default=None, min_length=1, max_length=120)
    username: str | None = Field(default=None, min_length=1, max_length=120)
    background_color: str | None = Field(default=None, pattern=HEX)
    text_color: str | None = Field(default=None, pattern=HEX)
    username_color: str | None = Field(default=None, pattern=HEX)
    font_family: str | None = Field(default=None, max_length=200)
    font_size: int | None = Field(default=None, ge=16, le=160)
    text_alignment: Literal["left", "center", "right", "justify"] | None = None
    show_verified_badge: bool | None = None
    # Must be true to display the badge: the owner confirms the page is verified by Meta.
    verified_attestation: bool | None = None
    default_duration_seconds: float | None = Field(default=None, ge=3, le=600)
    video_width: int | None = Field(default=None, ge=360, le=2160)
    video_height: int | None = Field(default=None, ge=640, le=3840)
    default_music_id: int | None = None
    default_template_id: int | None = None
    style_profile_id: int | None = None
    auto_render_on_approval: bool | None = None
    auto_publish: bool | None = None
    clear_fields: list[str] = Field(default_factory=list, description="Brand override fields to reset to template value")


CLEARABLE = {"background_color", "text_color", "username_color", "font_family", "font_size",
             "text_alignment", "default_music_id", "default_template_id", "style_profile_id"}


@router.get("")
def get_profile(db: Session = Depends(get_db)) -> dict:
    return ser.profile(ensure_defaults(db))


@router.put("")
def update_profile(body: ProfileUpdate, db: Session = Depends(get_db)) -> dict:
    p = ensure_defaults(db)
    data = body.model_dump(exclude_unset=True, exclude={"clear_fields", "verified_attestation"})
    for ref, model in (("default_music_id", MusicTrack), ("default_template_id", VideoTemplate),
                       ("style_profile_id", StyleProfile)):
        if data.get(ref) is not None and db.get(model, data[ref]) is None:
            raise HTTPException(400, f"{ref} does not exist")
    if (data.get("video_width") or p.video_width) % 2 or (data.get("video_height") or p.video_height) % 2:
        raise HTTPException(400, "Video width and height must be even numbers (H.264 requirement)")
    for k, v in data.items():
        setattr(p, k, v)
    for k in body.clear_fields:
        if k in CLEARABLE:
            setattr(p, k, None)
    if body.verified_attestation is True:
        p.verified_attested_at = utcnow()
    elif body.verified_attestation is False or body.show_verified_badge is False:
        p.verified_attested_at = None
    if p.show_verified_badge and not p.verified_attested_at:
        raise HTTPException(400, "Confirm that this Facebook Page is verified by Meta to show the badge")
    db.commit()
    return ser.profile(p)


@router.post("/avatar")
async def upload_avatar(file: UploadFile = File(...), db: Session = Depends(get_db)) -> dict:
    data, _ = await read_upload(file, {".png", ".jpg", ".jpeg", ".webp"})
    try:
        img = Image.open(io.BytesIO(data))
        img.load()
    except (UnidentifiedImageError, OSError) as exc:
        raise HTTPException(400, "File is not a valid image") from exc
    # Square-crop to the centre and store a 512px PNG.
    side = min(img.size)
    left, top = (img.width - side) // 2, (img.height - side) // 2
    img = img.convert("RGB").crop((left, top, left + side, top + side)).resize((512, 512), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    p = ensure_defaults(db)
    old = p.profile_image_path
    p.profile_image_path, _ = storage.save_bytes(buf.getvalue(), "profile", ".png")
    db.commit()
    storage.delete(old)
    return ser.profile(p)
