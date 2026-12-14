"""Job handlers: the persistent steps of the end-to-end workflow."""

from __future__ import annotations

import logging

from sqlalchemy.orm import Session

from app.models import JobType, PageProfile, PublishedPost, PublishStatus, RenderedVideo, WorkflowJob
from app.services import analytics, content, jobs, production, publishing, style
from app.services.claude import ClaudeError, ClaudeNotConfigured, get_claude

log = logging.getLogger(__name__)


@jobs.handler(JobType.analyze_style)
def analyze_style(db: Session, job: WorkflowJob, progress) -> dict:
    progress(10, "Sending screenshots to Claude")
    try:
        profile = style.analyze(db, get_claude(), job.payload["screenshot_ids"], job.payload.get("name"),
                                force=job.payload.get("force", False))
    except ClaudeNotConfigured as exc:
        raise jobs.PermanentJobError(str(exc)) from exc
    db.commit()
    return {"style_profile_id": profile.id}


@jobs.handler(JobType.generate_posts)
def generate_posts(db: Session, job: WorkflowJob, progress) -> dict:
    params = content.GenerationParams(**job.payload["params"])
    try:
        posts = content.generate_posts(db, get_claude(), params, batch_id=job.payload.get("batch_id"),
                                       on_progress=progress)
    except ClaudeNotConfigured as exc:
        raise jobs.PermanentJobError(str(exc)) from exc
    except ClaudeError:
        db.commit()  # keep posts written by earlier chunks
        raise
    db.commit()
    return {"post_ids": [p.id for p in posts], "batch_id": job.payload.get("batch_id"),
            "requested": params.count, "created": len(posts)}


@jobs.handler(JobType.render_video)
def render_video(db: Session, job: WorkflowJob, progress) -> dict:
    v = production.run_render(db, job.payload["video_id"], on_progress=progress)
    result = {"video_id": v.id, "qc_passed": bool(v.qc_report and v.qc_report.get("passed"))}
    # Automatic publishing only when the user explicitly enabled it on the page profile.
    profile = db.get(PageProfile, v.post.page_profile_id) if v.post.page_profile_id else production.default_profile(db)
    if profile and profile.auto_publish and result["qc_passed"]:
        acct = publishing.active_account(db)
        if acct:
            v.approval_status = "approved"
            pub = publishing.create_publication(db, v, acct, "reel", None)
            jobs.enqueue(db, JobType.publish_video, {"published_post_id": pub.id}, video_id=v.id)
            db.commit()
            result["auto_published"] = pub.id
    return result


@jobs.handler(JobType.publish_video)
def publish_video(db: Session, job: WorkflowJob, progress) -> dict:
    pub = db.get(PublishedPost, job.payload["published_post_id"])
    if pub is None:
        raise jobs.PermanentJobError("Publication record not found")
    progress(10, "Uploading video to Facebook")
    try:
        publishing.run_publish(db, pub)
    except Exception as exc:
        # The rendered video is untouched; the user can retry publishing later.
        raise jobs.PermanentJobError(str(exc)) from exc
    return {"published_post_id": pub.id, "status": pub.status, "platform_video_id": pub.platform_video_id}


@jobs.handler(JobType.collect_analytics)
def collect_analytics(db: Session, job: WorkflowJob, progress) -> dict:
    pub = db.get(PublishedPost, job.payload["published_post_id"])
    if pub is None:
        raise jobs.PermanentJobError("Publication record not found")
    if pub.status in (PublishStatus.processing.value, PublishStatus.scheduled.value):
        publishing.refresh_status(db, pub)
    snap = analytics.collect(db, pub)
    db.commit()
    return {"snapshot_id": snap.id, "unavailable": snap.unavailable}


def enqueue_render(db: Session, video: RenderedVideo) -> WorkflowJob:
    return jobs.enqueue(db, JobType.render_video, {"video_id": video.id},
                        post_id=video.post_id, video_id=video.id)
