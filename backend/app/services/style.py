"""Reference screenshot analysis with Claude vision -> reusable StyleProfile."""

from __future__ import annotations

import hashlib
import io
from typing import Literal

from PIL import Image
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import ReferenceScreenshot, StyleProfile, VideoTemplate
from app.services import storage
from app.services.claude import ClaudeService, image_block
from app.services.templates import REFERENCE_WIDTH, clean_settings, get_kind

PROMPT_VERSION = "style-v1"
MAX_IMAGES = 8
MAX_EDGE = 1568  # larger images cost more tokens without improving layout analysis

Weight = Literal["light", "regular", "medium", "semibold", "bold"]


class StyleAnalysis(BaseModel):
    background_color: str = Field(pattern=r"^#[0-9A-Fa-f]{6}$")
    text_color: str = Field(pattern=r"^#[0-9A-Fa-f]{6}$")
    page_name_color: str = Field(pattern=r"^#[0-9A-Fa-f]{6}$")
    username_color: str = Field(pattern=r"^#[0-9A-Fa-f]{6}$")
    font_category: Literal["sans-serif", "serif", "monospace", "other"]
    font_family_guess: str
    body_font_weight: Weight
    page_name_font_weight: Weight
    username_font_style: Literal["normal", "italic"]
    text_alignment: Literal["left", "center", "right", "justify"]
    aspect_ratio: str
    layout: str
    profile_image_shape: Literal["circular", "rounded_square", "square", "none"]
    profile_image_diameter_pct_width: float = Field(ge=0, le=60)
    header_layout: Literal["avatar_left_names_right", "avatar_above_names", "no_header", "other"]
    username_position: Literal["below_name", "beside_name", "none"]
    header_top_pct_height: float = Field(ge=0, le=100)
    header_to_body_gap_pct_height: float = Field(ge=0, le=50)
    body_font_size_pct_width: float = Field(gt=0, le=20)
    page_name_font_size_pct_width: float = Field(ge=0, le=20)
    username_font_size_pct_width: float = Field(ge=0, le=20)
    line_height_ratio: float = Field(ge=0.8, le=3)
    paragraph_spacing_ratio: float = Field(ge=0, le=5)
    horizontal_margin_pct_width: float = Field(ge=0, le=45)
    content_vertical_position: Literal["top", "center", "bottom"]
    content_spacing: Literal["tight", "normal", "generous"]
    verification_badge_present: bool
    visual_hierarchy: list[str]
    composition_summary: str
    uncertain_properties: list[str]


SCHEMA = {
    "type": "object",
    "properties": {
        "background_color": {"type": "string", "description": "#RRGGBB"},
        "text_color": {"type": "string"},
        "page_name_color": {"type": "string"},
        "username_color": {"type": "string"},
        "font_category": {"type": "string", "enum": ["sans-serif", "serif", "monospace", "other"]},
        "font_family_guess": {"type": "string"},
        "body_font_weight": {"type": "string", "enum": list(Weight.__args__)},
        "page_name_font_weight": {"type": "string", "enum": list(Weight.__args__)},
        "username_font_style": {"type": "string", "enum": ["normal", "italic"]},
        "text_alignment": {"type": "string", "enum": ["left", "center", "right", "justify"]},
        "aspect_ratio": {"type": "string"},
        "layout": {"type": "string"},
        "profile_image_shape": {"type": "string", "enum": ["circular", "rounded_square", "square", "none"]},
        "profile_image_diameter_pct_width": {"type": "number"},
        "header_layout": {"type": "string", "enum": ["avatar_left_names_right", "avatar_above_names", "no_header", "other"]},
        "username_position": {"type": "string", "enum": ["below_name", "beside_name", "none"]},
        "header_top_pct_height": {"type": "number"},
        "header_to_body_gap_pct_height": {"type": "number"},
        "body_font_size_pct_width": {"type": "number"},
        "page_name_font_size_pct_width": {"type": "number"},
        "username_font_size_pct_width": {"type": "number"},
        "line_height_ratio": {"type": "number"},
        "paragraph_spacing_ratio": {"type": "number"},
        "horizontal_margin_pct_width": {"type": "number"},
        "content_vertical_position": {"type": "string", "enum": ["top", "center", "bottom"]},
        "content_spacing": {"type": "string", "enum": ["tight", "normal", "generous"]},
        "verification_badge_present": {"type": "boolean"},
        "visual_hierarchy": {"type": "array", "items": {"type": "string"}},
        "composition_summary": {"type": "string"},
        "uncertain_properties": {"type": "array", "items": {"type": "string"}},
    },
}

SYSTEM = """You are a meticulous visual designer who reverse-engineers social media post layouts \
from screenshots so they can be rebuilt in HTML/CSS.

Measure, do not guess. Express every size as a percentage of the screenshot's width \
(or height where the field name says so), measured on the image itself:
- body_font_size_pct_width: the font size (em box, roughly cap height x 1.4) of the main body text.
- line_height_ratio: baseline-to-baseline distance divided by font size.
- paragraph_spacing_ratio: the extra blank gap between paragraphs divided by font size.
- header_top_pct_height: distance from the top of the image to the top of the avatar/header.
- header_to_body_gap_pct_height: gap between the bottom of the header and the first body line.
- horizontal_margin_pct_width: distance from the left edge to the start of the body text.
Report colours as #RRGGBB as they appear. When several screenshots are provided, describe \
the shared design and average the measurements. If a property cannot be established from \
the images, give your best measurement and list the field name in uncertain_properties. \
Never describe the text content itself; only the visual style. Report a verification badge \
only if one is actually visible."""


def _prepare(path_rel: str, mime: str) -> tuple[bytes, str]:
    raw = storage.resolve(path_rel).read_bytes()
    img = Image.open(io.BytesIO(raw))
    if max(img.size) <= MAX_EDGE and mime in ("image/png", "image/jpeg", "image/webp"):
        return raw, mime
    img.thumbnail((MAX_EDGE, MAX_EDGE))
    buf = io.BytesIO()
    img.convert("RGB").save(buf, format="PNG")
    return buf.getvalue(), "image/png"


def source_hash(screens: list[ReferenceScreenshot], model: str) -> str:
    key = "|".join(sorted(s.sha256 for s in screens)) + f"|{model}|{PROMPT_VERSION}"
    return hashlib.sha256(key.encode()).hexdigest()


def analysis_to_properties(a: StyleAnalysis) -> dict:
    """Flatten the analysis into the editable style profile (pixels at 1080x1920)."""
    w, h = REFERENCE_WIDTH, 1920
    weight_map = {"light": 300, "regular": 400, "medium": 500, "semibold": 600, "bold": 700}
    font_stack = {
        "sans-serif": "Helvetica Neue, Helvetica, Arial, sans-serif",
        "serif": "Georgia, Times New Roman, serif",
        "monospace": "Menlo, Consolas, monospace",
        "other": "Helvetica Neue, Helvetica, Arial, sans-serif",
    }[a.font_category]
    font_px = round(a.body_font_size_pct_width / 100 * w)
    return {
        "background": a.background_color.upper(),
        "text_color": a.text_color.upper(),
        "page_name_color": a.page_name_color.upper(),
        "username_color": a.username_color.upper(),
        "font_family": font_stack,
        "font_family_guess": a.font_family_guess,
        "font_weight": a.body_font_weight,
        "font_weight_numeric": weight_map[a.body_font_weight],
        "username_style": a.username_font_style,
        "text_alignment": a.text_alignment,
        "layout": "social_post",
        "aspect_ratio": a.aspect_ratio,
        "profile_image": a.profile_image_shape,
        "profile_image_size": round(a.profile_image_diameter_pct_width / 100 * w),
        "header_layout": a.header_layout,
        "username_position": a.username_position,
        "top_margin": round(a.header_top_pct_height / 100 * h),
        "header_spacing": round(a.header_to_body_gap_pct_height / 100 * h),
        "font_size": font_px,
        "page_name_size": round(a.page_name_font_size_pct_width / 100 * w) or 46,
        "username_size": round(a.username_font_size_pct_width / 100 * w) or 38,
        "line_height": round(a.line_height_ratio, 2),
        "paragraph_spacing": round(a.paragraph_spacing_ratio, 2),
        "horizontal_margin": round(a.horizontal_margin_pct_width / 100 * w),
        "vertical_position": "center" if a.content_vertical_position == "center" else "top",
        "content_spacing": a.content_spacing,
        "verification_badge_seen": a.verification_badge_present,
        "visual_hierarchy": a.visual_hierarchy,
        "composition": a.composition_summary,
        "uncertain": a.uncertain_properties,
    }


def analyze(db: Session, claude: ClaudeService, screenshot_ids: list[int], name: str | None = None,
            force: bool = False) -> StyleProfile:
    screens = list(db.scalars(select(ReferenceScreenshot).where(ReferenceScreenshot.id.in_(screenshot_ids))))
    if not screens:
        raise ValueError("No screenshots selected")
    if len(screens) > MAX_IMAGES:
        raise ValueError(f"Select at most {MAX_IMAGES} screenshots per analysis")
    h = source_hash(screens, claude.model)
    if not force:
        existing = db.scalar(select(StyleProfile).where(StyleProfile.source_hash == h))
        if existing:
            return existing  # identical screenshots were already analysed: no Claude call

    content: list[dict] = []
    for i, s in enumerate(screens, 1):
        data, mime = _prepare(s.file_path, s.mime_type)
        content.append({"type": "text", "text": f"Screenshot {i} (original size {s.width}x{s.height}px):"})
        content.append(image_block(data, mime))
    content.append({"type": "text", "text": "Analyse the shared visual style of these reference posts."})

    result = claude.structured(task="style_analysis", system=SYSTEM, content=content,
                               schema=SCHEMA, output_model=StyleAnalysis)
    profile = StyleProfile(
        name=name or f"Style from {len(screens)} screenshot{'s' if len(screens) > 1 else ''}",
        source_hash=h, properties=analysis_to_properties(result),
        analysis=result.model_dump(), model=claude.model,
    )
    db.add(profile)
    db.flush()
    for s in screens:
        s.style_profile_id = profile.id
    return profile


def properties_to_template_settings(props: dict) -> dict:
    """Map an (edited) style profile onto VideoTemplate settings keys."""
    kind = get_kind("social_post")
    mapping = {
        "background": "background_color", "text_color": "text_color",
        "page_name_color": "page_name_color", "username_color": "username_color",
        "font_family": "font_family", "font_weight_numeric": "font_weight",
        "text_alignment": "text_alignment", "profile_image_size": "profile_image_size",
        "top_margin": "top_margin", "header_spacing": "header_spacing", "font_size": "font_size",
        "page_name_size": "page_name_size", "username_size": "username_size",
        "line_height": "line_height", "paragraph_spacing": "paragraph_spacing",
        "horizontal_margin": "horizontal_margin", "vertical_position": "vertical_position",
    }
    raw = {dst: props.get(src) for src, dst in mapping.items() if props.get(src) not in (None, "")}
    if props.get("profile_image") == "none":
        raw["show_header"] = False
    return clean_settings(kind, raw)


def apply_to_template(template: VideoTemplate, profile: StyleProfile) -> None:
    template.settings = {**(template.settings or {}), **properties_to_template_settings(profile.properties)}
