from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api import serializers as ser
from app.api.deps import get_or_404
from app.db import get_db
from app.models import RenderedVideo, RenderStatus, WorkflowJob
from app.services import jobs

router = APIRouter(prefix="/api/jobs", tags=["jobs"])


@router.get("")
def list_jobs(status: str | None = None, type: str | None = None, ids: str | None = None,
              limit: int = 50, db: Session = Depends(get_db)) -> list[dict]:
    q = select(WorkflowJob)
    if ids:
        q = q.where(WorkflowJob.id.in_([int(i) for i in ids.split(",") if i.strip().isdigit()]))
    if status:
        q = q.where(WorkflowJob.status.in_(status.split(",")))
    if type:
        q = q.where(WorkflowJob.type == type)
    return [ser.job(j) for j in db.scalars(q.order_by(WorkflowJob.id.desc()).limit(min(limit, 500)))]


@router.get("/{jid}")
def get_job(jid: int, db: Session = Depends(get_db)) -> dict:
    return ser.job(get_or_404(db, WorkflowJob, jid))


@router.post("/{jid}/retry")
def retry_job(jid: int, db: Session = Depends(get_db)) -> dict:
    j = get_or_404(db, WorkflowJob, jid)
    try:
        jobs.retry(db, j)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    if j.video_id and (v := db.get(RenderedVideo, j.video_id)) and v.status == RenderStatus.failed.value:
        v.status, v.error, v.progress = RenderStatus.pending.value, None, 0
    db.commit()
    return ser.job(j)


@router.post("/{jid}/cancel")
def cancel_job(jid: int, db: Session = Depends(get_db)) -> dict:
    j = get_or_404(db, WorkflowJob, jid)
    try:
        jobs.cancel(j)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    if j.video_id and (v := db.get(RenderedVideo, j.video_id)) and v.status == RenderStatus.pending.value:
        v.status, v.error = RenderStatus.failed.value, "Cancelled"
    db.commit()
    return ser.job(j)
