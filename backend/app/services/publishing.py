"""Publishing workflow on top of the Graph API client."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import security
from app.db import utcnow
from app.models import (
    ApprovalStatus, PublishedPost, PublishingAccount, PublishStatus, RenderedVideo, RenderStatus,
    ScheduledPost, ScheduleStatus,
)
from app.services import storage
from app.services.content import caption_with_hashtags
from app.services.facebook import GraphClient, GraphError, PageInfo

log = logging.getLogger(__name__)
MIN_SCHEDULE_AHEAD = timedelta(minutes=10)   # Meta requires >= 10 minutes
MAX_SCHEDULE_AHEAD = timedelta(days=29)      # and <= ~30 days


class PublishError(ValueError):
    pass


def upsert_pages(db: Session, pages: list[PageInfo]) -> list[PublishingAccount]:
    out = []
    for p in pages:
        acct = db.scalar(select(PublishingAccount).where(
            PublishingAccount.provider == "facebook", PublishingAccount.external_id == p.id))
        if acct is None:
            acct = PublishingAccount(provider="facebook", external_id=p.id, name=p.name,
                                     access_token_encrypted="")
            db.add(acct)
        acct.name, acct.tasks = p.name, p.tasks
        acct.access_token_encrypted = security.encrypt(p.access_token)
        acct.last_error = None
        out.append(acct)
    db.flush()
    if out and not db.scalar(select(PublishingAccount).where(PublishingAccount.is_active.is_(True))):
        out[0].is_active = True
    return out


def active_account(db: Session) -> PublishingAccount | None:
    return db.scalar(select(PublishingAccount).where(PublishingAccount.is_active.is_(True)))


def validate_publishable(video: RenderedVideo) -> None:
    if video.status != RenderStatus.rendered.value or not video.video_path:
        raise PublishError("Video has not been rendered successfully")
    if video.approval_status != ApprovalStatus.approved.value:
        raise PublishError("Video must be approved before publishing")
    if not storage.resolve(video.video_path).exists():
        raise PublishError("Rendered file is missing; re-render the video")


def validate_schedule(when: datetime | None) -> datetime | None:
    if when is None:
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    now = utcnow()
    if when < now + MIN_SCHEDULE_AHEAD:
        raise PublishError("Scheduled time must be at least 10 minutes in the future")
    if when > now + MAX_SCHEDULE_AHEAD:
        raise PublishError("Scheduled time must be within 29 days")
    return when


def create_publication(db: Session, video: RenderedVideo, account: PublishingAccount,
                       publish_type: str, scheduled_for: datetime | None) -> PublishedPost:
    validate_publishable(video)
    if publish_type not in ("reel", "video"):
        raise PublishError("publish_type must be 'reel' or 'video'")
    live = db.scalar(select(PublishedPost).where(
        PublishedPost.video_id == video.id, PublishedPost.account_id == account.id,
        PublishedPost.status.in_([PublishStatus.uploading.value, PublishStatus.processing.value,
                                  PublishStatus.scheduled.value, PublishStatus.published.value])))
    if live:
        raise PublishError(f"This video is already {live.status} on {account.name}")
    pub = PublishedPost(video_id=video.id, account_id=account.id, publish_type=publish_type,
                        status=PublishStatus.uploading.value, caption=caption_with_hashtags(video.post),
                        scheduled_for=scheduled_for)
    db.add(pub)
    db.flush()
    if scheduled_for:
        db.add(ScheduledPost(video_id=video.id, account_id=account.id, scheduled_for=scheduled_for,
                             publish_type=publish_type, status=ScheduleStatus.pending.value,
                             published_post_id=pub.id))
    return pub


def run_publish(db: Session, pub: PublishedPost, client: GraphClient | None = None) -> PublishedPost:
    client = client or GraphClient()
    acct = pub.account
    token = security.decrypt(acct.access_token_encrypted)
    path = storage.resolve(pub.video.video_path)
    sched = db.scalar(select(ScheduledPost).where(ScheduledPost.published_post_id == pub.id))
    try:
        fn = client.publish_reel if pub.publish_type == "reel" else client.publish_video
        res = fn(acct.external_id, token, path, pub.caption, pub.scheduled_for)
    except GraphError as exc:
        pub.status, pub.error = PublishStatus.failed.value, str(exc)
        if sched:
            sched.status, sched.error = ScheduleStatus.failed.value, str(exc)
        db.commit()
        raise
    pub.platform_video_id = str(res["video_id"])
    pub.raw_status = res
    pub.status = PublishStatus.scheduled.value if pub.scheduled_for else PublishStatus.processing.value
    if sched:
        sched.status = ScheduleStatus.submitted.value
    db.commit()
    refresh_status(db, pub, client)
    return pub


def refresh_status(db: Session, pub: PublishedPost, client: GraphClient | None = None) -> PublishedPost:
    """Ask Meta for the processing/publishing state of an uploaded video."""
    if not pub.platform_video_id:
        return pub
    client = client or GraphClient()
    token = security.decrypt(pub.account.access_token_encrypted)
    try:
        st = client.video_status(pub.platform_video_id, token)
    except GraphError as exc:
        log.warning("Status check failed for %s: %s", pub.platform_video_id, exc)
        return pub
    pub.raw_status = st
    status = st.get("status", {}) or {}
    video_status = status.get("video_status")
    if st.get("permalink_url"):
        url = st["permalink_url"]
        pub.permalink = url if url.startswith("http") else f"https://www.facebook.com{url}"
    if st.get("post_id"):
        pub.platform_post_id = str(st["post_id"])
    if video_status == "error":
        pub.status = PublishStatus.failed.value
        pub.error = str(status.get("processing_phase", {}).get("error") or status)[:2000]
    elif video_status in ("ready", "published") or (status.get("publishing_phase", {}) or {}).get("status") == "complete":
        if pub.scheduled_for and pub.scheduled_for > utcnow():
            pub.status = PublishStatus.scheduled.value
        else:
            pub.status = PublishStatus.published.value
            pub.published_at = pub.published_at or utcnow()
    db.commit()
    return pub
