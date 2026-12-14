from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api import serializers as ser
from app.api.deps import get_or_404
from app.db import get_db
from app.models import JobType, PublishedPost, PublishStatus
from app.services import jobs
from app.services.analytics import METRICS

router = APIRouter(prefix="/api/analytics", tags=["analytics"])


@router.get("")
def overview(db: Session = Depends(get_db)) -> dict:
    pubs = list(db.scalars(select(PublishedPost).where(
        PublishedPost.status.in_([PublishStatus.published.value, PublishStatus.scheduled.value,
                                  PublishStatus.processing.value])).order_by(PublishedPost.id.desc())))
    totals: dict[str, int | float | None] = {}
    reporting: dict[str, int] = {}
    for m in METRICS:
        if m == "retention":
            continue
        vals = [getattr(p.analytics[-1], m) for p in pubs if p.analytics and getattr(p.analytics[-1], m) is not None]
        totals[m] = sum(vals) if vals and not m.startswith("avg") else (sum(vals) / len(vals) if vals else None)
        reporting[m] = len(vals)
    return {"posts": [ser.publication(p, history=True) for p in pubs], "totals": totals,
            "posts_reporting": reporting, "tracked_posts": len(pubs),
            "posts_with_data": sum(1 for p in pubs if p.analytics)}


@router.post("/refresh")
def refresh(published_post_id: int | None = None, db: Session = Depends(get_db)) -> dict:
    if published_post_id:
        ids = [get_or_404(db, PublishedPost, published_post_id).id]
    else:
        ids = list(db.scalars(select(PublishedPost.id).where(PublishedPost.platform_video_id.is_not(None),
                                                             PublishedPost.status != PublishStatus.failed.value)))
    created = [jobs.enqueue(db, JobType.collect_analytics, {"published_post_id": i}) for i in ids]
    db.commit()
    return {"jobs": [ser.job(j) for j in created]}
