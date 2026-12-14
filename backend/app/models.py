"""SQLAlchemy models.

Status values are stored as plain strings (validated by the enums below) so that
migrations stay simple across SQLite and PostgreSQL.
"""

from __future__ import annotations

import enum
from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base, TimestampMixin, UTCDateTime, utcnow


class PostStatus(str, enum.Enum):
    draft = "draft"
    approved = "approved"
    rejected = "rejected"


class RenderStatus(str, enum.Enum):
    pending = "pending"
    rendering = "rendering"
    rendered = "rendered"
    failed = "failed"


class ApprovalStatus(str, enum.Enum):
    pending = "pending"
    approved = "approved"
    rejected = "rejected"


class PublishStatus(str, enum.Enum):
    uploading = "uploading"
    processing = "processing"
    scheduled = "scheduled"
    published = "published"
    failed = "failed"


class ScheduleStatus(str, enum.Enum):
    pending = "pending"
    submitted = "submitted"
    failed = "failed"
    cancelled = "cancelled"


class JobStatus(str, enum.Enum):
    queued = "queued"
    running = "running"
    succeeded = "succeeded"
    failed = "failed"
    cancelled = "cancelled"


class JobType(str, enum.Enum):
    analyze_style = "analyze_style"
    generate_posts = "generate_posts"
    render_video = "render_video"
    publish_video = "publish_video"
    collect_analytics = "collect_analytics"


# --------------------------------------------------------------------------- identity


class User(TimestampMixin, Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str | None] = mapped_column(String(255), unique=True)
    display_name: Mapped[str] = mapped_column(String(120), default="Owner")

    page_profiles: Mapped[list[PageProfile]] = relationship(back_populates="user")


class PageProfile(TimestampMixin, Base):
    __tablename__ = "page_profiles"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    page_name: Mapped[str] = mapped_column(String(120), default="My Page")
    username: Mapped[str] = mapped_column(String(120), default="@mypage")
    profile_image_path: Mapped[str | None] = mapped_column(String(500))

    # Brand overrides. NULL means "use the template's value".
    background_color: Mapped[str | None] = mapped_column(String(16))
    text_color: Mapped[str | None] = mapped_column(String(16))
    username_color: Mapped[str | None] = mapped_column(String(16))
    font_family: Mapped[str | None] = mapped_column(String(200))
    font_size: Mapped[int | None] = mapped_column(Integer)
    text_alignment: Mapped[str | None] = mapped_column(String(10))

    # A verification badge may only be displayed when the owner attests the page is verified.
    show_verified_badge: Mapped[bool] = mapped_column(Boolean, default=False)
    verified_attested_at: Mapped[datetime | None] = mapped_column(UTCDateTime())

    default_duration_seconds: Mapped[float] = mapped_column(Float, default=15.0)
    video_width: Mapped[int] = mapped_column(Integer, default=1080)
    video_height: Mapped[int] = mapped_column(Integer, default=1920)
    default_music_id: Mapped[int | None] = mapped_column(
        ForeignKey("music_tracks.id", ondelete="SET NULL")
    )
    default_template_id: Mapped[int | None] = mapped_column(
        ForeignKey("video_templates.id", ondelete="SET NULL")
    )
    style_profile_id: Mapped[int | None] = mapped_column(
        ForeignKey("style_profiles.id", ondelete="SET NULL")
    )

    auto_render_on_approval: Mapped[bool] = mapped_column(Boolean, default=False)
    auto_publish: Mapped[bool] = mapped_column(Boolean, default=False)
    last_generation_params: Mapped[dict | None] = mapped_column(JSON)

    user: Mapped[User] = relationship(back_populates="page_profiles")


# --------------------------------------------------------------------------- style


class StyleProfile(TimestampMixin, Base):
    __tablename__ = "style_profiles"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    # Hash of (sorted screenshot hashes + model + prompt version); identical inputs reuse the profile.
    source_hash: Mapped[str | None] = mapped_column(String(64), index=True)
    properties: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    analysis: Mapped[dict[str, Any] | None] = mapped_column(JSON)  # Claude's full structured answer
    model: Mapped[str | None] = mapped_column(String(80))
    manually_edited: Mapped[bool] = mapped_column(Boolean, default=False)

    screenshots: Mapped[list[ReferenceScreenshot]] = relationship(back_populates="style_profile")


class ReferenceScreenshot(TimestampMixin, Base):
    __tablename__ = "reference_screenshots"
    id: Mapped[int] = mapped_column(primary_key=True)
    file_path: Mapped[str] = mapped_column(String(500))
    original_filename: Mapped[str] = mapped_column(String(255))
    mime_type: Mapped[str] = mapped_column(String(50))
    sha256: Mapped[str] = mapped_column(String(64), unique=True)
    width: Mapped[int] = mapped_column(Integer)
    height: Mapped[int] = mapped_column(Integer)
    notes: Mapped[str | None] = mapped_column(Text)
    style_profile_id: Mapped[int | None] = mapped_column(
        ForeignKey("style_profiles.id", ondelete="SET NULL"), index=True
    )
    style_profile: Mapped[StyleProfile | None] = relationship(back_populates="screenshots")


class VideoTemplate(TimestampMixin, Base):
    __tablename__ = "video_templates"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    # Key into the template registry (app/services/templates.py); new layouts register a new kind.
    kind: Mapped[str] = mapped_column(String(50), default="social_post")
    settings: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    is_default: Mapped[bool] = mapped_column(Boolean, default=False)


# --------------------------------------------------------------------------- content


class ContentCategory(TimestampMixin, Base):
    __tablename__ = "content_categories"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(80), unique=True)
    description: Mapped[str | None] = mapped_column(Text)
    is_builtin: Mapped[bool] = mapped_column(Boolean, default=False)


class GeneratedPost(TimestampMixin, Base):
    __tablename__ = "generated_posts"
    __table_args__ = (Index("ix_posts_status_created", "status", "created_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    page_profile_id: Mapped[int | None] = mapped_column(
        ForeignKey("page_profiles.id", ondelete="SET NULL"), index=True
    )
    category_id: Mapped[int | None] = mapped_column(
        ForeignKey("content_categories.id", ondelete="SET NULL"), index=True
    )
    batch_id: Mapped[str | None] = mapped_column(String(40), index=True)
    title: Mapped[str] = mapped_column(String(300))
    paragraphs: Mapped[list[str]] = mapped_column(JSON, default=list)
    full_text: Mapped[str] = mapped_column(Text)
    facebook_caption: Mapped[str] = mapped_column(Text, default="")
    hashtags: Mapped[list[str]] = mapped_column(JSON, default=list)
    estimated_reading_time: Mapped[int] = mapped_column(Integer, default=0)  # seconds
    content_hash: Mapped[str] = mapped_column(String(64), index=True)
    status: Mapped[str] = mapped_column(String(20), default=PostStatus.draft.value)
    generation_params: Mapped[dict | None] = mapped_column(JSON)
    quality_review: Mapped[dict | None] = mapped_column(JSON)
    music_track_id: Mapped[int | None] = mapped_column(
        ForeignKey("music_tracks.id", ondelete="SET NULL")
    )
    template_id: Mapped[int | None] = mapped_column(
        ForeignKey("video_templates.id", ondelete="SET NULL")
    )
    duration_seconds: Mapped[float | None] = mapped_column(Float)

    category: Mapped[ContentCategory | None] = relationship()
    music_track: Mapped[MusicTrack | None] = relationship()
    videos: Mapped[list[RenderedVideo]] = relationship(
        back_populates="post", order_by="RenderedVideo.id.desc()"
    )


class MusicTrack(TimestampMixin, Base):
    __tablename__ = "music_tracks"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    file_path: Mapped[str] = mapped_column(String(500))
    original_filename: Mapped[str] = mapped_column(String(255))
    mime_type: Mapped[str] = mapped_column(String(50))
    sha256: Mapped[str] = mapped_column(String(64), unique=True)
    duration_seconds: Mapped[float] = mapped_column(Float)
    license_note: Mapped[str | None] = mapped_column(Text)
    rights_confirmed: Mapped[bool] = mapped_column(Boolean, default=False)
    volume: Mapped[float] = mapped_column(Float, default=0.8)  # 0..2 linear gain
    fade_in_seconds: Mapped[float] = mapped_column(Float, default=1.0)
    fade_out_seconds: Mapped[float] = mapped_column(Float, default=1.5)
    start_offset_seconds: Mapped[float] = mapped_column(Float, default=0.0)


# --------------------------------------------------------------------------- video


class RenderedVideo(TimestampMixin, Base):
    __tablename__ = "rendered_videos"
    __table_args__ = (Index("ix_videos_status_approval", "status", "approval_status"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    post_id: Mapped[int] = mapped_column(ForeignKey("generated_posts.id", ondelete="CASCADE"), index=True)
    template_id: Mapped[int | None] = mapped_column(ForeignKey("video_templates.id", ondelete="SET NULL"))
    music_track_id: Mapped[int | None] = mapped_column(ForeignKey("music_tracks.id", ondelete="SET NULL"))
    status: Mapped[str] = mapped_column(String(20), default=RenderStatus.pending.value)
    approval_status: Mapped[str] = mapped_column(String(20), default=ApprovalStatus.pending.value)
    progress: Mapped[int] = mapped_column(Integer, default=0)
    image_path: Mapped[str | None] = mapped_column(String(500))
    video_path: Mapped[str | None] = mapped_column(String(500))
    thumbnail_path: Mapped[str | None] = mapped_column(String(500))
    duration_seconds: Mapped[float] = mapped_column(Float, default=15.0)
    width: Mapped[int] = mapped_column(Integer, default=1080)
    height: Mapped[int] = mapped_column(Integer, default=1920)
    fps: Mapped[int] = mapped_column(Integer, default=30)
    audio_volume: Mapped[float | None] = mapped_column(Float)
    fade_in_seconds: Mapped[float | None] = mapped_column(Float)
    fade_out_seconds: Mapped[float | None] = mapped_column(Float)
    file_size_bytes: Mapped[int | None] = mapped_column(Integer)
    render_settings: Mapped[dict | None] = mapped_column(JSON)  # snapshot used for this render
    qc_report: Mapped[dict | None] = mapped_column(JSON)
    error: Mapped[str | None] = mapped_column(Text)
    rendered_at: Mapped[datetime | None] = mapped_column(UTCDateTime())

    post: Mapped[GeneratedPost] = relationship(back_populates="videos")
    music_track: Mapped[MusicTrack | None] = relationship()
    publications: Mapped[list[PublishedPost]] = relationship(back_populates="video")


# --------------------------------------------------------------------------- publishing


class PublishingAccount(TimestampMixin, Base):
    __tablename__ = "publishing_accounts"
    __table_args__ = (UniqueConstraint("provider", "external_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    provider: Mapped[str] = mapped_column(String(30), default="facebook")
    external_id: Mapped[str] = mapped_column(String(64))  # Facebook Page id
    name: Mapped[str] = mapped_column(String(200))
    access_token_encrypted: Mapped[str] = mapped_column(Text)  # never returned by the API
    token_expires_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    tasks: Mapped[list[str] | None] = mapped_column(JSON)
    is_active: Mapped[bool] = mapped_column(Boolean, default=False)
    last_error: Mapped[str | None] = mapped_column(Text)


class ScheduledPost(TimestampMixin, Base):
    __tablename__ = "scheduled_posts"
    id: Mapped[int] = mapped_column(primary_key=True)
    video_id: Mapped[int] = mapped_column(ForeignKey("rendered_videos.id", ondelete="CASCADE"), index=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("publishing_accounts.id", ondelete="CASCADE"))
    scheduled_for: Mapped[datetime] = mapped_column(UTCDateTime(), index=True)
    publish_type: Mapped[str] = mapped_column(String(20), default="reel")
    status: Mapped[str] = mapped_column(String(20), default=ScheduleStatus.pending.value)
    published_post_id: Mapped[int | None] = mapped_column(ForeignKey("published_posts.id", ondelete="SET NULL"))
    error: Mapped[str | None] = mapped_column(Text)


class PublishedPost(TimestampMixin, Base):
    __tablename__ = "published_posts"
    id: Mapped[int] = mapped_column(primary_key=True)
    video_id: Mapped[int] = mapped_column(ForeignKey("rendered_videos.id", ondelete="CASCADE"), index=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("publishing_accounts.id", ondelete="CASCADE"), index=True)
    publish_type: Mapped[str] = mapped_column(String(20), default="reel")
    status: Mapped[str] = mapped_column(String(20), default=PublishStatus.uploading.value, index=True)
    caption: Mapped[str] = mapped_column(Text, default="")
    platform_video_id: Mapped[str | None] = mapped_column(String(64), index=True)
    platform_post_id: Mapped[str | None] = mapped_column(String(128))
    permalink: Mapped[str | None] = mapped_column(String(500))
    scheduled_for: Mapped[datetime | None] = mapped_column(UTCDateTime())
    published_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    error: Mapped[str | None] = mapped_column(Text)
    raw_status: Mapped[dict | None] = mapped_column(JSON)

    video: Mapped[RenderedVideo] = relationship(back_populates="publications")
    account: Mapped[PublishingAccount] = relationship()
    analytics: Mapped[list[PostAnalytics]] = relationship(
        back_populates="published_post", order_by="PostAnalytics.collected_at"
    )


class PostAnalytics(Base):
    """One snapshot of metrics as returned by the Graph API. NULL means the API did not provide it."""

    __tablename__ = "post_analytics"
    __table_args__ = (Index("ix_analytics_post_time", "published_post_id", "collected_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    published_post_id: Mapped[int] = mapped_column(ForeignKey("published_posts.id", ondelete="CASCADE"))
    collected_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)
    views: Mapped[int | None] = mapped_column(Integer)
    reach: Mapped[int | None] = mapped_column(Integer)
    reactions: Mapped[int | None] = mapped_column(Integer)
    comments: Mapped[int | None] = mapped_column(Integer)
    shares: Mapped[int | None] = mapped_column(Integer)
    avg_watch_time_ms: Mapped[float | None] = mapped_column(Float)
    total_watch_time_ms: Mapped[float | None] = mapped_column(Float)
    retention: Mapped[dict | None] = mapped_column(JSON)
    unavailable: Mapped[list[str]] = mapped_column(JSON, default=list)
    raw: Mapped[dict | None] = mapped_column(JSON)

    published_post: Mapped[PublishedPost] = relationship(back_populates="analytics")


# --------------------------------------------------------------------------- jobs & cache


class WorkflowJob(TimestampMixin, Base):
    __tablename__ = "workflow_jobs"
    __table_args__ = (Index("ix_jobs_status_run_after", "status", "run_after"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    type: Mapped[str] = mapped_column(String(40), index=True)
    status: Mapped[str] = mapped_column(String(20), default=JobStatus.queued.value)
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    result: Mapped[dict | None] = mapped_column(JSON)
    error: Mapped[str | None] = mapped_column(Text)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, default=2)
    progress: Mapped[int] = mapped_column(Integer, default=0)
    progress_message: Mapped[str | None] = mapped_column(String(300))
    post_id: Mapped[int | None] = mapped_column(Integer, index=True)
    video_id: Mapped[int | None] = mapped_column(Integer, index=True)
    run_after: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime())


class LlmCacheEntry(Base):
    """Cached Claude responses for deterministic tasks (identical request -> identical answer)."""

    __tablename__ = "llm_cache"
    id: Mapped[int] = mapped_column(primary_key=True)
    request_hash: Mapped[str] = mapped_column(String(64), unique=True)
    task: Mapped[str] = mapped_column(String(40))
    model: Mapped[str] = mapped_column(String(80))
    response: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)
