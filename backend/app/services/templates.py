"""Visual template engine.

A template *kind* is an HTML/Jinja file plus a dict of default settings. To add a new
layout, drop a file in app/templates/ and register it in TEMPLATE_KINDS.

Effective settings for a render are resolved in this order (later wins):
    kind defaults -> VideoTemplate.settings -> PageProfile brand overrides
All pixel values are expressed for a 1080px-wide canvas and scaled to the output width.
"""

from __future__ import annotations

import base64
import mimetypes
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, select_autoescape

from app.models import GeneratedPost, PageProfile, VideoTemplate
from app.services import storage

TEMPLATE_DIR = Path(__file__).resolve().parents[1] / "templates"
REFERENCE_WIDTH = 1080

# Defaults derived only from the documented reference format (black background, white
# left-aligned text, circular avatar, bold white name, grey italic username).
SOCIAL_POST_DEFAULTS: dict[str, Any] = {
    "background_color": "#000000",
    "text_color": "#FFFFFF",
    "page_name_color": "#FFFFFF",
    "username_color": "#8E8E8E",
    "font_family": "Helvetica Neue, Helvetica, Arial, sans-serif",
    "font_size": 58,            # maximum body size; auto-fit shrinks from here
    "min_font_size": 30,        # never shrink below; overflow at this size fails QC
    "font_weight": 400,
    "line_height": 1.35,
    "paragraph_spacing": 1.1,   # gap between paragraphs, in multiples of font size
    "text_alignment": "left",
    "top_margin": 260,
    "bottom_margin": 200,
    "horizontal_margin": 80,
    "profile_image_size": 140,
    "header_spacing": 70,       # gap between header and body text
    "header_gap": 28,           # gap between avatar and name block
    "page_name_size": 46,
    "username_size": 38,
    "vertical_position": "top", # top | center
    "show_header": True,
}


@dataclass(frozen=True)
class TemplateKind:
    key: str
    label: str
    file: str
    defaults: dict[str, Any] = field(default_factory=dict)


TEMPLATE_KINDS: dict[str, TemplateKind] = {
    "social_post": TemplateKind("social_post", "Text social post (reference format)",
                                "social_post.html.j2", SOCIAL_POST_DEFAULTS),
}

NUMERIC_KEYS = {
    "font_size", "min_font_size", "font_weight", "line_height", "paragraph_spacing", "top_margin",
    "bottom_margin", "horizontal_margin", "profile_image_size", "header_spacing", "header_gap",
    "page_name_size", "username_size",
}

_env = Environment(
    loader=FileSystemLoader(TEMPLATE_DIR),
    autoescape=select_autoescape(["html", "j2"]),
    trim_blocks=True,
    lstrip_blocks=True,
)


def get_kind(key: str | None) -> TemplateKind:
    return TEMPLATE_KINDS.get(key or "social_post", TEMPLATE_KINDS["social_post"])


def clean_settings(kind: TemplateKind, settings: dict[str, Any] | None) -> dict[str, Any]:
    """Keep only known keys, coerce numerics. Unknown keys are dropped."""
    out: dict[str, Any] = {}
    for k, v in (settings or {}).items():
        if k not in kind.defaults or v is None or v == "":
            continue
        if k in NUMERIC_KEYS:
            try:
                v = float(v)
            except (TypeError, ValueError):
                continue
        elif k == "show_header":
            v = bool(v)
        out[k] = v
    return out


def resolve_settings(
    template: VideoTemplate | None,
    profile: PageProfile | None,
    overrides: dict[str, Any] | None = None,
) -> dict[str, Any]:
    kind = get_kind(template.kind if template else None)
    s = dict(kind.defaults)
    if template:
        s.update(clean_settings(kind, template.settings))
    if profile:
        brand = {
            "background_color": profile.background_color,
            "text_color": profile.text_color,
            "username_color": profile.username_color,
            "font_family": profile.font_family,
            "font_size": profile.font_size,
            "text_alignment": profile.text_alignment,
        }
        s.update(clean_settings(kind, brand))
    if overrides:
        s.update(clean_settings(kind, overrides))
    if s["text_alignment"] not in ("left", "center", "right", "justify"):
        s["text_alignment"] = "left"
    if s["vertical_position"] not in ("top", "center"):
        s["vertical_position"] = "top"
    s["min_font_size"] = min(s["min_font_size"], s["font_size"])
    return s


def _data_uri(rel_path: str | None) -> str | None:
    if not rel_path:
        return None
    try:
        p = storage.resolve(rel_path)
    except storage.StorageError:
        return None
    if not p.exists():
        return None
    mime = mimetypes.guess_type(p.name)[0] or "image/png"
    return f"data:{mime};base64,{base64.b64encode(p.read_bytes()).decode()}"


def badge_allowed(profile: PageProfile | None) -> bool:
    return bool(profile and profile.show_verified_badge and profile.verified_attested_at)


def render_html(
    *,
    paragraphs: list[str],
    profile: PageProfile | None,
    template: VideoTemplate | None,
    width: int | None = None,
    height: int | None = None,
    overrides: dict[str, Any] | None = None,
) -> str:
    kind = get_kind(template.kind if template else None)
    s = resolve_settings(template, profile, overrides)
    width = width or (profile.video_width if profile else 1080)
    height = height or (profile.video_height if profile else 1920)
    return _env.get_template(kind.file).render(
        s=s,
        scale=width / REFERENCE_WIDTH,
        width=width,
        height=height,
        paragraphs=[p.strip() for p in paragraphs if p and p.strip()],
        page_name=profile.page_name if profile else "Page name",
        username=profile.username if profile else "@username",
        avatar=_data_uri(profile.profile_image_path) if profile else None,
        show_badge=badge_allowed(profile),
    )


def render_post_html(post: GeneratedPost, profile: PageProfile | None, template: VideoTemplate | None) -> str:
    return render_html(paragraphs=post.paragraphs, profile=profile, template=template)
