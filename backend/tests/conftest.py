"""Test configuration.

Environment is set *before* the app is imported so every test session uses a throw-away
SQLite database and media directory. Claude is replaced by a scripted fake client; the
Graph API by an httpx MockTransport. FFmpeg and Playwright run for real in render tests.
"""

from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from types import SimpleNamespace

_TMP = Path(tempfile.mkdtemp(prefix="cf-tests-"))
os.environ.update({
    # Set TEST_DATABASE_URL to run the suite against PostgreSQL (use a throw-away database).
    "DATABASE_URL": os.environ.get("TEST_DATABASE_URL", f"sqlite:///{_TMP / 'test.db'}"),
    "MEDIA_ROOT": str(_TMP / "media"),
    "RUN_WORKER_IN_PROCESS": "false",
    "AUTO_MIGRATE": "true",
    "ANTHROPIC_API_KEY": "test-key",
    "SECRET_KEY": "test-secret",
    "META_APP_ID": "123",
    "META_APP_SECRET": "abc",
    "CLAUDE_VALIDATION_RETRIES": "2",
})

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from PIL import Image  # noqa: E402

from app.db import SessionLocal  # noqa: E402
from app.main import app  # noqa: E402
from app.services import claude as claude_mod  # noqa: E402

HAS_FFMPEG = shutil.which("ffmpeg") is not None


def _chromium_available() -> bool:
    try:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            return Path(p.chromium.executable_path).exists()
    except Exception:
        return False


HAS_CHROMIUM = _chromium_available()
needs_render = pytest.mark.skipif(not (HAS_FFMPEG and HAS_CHROMIUM),
                                  reason="ffmpeg and Playwright Chromium required")


class FakeClaude:
    """Mimics the parts of anthropic.Anthropic used by ClaudeService."""

    def __init__(self):
        self.calls: list[dict] = []
        self.queue: list[str | dict] = []  # scripted raw responses, consumed first
        self.stop_reason = "end_turn"
        self.messages = SimpleNamespace(create=self._create)
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    def _create(self, **kw):
        self.calls.append(kw)
        if self.queue:
            item = self.queue.pop(0)
            text = item if isinstance(item, str) else json.dumps(item)
        else:
            text = json.dumps(self._auto(kw))
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=text)], stop_reason=self.stop_reason,
                               usage=SimpleNamespace(input_tokens=10, output_tokens=10, cache_read_input_tokens=0))

    def _auto(self, kw) -> dict:
        system = kw["system"][0]["text"]
        user_text = " ".join(b.get("text", "") for b in kw["messages"][0]["content"] if b["type"] == "text")
        if "reverse-engineers" in system:
            return STYLE_RESPONSE
        if "demanding editor" in system:
            return {"score": 8, "verdict": "pass", "strengths": ["Clear hook"], "issues": [],
                    "cliches_found": [], "suggested_category": "Life lessons"}
        if "captions and hashtags" in system:
            return {"facebook_caption": "Read that twice.", "hashtags": ["#SelfRespect", "growth", "Self Respect"]}
        n = 1
        if user_text.startswith("Write "):
            n = int(user_text.split()[1])
        idx = len(self.calls)
        posts = [{
            "title": f"Post {idx}-{i}",
            "category": "Discipline",
            "paragraphs": [f"You already know what you need to do ({idx}-{i}).",
                           "The hard part is doing it on the days nobody is watching.",
                           "Discipline is just keeping promises to yourself."],
            "facebook_caption": "Which promise are you keeping today?",
            "hashtags": ["discipline", "#growth"],
        } for i in range(n)]
        if "Rewrite this post" in user_text:
            return {**posts[0], "title": "Improved"}
        return {"posts": posts}


STYLE_RESPONSE = {
    "background_color": "#000000", "text_color": "#FFFFFF", "page_name_color": "#FFFFFF",
    "username_color": "#8A8A8A", "font_category": "sans-serif", "font_family_guess": "Helvetica",
    "body_font_weight": "regular", "page_name_font_weight": "bold", "username_font_style": "italic",
    "text_alignment": "left", "aspect_ratio": "9:16", "layout": "social_post",
    "profile_image_shape": "circular", "profile_image_diameter_pct_width": 12.0,
    "header_layout": "avatar_left_names_right", "username_position": "below_name",
    "header_top_pct_height": 14.0, "header_to_body_gap_pct_height": 3.5,
    "body_font_size_pct_width": 5.0, "page_name_font_size_pct_width": 4.2,
    "username_font_size_pct_width": 3.5, "line_height_ratio": 1.3, "paragraph_spacing_ratio": 1.0,
    "horizontal_margin_pct_width": 7.0, "content_vertical_position": "top",
    "content_spacing": "generous", "verification_badge_present": False,
    "visual_hierarchy": ["header", "body"], "composition_summary": "Text post on black",
    "uncertain_properties": [],
}


@pytest.fixture(scope="session")
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture()
def fake_claude():
    fake = FakeClaude()
    claude_mod.set_claude(claude_mod.ClaudeService(client=fake))
    yield fake
    claude_mod.set_claude(None)


@pytest.fixture()
def db(client):
    with SessionLocal() as s:
        yield s


def png_bytes(w=540, h=960, color=(0, 0, 0)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (w, h), color).save(buf, "PNG")
    return buf.getvalue()


def tone_bytes(seconds=4, freq=440, fmt="mp3") -> bytes:
    out = _TMP / f"tone_{seconds}_{freq}.{fmt}"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i",
                    f"sine=frequency={freq}:duration={seconds}", "-ac", "2", str(out)], check=True)
    return out.read_bytes()


def run_jobs() -> int:
    from app.services.jobs import run_pending

    return run_pending()
