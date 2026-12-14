"""Meta Graph API client for Facebook Pages (OAuth, Reels/video publishing, insights).

Only official, documented endpoints are used:
- OAuth:   /dialog/oauth, /oauth/access_token, /me/accounts
- Reels:   POST /{page-id}/video_reels (upload_phase=start|finish) + rupload.facebook.com upload
- Video:   POST graph-video.facebook.com/{page-id}/videos
- Status:  GET /{video-id}?fields=status,permalink_url,post_id
- Metrics: GET /{video-id}/video_insights, GET /{post-id}?fields=reactions,comments,shares
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import httpx

from app.core.config import get_settings

log = logging.getLogger(__name__)
TIMEOUT = httpx.Timeout(60.0, connect=15.0)
UPLOAD_TIMEOUT = httpx.Timeout(600.0, connect=15.0)
# Tests install an httpx.MockTransport here; None means real network access.
TRANSPORT: httpx.BaseTransport | None = None


class GraphError(RuntimeError):
    def __init__(self, message: str, code: int | None = None, status: int | None = None):
        super().__init__(message)
        self.code, self.status = code, status


@dataclass
class PageInfo:
    id: str
    name: str
    access_token: str
    tasks: list[str]


class GraphClient:
    def __init__(self, http: httpx.Client | None = None):
        s = get_settings()
        self.version = s.meta_graph_version
        self.base = f"https://graph.facebook.com/{self.version}"
        self.video_base = f"https://graph-video.facebook.com/{self.version}"
        self.rupload = f"https://rupload.facebook.com/video-upload/{self.version}"
        self.http = http or httpx.Client(timeout=TIMEOUT, transport=TRANSPORT)

    # ------------------------------------------------------------------ plumbing

    def _handle(self, resp: httpx.Response) -> dict[str, Any]:
        try:
            data = resp.json()
        except ValueError:
            data = {}
        if resp.status_code >= 400 or "error" in data:
            err = data.get("error", {}) if isinstance(data, dict) else {}
            msg = err.get("error_user_msg") or err.get("message") or resp.text[:300]
            raise GraphError(f"Facebook API error: {msg}", err.get("code"), resp.status_code)
        return data

    def get(self, path: str, **params) -> dict[str, Any]:
        return self._handle(self.http.get(f"{self.base}/{path.lstrip('/')}", params=params))

    def post(self, path: str, **data) -> dict[str, Any]:
        return self._handle(self.http.post(f"{self.base}/{path.lstrip('/')}", data=data))

    # ------------------------------------------------------------------ OAuth

    def oauth_url(self, state: str) -> str:
        s = get_settings()
        q = urlencode({"client_id": s.meta_app_id, "redirect_uri": s.meta_redirect_uri,
                       "state": state, "scope": s.meta_oauth_scopes, "response_type": "code"})
        return f"https://www.facebook.com/{self.version}/dialog/oauth?{q}"

    def exchange_code(self, code: str) -> str:
        s = get_settings()
        short = self.get("oauth/access_token", client_id=s.meta_app_id, client_secret=s.meta_app_secret,
                         redirect_uri=s.meta_redirect_uri, code=code)["access_token"]
        # Long-lived user token -> page tokens derived from it do not expire.
        long = self.get("oauth/access_token", grant_type="fb_exchange_token", client_id=s.meta_app_id,
                        client_secret=s.meta_app_secret, fb_exchange_token=short)
        return long["access_token"]

    def list_pages(self, user_token: str) -> list[PageInfo]:
        pages: list[PageInfo] = []
        data = self.get("me/accounts", access_token=user_token, fields="id,name,access_token,tasks", limit=100)
        while True:
            for p in data.get("data", []):
                pages.append(PageInfo(p["id"], p["name"], p["access_token"], p.get("tasks", [])))
            nxt = data.get("paging", {}).get("next")
            if not nxt:
                return pages
            data = self._handle(self.http.get(nxt))

    def verify_page_token(self, page_id: str, page_token: str) -> PageInfo:
        p = self.get(page_id, access_token=page_token, fields="id,name")
        return PageInfo(p["id"], p["name"], page_token, [])

    # ------------------------------------------------------------------ publishing

    def publish_reel(self, page_id: str, token: str, video: Path, description: str,
                     scheduled_for: datetime | None = None) -> dict[str, Any]:
        start = self.post(f"{page_id}/video_reels", upload_phase="start", access_token=token)
        video_id = start["video_id"]
        size = video.stat().st_size
        with video.open("rb") as fh:
            resp = self.http.post(
                f"{self.rupload}/{video_id}",
                headers={"Authorization": f"OAuth {token}", "offset": "0", "file_size": str(size),
                         "Content-Type": "application/octet-stream"},
                content=fh.read(), timeout=UPLOAD_TIMEOUT,
            )
        up = self._handle(resp)
        if not up.get("success", True):
            raise GraphError(f"Reel upload was not accepted: {up}")
        finish: dict[str, Any] = {"upload_phase": "finish", "video_id": video_id, "access_token": token,
                                  "description": description}
        if scheduled_for:
            finish["video_state"] = "SCHEDULED"
            finish["scheduled_publish_time"] = str(int(scheduled_for.timestamp()))
        else:
            finish["video_state"] = "PUBLISHED"
        res = self.post(f"{page_id}/video_reels", **finish)
        return {"video_id": video_id, "finish": res}

    def publish_video(self, page_id: str, token: str, video: Path, description: str,
                      scheduled_for: datetime | None = None) -> dict[str, Any]:
        data: dict[str, Any] = {"access_token": token, "description": description}
        if scheduled_for:
            data["published"] = "false"
            data["scheduled_publish_time"] = str(int(scheduled_for.timestamp()))
        with video.open("rb") as fh:
            resp = self.http.post(f"{self.video_base}/{page_id}/videos", data=data,
                                  files={"source": (video.name, fh, "video/mp4")}, timeout=UPLOAD_TIMEOUT)
        res = self._handle(resp)
        return {"video_id": res.get("id"), "finish": res}

    def video_status(self, video_id: str, token: str) -> dict[str, Any]:
        return self.get(video_id, access_token=token, fields="status,permalink_url,post_id,created_time")

    # ------------------------------------------------------------------ insights

    def video_insights(self, video_id: str, token: str) -> list[dict[str, Any]]:
        return self.get(f"{video_id}/video_insights", access_token=token).get("data", [])

    def post_engagement(self, post_id: str, token: str) -> dict[str, Any]:
        return self.get(post_id, access_token=token,
                        fields="shares,reactions.summary(total_count).limit(0),comments.summary(total_count).limit(0)")
