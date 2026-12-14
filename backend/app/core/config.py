"""Application settings, loaded from environment variables (and an optional .env file)."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(BACKEND_DIR.parent / ".env", BACKEND_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: str = "development"
    log_level: str = "INFO"

    # Storage
    database_url: str = f"sqlite:///{BACKEND_DIR / 'data' / 'app.db'}"
    media_root: Path = BACKEND_DIR / "data" / "media"
    max_upload_mb: int = 50
    auto_migrate: bool = True

    # Claude (the only LLM provider used by this application)
    anthropic_api_key: str | None = None
    claude_model: str = "claude-opus-5-5"
    claude_effort: str = "medium"
    claude_max_tokens: int = 16000
    # "default" enables Anthropic server-side refusal fallbacks; "off" disables them.
    claude_fallbacks: str = "default"
    claude_validation_retries: int = 2

    # Rendering
    ffmpeg_path: str = "ffmpeg"
    ffprobe_path: str = "ffprobe"
    render_timeout_seconds: int = 300

    # Background worker
    run_worker_in_process: bool = True
    worker_poll_seconds: float = 2.0
    analytics_refresh_hours: float = 6.0

    # Security: used to encrypt stored platform tokens and sign OAuth state.
    secret_key: str = Field(default="dev-insecure-change-me")

    # Meta / Facebook
    meta_app_id: str | None = None
    meta_app_secret: str | None = None
    meta_redirect_uri: str = "http://localhost:8000/api/publishing/facebook/oauth/callback"
    meta_graph_version: str = "v23.0"
    meta_oauth_scopes: str = (
        "pages_show_list,pages_read_engagement,pages_manage_posts,read_insights"
    )

    frontend_url: str = "http://localhost:5173"
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    @field_validator("media_root", mode="before")
    @classmethod
    def _resolve_media_root(cls, v: str | Path) -> Path:
        p = Path(v)
        return p if p.is_absolute() else (BACKEND_DIR / p).resolve()

    @property
    def claude_configured(self) -> bool:
        return bool(self.anthropic_api_key)

    @property
    def meta_oauth_configured(self) -> bool:
        return bool(self.meta_app_id and self.meta_app_secret)

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")


@lru_cache
def get_settings() -> Settings:
    return Settings()
