"""HTML -> PNG rendering with Playwright (headless Chromium).

One browser is kept per thread and reused across renders; a page is opened per render.
"""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger(__name__)
_local = threading.local()


class RenderError(RuntimeError):
    pass


@dataclass
class StillResult:
    path: Path
    font_size_px: float
    overflow: bool


def _browser():
    browser = getattr(_local, "browser", None)
    if browser is not None and browser.is_connected():
        return browser
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:  # pragma: no cover
        raise RenderError("Playwright is not installed") from exc
    try:
        pw = sync_playwright().start()
        browser = pw.chromium.launch(args=["--disable-gpu", "--font-render-hinting=none"])
    except Exception as exc:
        raise RenderError(
            f"Could not launch Chromium ({exc}). Run: python -m playwright install chromium"
        ) from exc
    _local.pw, _local.browser = pw, browser
    return browser


def render_png(html: str, out_path: Path, width: int, height: int, timeout_ms: int = 30000) -> StillResult:
    browser = _browser()
    page = browser.new_page(viewport={"width": width, "height": height}, device_scale_factor=1)
    try:
        page.set_content(html, wait_until="load", timeout=timeout_ms)
        page.wait_for_function("window.__fit && window.__fit.done === true", timeout=timeout_ms)
        fit = page.evaluate("window.__fit")
        page.screenshot(path=str(out_path), type="png", full_page=False,
                        clip={"x": 0, "y": 0, "width": width, "height": height})
    except RenderError:
        raise
    except Exception as exc:
        raise RenderError(f"Visual rendering failed: {exc}") from exc
    finally:
        page.close()
    return StillResult(out_path, float(fit.get("fontSize", 0)), bool(fit.get("overflow")))


def shutdown() -> None:
    browser = getattr(_local, "browser", None)
    pw = getattr(_local, "pw", None)
    try:
        if browser:
            browser.close()
        if pw:
            pw.stop()
    except Exception:  # pragma: no cover
        pass
    _local.browser = _local.pw = None
