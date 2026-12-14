"""Video production pipeline: approved post -> HTML -> PNG -> MP4 -> quality checks."""

from __future__ import annotations

import logging
from collections.abc import Callable

from PIL import Image
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import utcnow
from app.models import (
    ApprovalStatus, GeneratedPost, MusicTrack, PageProfile, PostStatus, RenderedVideo,
    RenderStatus, VideoTemplate,
)
from app.services import renderer, storage, templates, video

log = logging.getLogger(__name__)
DEFAULT_FPS = 30


class ProductionError(ValueError):
    pass


def default_profile(db: Session) -> PageProfile | None:
    return db.scalar(select(PageProfile).order_by(PageProfile.id))


def default_template(db: Session) -> VideoTemplate | None:
    return db.scalar(select(VideoTemplate).order_by(VideoTemplate.is_default.desc(), VideoTemplate.id))


def resolve_template(db: Session, post: GeneratedPost, profile: PageProfile | None,
                     template_id: int | None = None) -> VideoTemplate | None:
    for tid in (template_id, post.template_id, profile.default_template_id if profile else None):
        if tid and (t := db.get(VideoTemplate, tid)):
            return t
    return default_template(db)


def resolve_music(db: Session, post: GeneratedPost, profile: PageProfile | None,
                  music_track_id: int | None = None) -> MusicTrack | None:
    for mid in (music_track_id, post.music_track_id, profile.default_music_id if profile else None):
        if mid and (m := db.get(MusicTrack, mid)):
            return m
    return None


def create_render(db: Session, post: GeneratedPost, *, music_track_id: int | None = None,
                  template_id: int | None = None, duration: float | None = None,
                  volume: float | None = None, fade_in: float | None = None,
                  fade_out: float | None = None, no_music: bool = False) -> RenderedVideo:
    """Create a pending RenderedVideo row. Only approved content can be rendered."""
    if post.status != PostStatus.approved.value:
        raise ProductionError("Only approved posts can be rendered. Approve the post first.")
    profile = db.get(PageProfile, post.page_profile_id) if post.page_profile_id else default_profile(db)
    tmpl = resolve_template(db, post, profile, template_id)
    music = None if no_music else resolve_music(db, post, profile, music_track_id)
    dur = duration or post.duration_seconds or (profile.default_duration_seconds if profile else 15.0)
    if not 1 <= dur <= 600:
        raise ProductionError("Duration must be between 1 and 600 seconds")
    v = RenderedVideo(
        post_id=post.id, template_id=tmpl.id if tmpl else None,
        music_track_id=music.id if music else None, status=RenderStatus.pending.value,
        duration_seconds=float(dur),
        width=profile.video_width if profile else 1080, height=profile.video_height if profile else 1920,
        fps=DEFAULT_FPS, audio_volume=volume, fade_in_seconds=fade_in, fade_out_seconds=fade_out,
    )
    db.add(v)
    db.flush()
    return v


def run_render(db: Session, video_id: int, on_progress: Callable[[int, str], None] | None = None) -> RenderedVideo:
    v = db.get(RenderedVideo, video_id)
    if v is None:
        raise ProductionError(f"Video {video_id} not found")
    post = v.post
    profile = db.get(PageProfile, post.page_profile_id) if post.page_profile_id else default_profile(db)
    tmpl = db.get(VideoTemplate, v.template_id) if v.template_id else default_template(db)
    music = db.get(MusicTrack, v.music_track_id) if v.music_track_id else None

    def progress(pct: int, msg: str) -> None:
        v.progress = pct
        db.commit()
        if on_progress:
            on_progress(pct, msg)

    # Remove output of any earlier attempt so retries never leave orphaned files.
    if v.video_path:
        storage.delete(storage.relative(storage.resolve(v.video_path).parent))
    v.status, v.error, v.qc_report = RenderStatus.rendering.value, None, None
    v.image_path = v.video_path = v.thumbnail_path = None
    progress(2, "Building visual")

    out_dir = storage.new_render_dir(v.id)
    png = out_dir / "frame.png"
    mp4 = out_dir / "video.mp4"
    thumb = out_dir / "thumb.jpg"
    try:
        html = templates.render_post_html(post, profile, tmpl)
        still = renderer.render_png(html, png, v.width, v.height)
        progress(20, "Visual rendered")

        audio = None
        if music:
            audio = video.AudioSpec(
                path=storage.resolve(music.file_path),
                volume=v.audio_volume if v.audio_volume is not None else music.volume,
                fade_in=v.fade_in_seconds if v.fade_in_seconds is not None else music.fade_in_seconds,
                fade_out=v.fade_out_seconds if v.fade_out_seconds is not None else music.fade_out_seconds,
                start_offset=music.start_offset_seconds, source_duration=music.duration_seconds,
            )
        cmd = video.build_ffmpeg_command(png, mp4, v.duration_seconds, audio, v.fps, v.width, v.height)
        video.encode(cmd, v.duration_seconds,
                     on_progress=lambda p: progress(20 + int(p * 0.7), "Encoding video"))
        progress(92, "Running quality checks")

        with Image.open(png) as im:
            im.convert("RGB").resize((360, round(360 * v.height / v.width))).save(thumb, "JPEG", quality=85)

        qc = video.quality_check(mp4, v.duration_seconds, v.width, v.height, v.fps, still.overflow)
        qc["font_size_px"] = still.font_size_px
        v.qc_report = qc
        v.image_path, v.video_path, v.thumbnail_path = (storage.relative(p) for p in (png, mp4, thumb))
        v.file_size_bytes = mp4.stat().st_size
        v.render_settings = {
            "template": templates.resolve_settings(tmpl, profile),
            "music": music.name if music else None,
            "volume": audio.volume if audio else None,
            "fade_in": audio.fade_in if audio else None, "fade_out": audio.fade_out if audio else None,
        }
        if not qc["passed"]:
            failed = ", ".join(c["name"] for c in qc["checks"] if not c["passed"])
            raise video.VideoError(f"Quality checks failed: {failed}")
        v.status = RenderStatus.rendered.value
        v.approval_status = ApprovalStatus.pending.value
        v.rendered_at = utcnow()
        v.progress = 100
        db.commit()
        return v
    except Exception as exc:
        v.status = RenderStatus.failed.value
        v.error = str(exc)[:2000]
        if not v.video_path:  # nothing worth keeping for inspection
            storage.delete(storage.relative(out_dir))
        db.commit()
        raise
