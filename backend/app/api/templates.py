from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.api import serializers as ser
from app.api.deps import ensure_defaults, get_or_404
from app.db import get_db
from app.models import GeneratedPost, VideoTemplate
from app.services import templates as tpl

router = APIRouter(prefix="/api", tags=["templates"])

SAMPLE = [
    "You don't need everyone to understand your decisions.",
    "Some people only knew the version of you that stayed quiet and said yes to everything. "
    "Of course your growth looks like a problem to them.",
    "Explain yourself less. Protect your peace more.",
]


@router.get("/templates/kinds")
def kinds() -> list[dict]:
    return [{"key": k.key, "label": k.label, "defaults": k.defaults} for k in tpl.TEMPLATE_KINDS.values()]


@router.get("/templates")
def list_templates(db: Session = Depends(get_db)) -> list[dict]:
    ensure_defaults(db)
    return [ser.template(t) for t in db.scalars(select(VideoTemplate).order_by(VideoTemplate.id))]


class TemplateBody(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    kind: str = "social_post"
    settings: dict = Field(default_factory=dict)
    is_default: bool = False


def _validate(body: TemplateBody) -> dict:
    if body.kind not in tpl.TEMPLATE_KINDS:
        raise HTTPException(400, f"Unknown template kind '{body.kind}'")
    return tpl.clean_settings(tpl.get_kind(body.kind), body.settings)


@router.post("/templates")
def create_template(body: TemplateBody, db: Session = Depends(get_db)) -> dict:
    t = VideoTemplate(name=body.name, kind=body.kind, settings=_validate(body), is_default=body.is_default)
    db.add(t)
    db.flush()
    if body.is_default:
        db.execute(update(VideoTemplate).where(VideoTemplate.id != t.id).values(is_default=False))
    db.commit()
    return ser.template(t)


@router.put("/templates/{tid}")
def update_template(tid: int, body: TemplateBody, db: Session = Depends(get_db)) -> dict:
    t = get_or_404(db, VideoTemplate, tid)
    t.name, t.kind, t.settings = body.name, body.kind, _validate(body)
    if body.is_default:
        t.is_default = True
        db.execute(update(VideoTemplate).where(VideoTemplate.id != t.id).values(is_default=False))
    db.commit()
    return ser.template(t)


@router.delete("/templates/{tid}")
def delete_template(tid: int, db: Session = Depends(get_db)) -> dict:
    t = get_or_404(db, VideoTemplate, tid)
    if db.scalar(select(VideoTemplate.id).where(VideoTemplate.id != tid).limit(1)) is None:
        raise HTTPException(400, "Cannot delete the only template")
    db.delete(t)
    db.commit()
    return {"deleted": tid}


class PreviewRequest(BaseModel):
    post_id: int | None = None
    paragraphs: list[str] | None = None
    template_id: int | None = None
    overrides: dict | None = None  # unsaved template-editor values


@router.post("/preview", response_class=HTMLResponse)
def preview(body: PreviewRequest, db: Session = Depends(get_db)) -> HTMLResponse:
    """Exact HTML used for rendering, for live preview in an iframe (no Chromium needed)."""
    prof = ensure_defaults(db)
    post = get_or_404(db, GeneratedPost, body.post_id) if body.post_id else None
    paragraphs = body.paragraphs if body.paragraphs is not None else (post.paragraphs if post else SAMPLE)
    tid = body.template_id or (post.template_id if post else None) or prof.default_template_id
    t = db.get(VideoTemplate, tid) if tid else None
    html = tpl.render_html(paragraphs=paragraphs, profile=prof, template=t, overrides=body.overrides)
    return HTMLResponse(html)
