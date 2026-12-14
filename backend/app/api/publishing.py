from __future__ import annotations

from datetime import datetime, timedelta
from typing import Literal
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.api import serializers as ser
from app.api.deps import get_or_404
from app.core import security
from app.core.config import get_settings
from app.db import get_db
from app.models import JobType, PublishedPost, PublishingAccount, PublishStatus, RenderedVideo
from app.services import jobs, publishing
from app.services.facebook import GraphClient, GraphError

router = APIRouter(prefix="/api/publishing", tags=["publishing"])


@router.get("/status")
def status(db: Session = Depends(get_db)) -> dict:
    s = get_settings()
    accts = db.scalars(select(PublishingAccount).order_by(PublishingAccount.id))
    return {"oauth_configured": s.meta_oauth_configured, "graph_version": s.meta_graph_version,
            "scopes": s.meta_oauth_scopes.split(","), "accounts": [ser.account(a) for a in accts]}


@router.get("/facebook/oauth/start")
def oauth_start() -> dict:
    if not get_settings().meta_oauth_configured:
        raise HTTPException(400, "META_APP_ID and META_APP_SECRET are not configured")
    return {"url": GraphClient().oauth_url(security.sign_state())}


@router.get("/facebook/oauth/callback")
def oauth_callback(code: str | None = None, state: str | None = None, error_description: str | None = None,
                   db: Session = Depends(get_db)):
    front = get_settings().frontend_url.rstrip("/")
    if error_description or not code:
        return RedirectResponse(f"{front}/publishing?error={quote(error_description or 'Authorization cancelled')}")
    if not state or not security.verify_state(state):
        return RedirectResponse(f"{front}/publishing?error={quote('Invalid or expired OAuth state')}")
    try:
        client = GraphClient()
        pages = client.list_pages(client.exchange_code(code))
    except GraphError as exc:
        return RedirectResponse(f"{front}/publishing?error={quote(str(exc))}")
    if not pages:
        return RedirectResponse(f"{front}/publishing?error={quote('No Facebook Pages were granted')}")
    publishing.upsert_pages(db, pages)
    db.commit()
    return RedirectResponse(f"{front}/publishing?connected={len(pages)}")


class ManualAccount(BaseModel):
    page_id: str = Field(min_length=3, max_length=64, pattern=r"^\d+$")
    access_token: str = Field(min_length=20, max_length=1000)


@router.post("/accounts/manual")
def connect_manual(body: ManualAccount, db: Session = Depends(get_db)) -> dict:
    """Connect with an existing Page access token (e.g. from a Business system user)."""
    try:
        page = GraphClient().verify_page_token(body.page_id, body.access_token)
    except GraphError as exc:
        raise HTTPException(400, str(exc)) from exc
    accts = publishing.upsert_pages(db, [page])
    db.commit()
    return ser.account(accts[0])


@router.post("/accounts/{aid}/activate")
def activate(aid: int, db: Session = Depends(get_db)) -> dict:
    a = get_or_404(db, PublishingAccount, aid)
    db.execute(update(PublishingAccount).values(is_active=False))
    a.is_active = True
    db.commit()
    return ser.account(a)


@router.delete("/accounts/{aid}")
def disconnect(aid: int, db: Session = Depends(get_db)) -> dict:
    a = get_or_404(db, PublishingAccount, aid)
    if db.scalar(select(PublishedPost.id).where(PublishedPost.account_id == aid).limit(1)):
        # Keep history: wipe the token and deactivate instead of deleting.
        a.access_token_encrypted, a.is_active, a.last_error = "", False, "Disconnected"
    else:
        db.delete(a)
    db.commit()
    return {"disconnected": aid}


class PublishRequest(BaseModel):
    video_ids: list[int] = Field(min_length=1, max_length=100)
    publish_type: Literal["reel", "video"] = "reel"
    account_id: int | None = None
    scheduled_for: datetime | None = None    # first video; others follow at `interval_hours`
    interval_hours: float = Field(default=24, ge=0.25, le=168)


@router.post("/publish")
def publish(body: PublishRequest, db: Session = Depends(get_db)) -> dict:
    acct = get_or_404(db, PublishingAccount, body.account_id) if body.account_id else publishing.active_account(db)
    if acct is None or not acct.access_token_encrypted:
        raise HTTPException(400, "Connect a Facebook Page first (or download the MP4 for manual upload)")
    videos = [get_or_404(db, RenderedVideo, vid) for vid in body.video_ids]
    created = []
    try:
        for i, v in enumerate(videos):
            when = None
            if body.scheduled_for:
                when = publishing.validate_schedule(body.scheduled_for + timedelta(hours=body.interval_hours * i))
            pub = publishing.create_publication(db, v, acct, body.publish_type, when)
            jobs.enqueue(db, JobType.publish_video, {"published_post_id": pub.id}, video_id=v.id,
                         post_id=v.post_id)
            created.append(pub)
    except publishing.PublishError as exc:
        db.rollback()
        raise HTTPException(400, str(exc)) from exc
    db.commit()
    return {"publications": [ser.publication(p) for p in created]}


@router.get("/publications")
def list_publications(db: Session = Depends(get_db)) -> list[dict]:
    return [ser.publication(p) for p in db.scalars(select(PublishedPost).order_by(PublishedPost.id.desc()).limit(500))]


@router.post("/publications/{pid}/refresh")
def refresh(pid: int, db: Session = Depends(get_db)) -> dict:
    p = get_or_404(db, PublishedPost, pid)
    publishing.refresh_status(db, p)
    return ser.publication(p)


@router.post("/publications/{pid}/retry")
def retry(pid: int, db: Session = Depends(get_db)) -> dict:
    """Retry a failed publication using the same rendered video (nothing is re-rendered)."""
    p = get_or_404(db, PublishedPost, pid)
    if p.status != PublishStatus.failed.value:
        raise HTTPException(400, "Only failed publications can be retried")
    try:
        publishing.validate_publishable(p.video)
        if p.scheduled_for:
            publishing.validate_schedule(p.scheduled_for)
    except publishing.PublishError as exc:
        raise HTTPException(400, str(exc)) from exc
    p.status, p.error, p.platform_video_id = PublishStatus.uploading.value, None, None
    jobs.enqueue(db, JobType.publish_video, {"published_post_id": p.id}, video_id=p.video_id)
    db.commit()
    return ser.publication(p)
