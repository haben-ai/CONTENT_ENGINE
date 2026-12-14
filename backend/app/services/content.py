"""Claude-powered post writing, rewriting, captioning and quality review."""

from __future__ import annotations

import hashlib
import logging
import math
import re
import uuid
from typing import Literal

from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import ContentCategory, GeneratedPost, PostStatus
from app.services.claude import ClaudeService

log = logging.getLogger(__name__)

BUILTIN_CATEGORIES = [
    "Masculinity", "Relationships", "Self-respect", "Discipline", "Personal development",
    "Confidence", "Emotional intelligence", "Life lessons", "Motivation", "Ambition",
]
CHUNK_SIZE = 5          # posts per Claude call
MAX_BATCH = 50
WORDS_PER_MINUTE = 200  # average silent reading speed


# --------------------------------------------------------------------------- schemas


class GenerationParams(BaseModel):
    count: int = Field(default=5, ge=1, le=MAX_BATCH)
    category: str = Field(default="Life lessons", min_length=2, max_length=80)
    target_audience: str = Field(default="Men aged 20-40", max_length=200)
    tone: str = Field(default="Direct, honest, warm", max_length=120)
    word_count: int = Field(default=70, ge=20, le=250)
    language: str = Field(default="English", max_length=40)
    emotional_intensity: Literal["low", "medium", "high"] = "medium"
    extra_instructions: str = Field(default="", max_length=1000)
    page_profile_id: int | None = None


class PostDraft(BaseModel):
    title: str = Field(min_length=2, max_length=200)
    category: str = Field(min_length=2, max_length=80)
    paragraphs: list[str] = Field(min_length=2, max_length=6)
    facebook_caption: str = Field(min_length=1, max_length=2200)
    hashtags: list[str] = Field(min_length=1, max_length=12)

    @field_validator("paragraphs")
    @classmethod
    def _paragraphs(cls, v: list[str]) -> list[str]:
        v = [p.strip() for p in v if p and p.strip()]
        if len(v) < 2:
            raise ValueError("at least 2 non-empty paragraphs are required")
        return v

    @field_validator("hashtags")
    @classmethod
    def _hashtags(cls, v: list[str]) -> list[str]:
        return normalize_hashtags(v)


class PostBatch(BaseModel):
    posts: list[PostDraft]


class CaptionResult(BaseModel):
    facebook_caption: str = Field(min_length=1, max_length=2200)
    hashtags: list[str] = Field(min_length=1, max_length=12)

    @field_validator("hashtags")
    @classmethod
    def _hashtags(cls, v: list[str]) -> list[str]:
        return normalize_hashtags(v)


class QualityReview(BaseModel):
    score: int = Field(ge=1, le=10)
    verdict: Literal["pass", "revise"]
    strengths: list[str]
    issues: list[str]
    cliches_found: list[str]
    suggested_category: str


_post_props = {
    "title": {"type": "string", "description": "Short internal title (not shown in the video)"},
    "category": {"type": "string"},
    "paragraphs": {"type": "array", "items": {"type": "string"}},
    "facebook_caption": {"type": "string"},
    "hashtags": {"type": "array", "items": {"type": "string"}},
}
POST_SCHEMA = {"type": "object", "properties": _post_props}
BATCH_SCHEMA = {"type": "object", "properties": {"posts": {"type": "array", "items": POST_SCHEMA}}}
CAPTION_SCHEMA = {"type": "object", "properties": {
    "facebook_caption": {"type": "string"}, "hashtags": {"type": "array", "items": {"type": "string"}}}}
REVIEW_SCHEMA = {"type": "object", "properties": {
    "score": {"type": "integer"},
    "verdict": {"type": "string", "enum": ["pass", "revise"]},
    "strengths": {"type": "array", "items": {"type": "string"}},
    "issues": {"type": "array", "items": {"type": "string"}},
    "cliches_found": {"type": "array", "items": {"type": "string"}},
    "suggested_category": {"type": "string"},
}}

WRITER_SYSTEM = """You write short, original text posts for a Facebook page. Each post is shown \
as large white text on a black vertical video, so every word must earn its place.

Default structure (three paragraphs):
1. An opening hook that speaks directly to the reader ("you").
2. A short paragraph naming an uncomfortable truth or a situation the reader will recognise.
3. A final paragraph that lands one memorable lesson.

Style rules:
- Natural, conversational language. Short, punchy sentences. Everyday vocabulary.
- Concrete over abstract: specific moments, behaviours and choices.
- Create real emotional connection; respect the reader, never insult or shame them.
- Avoid generic motivational cliches (e.g. "rise and grind", "level up", "be the best version \
of yourself", "everything happens for a reason", "hustle", "trust the process") and avoid \
repeating phrases, openings or sentence patterns across posts.
- Write original material. Never copy or closely paraphrase known quotes or other creators' posts.
- No emojis, no hashtags and no quotation marks inside the paragraphs.
- Each paragraph is plain text with no line breaks inside it.

The facebook_caption is a 1-3 sentence companion line that invites engagement without \
clickbait and without repeating the post verbatim. Hashtags: 3-8 relevant tags without \
spaces, lowercase or CamelCase, no '#' needed."""

CAPTION_SYSTEM = """You write Facebook captions and hashtags for short text-on-black video posts. \
The caption is 1-3 sentences, invites genuine engagement, avoids clickbait and does not repeat \
the post verbatim. Give 3-8 relevant hashtags without spaces."""

REVIEW_SYSTEM = """You are a demanding editor of short social media posts. Judge the post for: \
a strong hook, emotional connection, clarity, short sentences, originality, absence of \
cliches and repetition, and whether the final lesson is memorable. Score 1-10 \
(7+ means publishable). Be specific and brief in strengths and issues."""


# --------------------------------------------------------------------------- helpers


def normalize_hashtags(tags: list[str]) -> list[str]:
    out: list[str] = []
    for t in tags:
        t = re.sub(r"[^\w]", "", t.lstrip("#"), flags=re.UNICODE)
        if t and t.lower() not in {o.lower() for o in out}:
            out.append(t)
    return out[:12]


def full_text(paragraphs: list[str]) -> str:
    return "\n\n".join(p.strip() for p in paragraphs if p.strip())


def reading_time_seconds(text: str) -> int:
    words = len(text.split())
    return max(1, math.ceil(words / WORDS_PER_MINUTE * 60))


def content_hash(paragraphs: list[str]) -> str:
    norm = re.sub(r"\W+", " ", full_text(paragraphs).lower()).strip()
    return hashlib.sha256(norm.encode()).hexdigest()


def apply_text(post: GeneratedPost, paragraphs: list[str]) -> None:
    post.paragraphs = [p.strip() for p in paragraphs if p.strip()]
    post.full_text = full_text(post.paragraphs)
    post.estimated_reading_time = reading_time_seconds(post.full_text)
    post.content_hash = content_hash(post.paragraphs)


def ensure_categories(db: Session) -> None:
    existing = set(db.scalars(select(ContentCategory.name)))
    for name in BUILTIN_CATEGORIES:
        if name not in existing:
            db.add(ContentCategory(name=name, is_builtin=True))
    db.flush()


def get_or_create_category(db: Session, name: str) -> ContentCategory:
    name = name.strip()[:80]
    cat = db.scalar(select(ContentCategory).where(ContentCategory.name.ilike(name)))
    if cat is None:
        cat = ContentCategory(name=name)
        db.add(cat)
        db.flush()
    return cat


def _brief(p: GenerationParams, n: int, avoid: list[str]) -> str:
    lines = [
        f"Write {n} distinct posts.",
        f"Category: {p.category}",
        f"Target audience: {p.target_audience}",
        f"Tone: {p.tone}",
        f"Language: {p.language} (write the paragraphs, caption and title in this language)",
        f"Emotional intensity: {p.emotional_intensity}",
        f"Approximate length: {p.word_count} words per post across all paragraphs.",
    ]
    if p.extra_instructions.strip():
        lines.append(f"Additional instructions from the page owner: {p.extra_instructions.strip()}")
    if avoid:
        lines.append("Existing posts on this page (do not repeat their ideas, hooks or phrasing):")
        lines += [f"- {a}" for a in avoid]
    lines.append(f'Set "category" to "{p.category}" for every post.')
    return "\n".join(lines)


def _recent_openings(db: Session, category_id: int | None, limit: int = 30) -> list[str]:
    q = select(GeneratedPost).where(GeneratedPost.status != PostStatus.rejected.value)
    if category_id:
        q = q.where(GeneratedPost.category_id == category_id)
    posts = db.scalars(q.order_by(GeneratedPost.id.desc()).limit(limit))
    return [f"{p.title}: {p.paragraphs[0][:140]}" for p in posts if p.paragraphs]


# --------------------------------------------------------------------------- operations


def generate_posts(db: Session, claude: ClaudeService, params: GenerationParams,
                   batch_id: str | None = None, on_progress=None) -> list[GeneratedPost]:
    batch_id = batch_id or uuid.uuid4().hex[:12]
    category = get_or_create_category(db, params.category)
    created: list[GeneratedPost] = []
    seen_hashes = set(db.scalars(select(GeneratedPost.content_hash)))
    remaining = params.count
    stalls = 0
    while remaining > 0 and stalls < 2:
        n = min(CHUNK_SIZE, remaining)
        avoid = _recent_openings(db, category.id)
        result = claude.structured(task="generate_posts", system=WRITER_SYSTEM,
                                   content=_brief(params, n, avoid), schema=BATCH_SCHEMA,
                                   output_model=PostBatch)
        added = 0
        for d in result.posts[:n]:
            post = GeneratedPost(page_profile_id=params.page_profile_id, category_id=category.id,
                                 batch_id=batch_id, title=d.title.strip(), full_text="",
                                 facebook_caption=d.facebook_caption.strip(), hashtags=d.hashtags,
                                 generation_params=params.model_dump(), status=PostStatus.draft.value)
            apply_text(post, d.paragraphs)
            if post.content_hash in seen_hashes:
                log.info("Skipping duplicate post '%s'", post.title)
                continue
            seen_hashes.add(post.content_hash)
            db.add(post)
            db.flush()
            created.append(post)
            added += 1
        remaining -= added
        stalls = stalls + 1 if added == 0 else 0
        if on_progress:
            on_progress(int(len(created) / params.count * 100), f"{len(created)}/{params.count} posts written")
    return created


def regenerate_post(db: Session, claude: ClaudeService, post: GeneratedPost) -> GeneratedPost:
    params = GenerationParams(**{**(post.generation_params or {}), "count": 1,
                                 "category": post.category.name if post.category else "Life lessons"})
    avoid = _recent_openings(db, post.category_id)
    result = claude.structured(task="generate_posts", system=WRITER_SYSTEM,
                               content=_brief(params, 1, avoid), schema=BATCH_SCHEMA, output_model=PostBatch)
    if not result.posts:
        raise ValueError("Claude returned no post")
    _overwrite(post, result.posts[0])
    return post


def improve_post(db: Session, claude: ClaudeService, post: GeneratedPost, instruction: str) -> GeneratedPost:
    content = (
        f"Rewrite this post following the instruction while keeping the same core idea.\n"
        f"Instruction: {instruction.strip() or 'Make it sharper, more original and more memorable.'}\n"
        f"Category: {post.category.name if post.category else 'General'}\n\nCurrent post:\n{post.full_text}"
    )
    draft = claude.structured(task="improve_post", system=WRITER_SYSTEM, content=content,
                              schema=POST_SCHEMA, output_model=PostDraft, db=db,
                              cache_key={"text": post.full_text, "instruction": instruction})
    _overwrite(post, draft)
    return post


def generate_caption(db: Session, claude: ClaudeService, post: GeneratedPost) -> GeneratedPost:
    res = claude.structured(task="caption", system=CAPTION_SYSTEM,
                            content=f"Post:\n{post.full_text}", schema=CAPTION_SCHEMA,
                            output_model=CaptionResult, db=db, cache_key={"text": post.full_text})
    post.facebook_caption, post.hashtags = res.facebook_caption, res.hashtags
    return post


def review_post(db: Session, claude: ClaudeService, post: GeneratedPost) -> QualityReview:
    review = claude.structured(task="review", system=REVIEW_SYSTEM,
                               content=f"Post:\n{post.full_text}", schema=REVIEW_SCHEMA,
                               output_model=QualityReview, db=db, cache_key={"text": post.full_text},
                               max_tokens=4000)
    post.quality_review = {**review.model_dump(), "content_hash": post.content_hash}
    return review


def _overwrite(post: GeneratedPost, d: PostDraft) -> None:
    post.title = d.title.strip()
    post.facebook_caption = d.facebook_caption.strip()
    post.hashtags = d.hashtags
    apply_text(post, d.paragraphs)
    post.status = PostStatus.draft.value
    post.quality_review = None


def caption_with_hashtags(post: GeneratedPost) -> str:
    tags = " ".join(f"#{t}" for t in post.hashtags or [])
    return f"{post.facebook_caption.strip()}\n\n{tags}".strip()
