from __future__ import annotations

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api import serializers as ser
from app.api.deps import get_or_404, read_upload
from app.db import get_db
from app.models import MusicTrack
from app.services import storage, video

router = APIRouter(prefix="/api/music", tags=["music"])
MIME = {".mp3": "audio/mpeg", ".wav": "audio/wav"}


@router.get("")
def list_music(db: Session = Depends(get_db)) -> list[dict]:
    return [ser.music(m) for m in db.scalars(select(MusicTrack).order_by(MusicTrack.id.desc()))]


@router.post("")
async def upload_music(
    file: UploadFile = File(...),
    name: str = Form(""),
    rights_confirmed: bool = Form(False),
    license_note: str = Form(""),
    db: Session = Depends(get_db),
) -> dict:
    if not rights_confirmed:
        raise HTTPException(400, "Confirm that you own this music or have permission to use it")
    data, ext = await read_upload(file, set(MIME))
    rel, digest = storage.save_bytes(data, "music", ext)
    if (existing := db.scalar(select(MusicTrack).where(MusicTrack.sha256 == digest))) is not None:
        storage.delete(rel)
        raise HTTPException(409, f"This file is already in the library as '{existing.name}'")
    try:
        duration = video.audio_duration(storage.resolve(rel))
    except video.VideoError as exc:
        storage.delete(rel)
        raise HTTPException(400, f"Could not read audio: {exc}") from exc
    if duration < 1:
        storage.delete(rel)
        raise HTTPException(400, "Audio is shorter than one second")
    base = (file.filename or "track").rsplit(".", 1)[0]
    m = MusicTrack(name=(name.strip() or base)[:200], file_path=rel, original_filename=file.filename or base,
                   mime_type=MIME[ext], sha256=digest, duration_seconds=duration,
                   license_note=license_note.strip() or None, rights_confirmed=True)
    db.add(m)
    db.commit()
    return ser.music(m)


class MusicUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    license_note: str | None = None
    volume: float | None = Field(default=None, ge=0, le=2)
    fade_in_seconds: float | None = Field(default=None, ge=0, le=30)
    fade_out_seconds: float | None = Field(default=None, ge=0, le=30)
    start_offset_seconds: float | None = Field(default=None, ge=0)


@router.put("/{mid}")
def update_music(mid: int, body: MusicUpdate, db: Session = Depends(get_db)) -> dict:
    m = get_or_404(db, MusicTrack, mid)
    data = body.model_dump(exclude_unset=True)
    if data.get("start_offset_seconds", 0) >= m.duration_seconds:
        raise HTTPException(400, "Start offset must be shorter than the track")
    for k, v in data.items():
        setattr(m, k, v)
    db.commit()
    return ser.music(m)


@router.delete("/{mid}")
def delete_music(mid: int, db: Session = Depends(get_db)) -> dict:
    m = get_or_404(db, MusicTrack, mid)
    path = m.file_path
    db.delete(m)
    db.commit()
    storage.delete(path)
    return {"deleted": mid}
