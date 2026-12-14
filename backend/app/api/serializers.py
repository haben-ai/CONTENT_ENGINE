"""Model -> JSON conversion. Secrets (access tokens) are never serialized."""

from __future__ import annotations

from typing import Any

from app.models import (
    GeneratedPost, MusicTrack, PageProfile, PostAnalytics, PublishedPost, PublishingAccount,
    ReferenceScreenshot, RenderedVideo, StyleProfile, VideoTemplate, WorkflowJob,
)
from app.services import templates


def media_url(rel: str | None) -> str | None:
    return f"/media/{rel}" if rel else None


def iso(dt) -> str | None:
    return dt.isoformat() if dt else None


def profile(p: PageProfile) -> dict[str, Any]:
    return {
        "id": p.id, "page_name": p.page_name, "username": p.username,
        "profile_image_url": media_url(p.profile_image_path),
        "background_color": p.background_color, "text_color": p.text_color,
        "username_color": p.username_color, "font_family": p.font_family, "font_size": p.font_size,
        "text_alignment": p.text_alignment, "show_verified_badge": p.show_verified_badge,
        "verified_attested_at": iso(p.verified_attested_at),
        "badge_will_render": templates.badge_allowed(p),
        "default_duration_seconds": p.default_duration_seconds, "video_width": p.video_width,
        "video_height": p.video_height, "default_music_id": p.default_music_id,
        "default_template_id": p.default_template_id, "style_profile_id": p.style_profile_id,
        "auto_render_on_approval": p.auto_render_on_approval, "auto_publish": p.auto_publish,
        "last_generation_params": p.last_generation_params,
    }


def screenshot(s: ReferenceScreenshot) -> dict[str, Any]:
    return {"id": s.id, "url": media_url(s.file_path), "original_filename": s.original_filename,
            "width": s.width, "height": s.height, "style_profile_id": s.style_profile_id,
            "notes": s.notes, "created_at": iso(s.created_at)}


def style_profile(s: StyleProfile) -> dict[str, Any]:
    return {"id": s.id, "name": s.name, "properties": s.properties, "analysis": s.analysis,
            "model": s.model, "manually_edited": s.manually_edited,
            "screenshot_ids": [x.id for x in s.screenshots], "created_at": iso(s.created_at),
            "updated_at": iso(s.updated_at)}


def template(t: VideoTemplate) -> dict[str, Any]:
    kind = templates.get_kind(t.kind)
    return {"id": t.id, "name": t.name, "kind": t.kind, "is_default": t.is_default,
            "settings": t.settings, "effective_settings": {**kind.defaults, **templates.clean_settings(kind, t.settings)},
            "updated_at": iso(t.updated_at)}


def music(m: MusicTrack) -> dict[str, Any]:
    return {"id": m.id, "name": m.name, "url": media_url(m.file_path), "original_filename": m.original_filename,
            "duration_seconds": m.duration_seconds, "license_note": m.license_note,
            "rights_confirmed": m.rights_confirmed, "volume": m.volume,
            "fade_in_seconds": m.fade_in_seconds, "fade_out_seconds": m.fade_out_seconds,
            "start_offset_seconds": m.start_offset_seconds, "created_at": iso(m.created_at)}


def video_summary(v: RenderedVideo) -> dict[str, Any]:
    return {
        "id": v.id, "post_id": v.post_id, "status": v.status, "approval_status": v.approval_status,
        "progress": v.progress, "video_url": media_url(v.video_path),
        "thumbnail_url": media_url(v.thumbnail_path), "image_url": media_url(v.image_path),
        "duration_seconds": v.duration_seconds, "width": v.width, "height": v.height, "fps": v.fps,
        "music_track_id": v.music_track_id, "music_name": v.music_track.name if v.music_track else None,
        "template_id": v.template_id, "audio_volume": v.audio_volume,
        "fade_in_seconds": v.fade_in_seconds, "fade_out_seconds": v.fade_out_seconds,
        "file_size_bytes": v.file_size_bytes, "qc_report": v.qc_report, "error": v.error,
        "rendered_at": iso(v.rendered_at), "created_at": iso(v.created_at),
        "publications": [{"id": p.id, "status": p.status, "permalink": p.permalink} for p in v.publications],
    }


def workflow_stage(p: GeneratedPost) -> str:
    """One human-readable stage for the post's position in the pipeline."""
    if p.status == "rejected":
        return "content_rejected"
    if p.status == "draft":
        return "content_review"
    v = p.videos[0] if p.videos else None
    if v is None:
        return "ready_to_render"
    if v.status in ("pending", "rendering"):
        return "rendering"
    if v.status == "failed":
        return "render_failed"
    if v.approval_status == "rejected":
        return "video_rejected"
    if v.approval_status == "pending":
        return "video_review"
    pubs = sorted(v.publications, key=lambda x: x.id)
    if not pubs:
        return "ready_to_publish"
    last = pubs[-1].status
    return {"published": "published", "scheduled": "scheduled", "failed": "publish_failed"}.get(last, "publishing")


def post(p: GeneratedPost, with_video: bool = True) -> dict[str, Any]:
    d = {
        "id": p.id, "title": p.title, "category": p.category.name if p.category else None,
        "category_id": p.category_id, "batch_id": p.batch_id, "paragraphs": p.paragraphs,
        "full_text": p.full_text, "facebook_caption": p.facebook_caption, "hashtags": p.hashtags,
        "estimated_reading_time": p.estimated_reading_time, "status": p.status,
        "quality_review": p.quality_review if p.quality_review and p.quality_review.get("content_hash") == p.content_hash else None,
        "music_track_id": p.music_track_id, "template_id": p.template_id,
        "duration_seconds": p.duration_seconds, "generation_params": p.generation_params,
        "workflow_stage": workflow_stage(p), "created_at": iso(p.created_at), "updated_at": iso(p.updated_at),
    }
    if with_video:
        d["latest_video"] = video_summary(p.videos[0]) if p.videos else None
    return d


def video(v: RenderedVideo) -> dict[str, Any]:
    d = video_summary(v)
    d["post"] = post(v.post, with_video=False)
    return d


def job(j: WorkflowJob) -> dict[str, Any]:
    return {"id": j.id, "type": j.type, "status": j.status, "progress": j.progress,
            "progress_message": j.progress_message, "error": j.error, "attempts": j.attempts,
            "max_attempts": j.max_attempts, "result": j.result, "payload": j.payload,
            "post_id": j.post_id, "video_id": j.video_id, "created_at": iso(j.created_at),
            "started_at": iso(j.started_at), "finished_at": iso(j.finished_at)}


def account(a: PublishingAccount) -> dict[str, Any]:
    return {"id": a.id, "provider": a.provider, "page_id": a.external_id, "name": a.name,
            "tasks": a.tasks, "is_active": a.is_active, "last_error": a.last_error,
            "connected_at": iso(a.created_at)}


def snapshot(s: PostAnalytics) -> dict[str, Any]:
    return {"id": s.id, "collected_at": iso(s.collected_at), "views": s.views, "reach": s.reach,
            "reactions": s.reactions, "comments": s.comments, "shares": s.shares,
            "avg_watch_time_ms": s.avg_watch_time_ms, "total_watch_time_ms": s.total_watch_time_ms,
            "retention": s.retention, "unavailable": s.unavailable,
            "errors": (s.raw or {}).get("errors")}


def publication(p: PublishedPost, history: bool = False) -> dict[str, Any]:
    d = {"id": p.id, "video_id": p.video_id, "account_id": p.account_id,
         "account_name": p.account.name if p.account else None, "publish_type": p.publish_type,
         "status": p.status, "caption": p.caption, "platform_video_id": p.platform_video_id,
         "platform_post_id": p.platform_post_id, "permalink": p.permalink,
         "scheduled_for": iso(p.scheduled_for), "published_at": iso(p.published_at), "error": p.error,
         "created_at": iso(p.created_at), "post_title": p.video.post.title if p.video else None,
         "thumbnail_url": media_url(p.video.thumbnail_path) if p.video else None,
         "latest_metrics": snapshot(p.analytics[-1]) if p.analytics else None}
    if history:
        d["history"] = [snapshot(s) for s in p.analytics]
    return d
