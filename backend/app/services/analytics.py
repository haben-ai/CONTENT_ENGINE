"""Collect real metrics from the Graph API. Nothing is estimated or simulated:
a metric the API does not return is stored as NULL and listed in `unavailable`."""

from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core import security
from app.db import utcnow
from app.models import JobType, PostAnalytics, PublishedPost, PublishStatus
from app.services import jobs
from app.services.facebook import GraphClient, GraphError

log = logging.getLogger(__name__)

METRICS = ("views", "reach", "reactions", "comments", "shares",
           "avg_watch_time_ms", "total_watch_time_ms", "retention")

# Graph API insight names -> our field. The first name the API returns wins.
INSIGHT_MAP: dict[str, tuple[str, ...]] = {
    "views": ("fb_reels_total_plays", "blue_reels_play_count", "total_video_views"),
    "reach": ("post_impressions_unique", "total_video_impressions_unique"),
    "avg_watch_time_ms": ("post_video_avg_time_watched", "total_video_avg_time_watched"),
    "total_watch_time_ms": ("post_video_view_time", "total_video_view_total_time"),
    "retention": ("post_video_retention_graph", "total_video_retention_graph"),
    "reactions": ("post_video_likes_by_reaction_type", "total_video_reactions_by_type_total"),
}


def _value(entry: dict[str, Any]) -> Any:
    values = entry.get("values") or []
    return values[-1].get("value") if values else None


def parse_metrics(insights: list[dict[str, Any]], engagement: dict[str, Any] | None) -> dict[str, Any]:
    by_name = {e.get("name"): _value(e) for e in insights if e.get("name")}
    out: dict[str, Any] = {m: None for m in METRICS}
    for field, names in INSIGHT_MAP.items():
        for n in names:
            if by_name.get(n) is not None:
                v = by_name[n]
                if field == "reactions" and isinstance(v, dict):
                    v = sum(int(x) for x in v.values() if isinstance(x, (int, float)))
                if field == "retention":
                    out[field] = v if isinstance(v, dict) else None
                else:
                    try:
                        out[field] = float(v) if "time" in field else int(v)
                    except (TypeError, ValueError):
                        continue
                break
    if engagement:
        r = (engagement.get("reactions") or {}).get("summary", {}).get("total_count")
        c = (engagement.get("comments") or {}).get("summary", {}).get("total_count")
        s = (engagement.get("shares") or {}).get("count")
        if r is not None:
            out["reactions"] = int(r)
        if c is not None:
            out["comments"] = int(c)
        if s is not None:
            out["shares"] = int(s)
        elif "shares" not in engagement and out["shares"] is None and engagement.get("id"):
            out["shares"] = 0  # Graph omits `shares` when the post has never been shared
    return out


def collect(db: Session, pub: PublishedPost, client: GraphClient | None = None) -> PostAnalytics:
    client = client or GraphClient()
    if not pub.platform_video_id:
        raise ValueError("Post has no platform video id yet")
    token = security.decrypt(pub.account.access_token_encrypted)
    raw: dict[str, Any] = {}
    errors: dict[str, str] = {}
    insights: list[dict] = []
    try:
        insights = client.video_insights(pub.platform_video_id, token)
        raw["video_insights"] = insights
    except GraphError as exc:
        errors["video_insights"] = str(exc)
    engagement = None
    if pub.platform_post_id:
        try:
            engagement = client.post_engagement(pub.platform_post_id, token)
            raw["engagement"] = engagement
        except GraphError as exc:
            errors["engagement"] = str(exc)
    if errors and not insights and engagement is None:
        raise GraphError("; ".join(f"{k}: {v}" for k, v in errors.items()))
    if errors:
        raw["errors"] = errors
    m = parse_metrics(insights, engagement)
    snap = PostAnalytics(published_post_id=pub.id, collected_at=utcnow(),
                         unavailable=[k for k, v in m.items() if v is None], raw=raw,
                         **m)
    db.add(snap)
    db.flush()
    return snap


def schedule_due_refreshes(db: Session, every_hours: float) -> int:
    cutoff = utcnow() - timedelta(hours=every_hours)
    last = (select(PostAnalytics.published_post_id, func.max(PostAnalytics.collected_at).label("last"))
            .group_by(PostAnalytics.published_post_id).subquery())
    rows = db.execute(
        select(PublishedPost.id, last.c.last)
        .outerjoin(last, last.c.published_post_id == PublishedPost.id)
        .where(PublishedPost.status == PublishStatus.published.value)
    ).all()
    n = 0
    for pub_id, last_at in rows:
        if last_at is not None and last_at.replace(tzinfo=last_at.tzinfo or cutoff.tzinfo) > cutoff:
            continue
        exists = db.scalar(select(func.count()).select_from(jobs.WorkflowJob).where(
            jobs.WorkflowJob.type == JobType.collect_analytics.value,
            jobs.WorkflowJob.status.in_(["queued", "running"]),
            jobs.WorkflowJob.payload["published_post_id"].as_integer() == pub_id))
        if not exists:
            jobs.enqueue(db, JobType.collect_analytics, {"published_post_id": pub_id})
            n += 1
    return n
