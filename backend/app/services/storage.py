"""File management for uploads and generated media.

All stored paths are *relative* to MEDIA_ROOT so the data directory can be moved.
Every resolve/delete goes through `resolve()` which refuses paths outside MEDIA_ROOT.
"""

from __future__ import annotations

import hashlib
import shutil
import uuid
from pathlib import Path

from app.core.config import get_settings

SUBDIRS = ("screenshots", "profile", "music", "renders", "tmp")


class StorageError(ValueError):
    pass


def media_root() -> Path:
    root = get_settings().media_root
    for sub in SUBDIRS:
        (root / sub).mkdir(parents=True, exist_ok=True)
    return root


def resolve(rel_path: str | None) -> Path:
    if not rel_path:
        raise StorageError("Empty path")
    root = media_root().resolve()
    p = (root / rel_path).resolve()
    if root != p and root not in p.parents:
        raise StorageError("Path escapes media root")
    return p


def relative(path: Path) -> str:
    return str(path.resolve().relative_to(media_root().resolve()))


def save_bytes(data: bytes, subdir: str, suffix: str) -> tuple[str, str]:
    """Store bytes under a random name. Returns (relative_path, sha256)."""
    if subdir not in SUBDIRS:
        raise StorageError(f"Unknown subdir {subdir}")
    digest = hashlib.sha256(data).hexdigest()
    name = f"{uuid.uuid4().hex}{suffix.lower()}"
    path = media_root() / subdir / name
    path.write_bytes(data)
    return relative(path), digest


def new_render_dir(video_id: int) -> Path:
    d = media_root() / "renders" / f"video_{video_id}_{uuid.uuid4().hex[:8]}"
    d.mkdir(parents=True, exist_ok=True)
    return d


def delete(rel_path: str | None) -> int:
    """Delete a file or directory inside MEDIA_ROOT. Returns bytes freed."""
    if not rel_path:
        return 0
    try:
        p = resolve(rel_path)
    except StorageError:
        return 0
    if not p.exists():
        return 0
    if p.is_dir():
        size = sum(f.stat().st_size for f in p.rglob("*") if f.is_file())
        shutil.rmtree(p)
        return size
    size = p.stat().st_size
    p.unlink()
    return size


def dir_size(rel_dir: str) -> int:
    p = resolve(rel_dir)
    return sum(f.stat().st_size for f in p.rglob("*") if f.is_file()) if p.exists() else 0
