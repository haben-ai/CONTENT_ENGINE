"""Publishing and analytics against a mocked Graph API (no network)."""

from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlparse

import httpx
import pytest

from app.core import security
from app.models import ApprovalStatus, GeneratedPost, PostStatus, PublishingAccount, RenderedVideo, RenderStatus
from app.services import analytics, facebook, storage
from tests.conftest import run_jobs


class FakeGraph:
    def __init__(self):
        self.requests: list[httpx.Request] = []
        self.fail_finish = False
        self.insights_error = False

    def __call__(self, req: httpx.Request) -> httpx.Response:
        self.requests.append(req)
        url, path = req.url, req.url.path
        form = parse_qs(req.content.decode()) if req.method == "POST" and "rupload" not in str(url) else {}
        if path.endswith("/oauth/access_token"):
            return httpx.Response(200, json={"access_token": "LONG" if "fb_exchange_token" in str(url) else "SHORT"})
        if path.endswith("/me/accounts"):
            return httpx.Response(200, json={"data": [
                {"id": "111", "name": "Quiet Strength", "access_token": "PAGE_TOKEN_111", "tasks": ["CREATE_CONTENT"]},
                {"id": "222", "name": "Second Page", "access_token": "PAGE_TOKEN_222", "tasks": []}]})
        if path.endswith("/111/video_reels"):
            if form.get("upload_phase") == ["start"]:
                return httpx.Response(200, json={"video_id": "vid-1", "upload_url": "https://rupload"})
            if self.fail_finish:
                return httpx.Response(400, json={"error": {"message": "Invalid parameter", "code": 100}})
            return httpx.Response(200, json={"success": True})
        if "rupload.facebook.com" in str(url):
            assert req.headers["Authorization"] == "OAuth PAGE_TOKEN_111"
            assert int(req.headers["file_size"]) == len(req.content) > 0
            return httpx.Response(200, json={"success": True})
        if path.endswith("/vid-1/video_insights"):
            if self.insights_error:
                return httpx.Response(400, json={"error": {"message": "(#100) metric unsupported"}})
            return httpx.Response(200, json={"data": [
                {"name": "fb_reels_total_plays", "values": [{"value": 1234}]},
                {"name": "post_video_avg_time_watched", "values": [{"value": 5400}]},
                {"name": "post_video_likes_by_reaction_type", "values": [{"value": {"REACTION_LIKE": 40, "REACTION_LOVE": 2}}]},
            ]})
        if path.endswith("/vid-1"):
            return httpx.Response(200, json={"status": {"video_status": "ready", "publishing_phase": {"status": "complete"}},
                                             "permalink_url": "/reel/vid-1", "post_id": "111_999"})
        if path.endswith("/111_999"):
            return httpx.Response(200, json={"id": "111_999", "reactions": {"summary": {"total_count": 45}},
                                             "comments": {"summary": {"total_count": 7}}})
        if path.endswith("/333"):
            return httpx.Response(200, json={"id": "333", "name": "Manual Page"})
        return httpx.Response(404, json={"error": {"message": f"unmocked {req.method} {url}"}})


@pytest.fixture()
def graph(monkeypatch):
    fake = FakeGraph()
    monkeypatch.setattr(facebook, "TRANSPORT", httpx.MockTransport(fake))
    return fake


def _rendered_video(db, approved=True) -> RenderedVideo:
    post = GeneratedPost(title="T", paragraphs=["a", "b"], full_text="a\n\nb", facebook_caption="Caption here",
                         hashtags=["one", "two"], content_hash=f"h{datetime.now().timestamp()}",
                         status=PostStatus.approved.value)
    db.add(post)
    db.flush()
    rel, _ = storage.save_bytes(b"\x00" * 2048, "renders", ".mp4")
    v = RenderedVideo(post_id=post.id, status=RenderStatus.rendered.value, video_path=rel,
                      approval_status=(ApprovalStatus.approved if approved else ApprovalStatus.pending).value)
    db.add(v)
    db.commit()
    return v


def test_oauth_flow_connects_pages_and_never_exposes_tokens(client, graph, db):
    start = client.get("/api/publishing/facebook/oauth/start").json()["url"]
    q = parse_qs(urlparse(start).query)
    assert q["client_id"] == ["123"] and "pages_manage_posts" in q["scope"][0]
    state = q["state"][0]
    assert security.verify_state(state) and not security.verify_state(state + "x")

    bad = client.get("/api/publishing/facebook/oauth/callback?code=c&state=forged", follow_redirects=False)
    assert "error=" in bad.headers["location"]
    r = client.get(f"/api/publishing/facebook/oauth/callback?code=c&state={state}", follow_redirects=False)
    assert r.status_code in (302, 307) and "connected=2" in r.headers["location"]

    status = client.get("/api/publishing/status").json()
    assert {a["name"] for a in status["accounts"]} >= {"Quiet Strength", "Second Page"}
    assert "PAGE_TOKEN" not in str(status)
    acct = db.query(PublishingAccount).filter_by(external_id="111").one()
    assert acct.access_token_encrypted != "PAGE_TOKEN_111"
    assert security.decrypt(acct.access_token_encrypted) == "PAGE_TOKEN_111"

    client.post(f"/api/publishing/accounts/{acct.id}/activate")
    m = client.post("/api/publishing/accounts/manual", json={"page_id": "333", "access_token": "x" * 30})
    assert m.status_code == 200 and m.json()["name"] == "Manual Page"
    client.post(f"/api/publishing/accounts/{acct.id}/activate")


def test_publish_reel_then_collect_analytics(client, graph, db):
    v = _rendered_video(db)
    pending = _rendered_video(db, approved=False)
    assert client.post("/api/publishing/publish", json={"video_ids": [pending.id]}).status_code == 400

    r = client.post("/api/publishing/publish", json={"video_ids": [v.id], "publish_type": "reel"})
    assert r.status_code == 200, r.text
    pub = r.json()["publications"][0]
    assert pub["caption"] == "Caption here\n\n#one #two"
    run_jobs()
    pub = next(p for p in client.get("/api/publishing/publications").json() if p["id"] == pub["id"])
    assert pub["status"] == "published", pub["error"]
    assert pub["platform_video_id"] == "vid-1" and pub["permalink"] == "https://www.facebook.com/reel/vid-1"
    finish = [rq for rq in graph.requests if rq.url.path.endswith("video_reels") and b"finish" in rq.content][0]
    assert b"video_state=PUBLISHED" in finish.content
    # Publishing the same video twice is refused.
    assert client.post("/api/publishing/publish", json={"video_ids": [v.id]}).status_code == 400

    client.post(f"/api/analytics/refresh?published_post_id={pub['id']}")
    run_jobs()
    data = client.get("/api/analytics").json()
    row = next(p for p in data["posts"] if p["id"] == pub["id"])
    m = row["latest_metrics"]
    assert m["views"] == 1234 and m["avg_watch_time_ms"] == 5400 and m["reactions"] == 45 and m["comments"] == 7
    assert m["reach"] is None and "reach" in m["unavailable"] and "total_watch_time_ms" in m["unavailable"]
    assert m["shares"] == 0  # Graph omits `shares` for never-shared posts


def test_scheduled_publish_and_failure_keeps_video(client, graph, db):
    v = _rendered_video(db)
    too_soon = (datetime.now(timezone.utc) + timedelta(minutes=2)).isoformat()
    assert client.post("/api/publishing/publish",
                       json={"video_ids": [v.id], "scheduled_for": too_soon}).status_code == 400

    graph.fail_finish = True
    when = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
    pub = client.post("/api/publishing/publish", json={"video_ids": [v.id], "scheduled_for": when}).json()["publications"][0]
    run_jobs()
    failed = next(p for p in client.get("/api/publishing/publications").json() if p["id"] == pub["id"])
    assert failed["status"] == "failed" and "Invalid parameter" in failed["error"]
    db.expire_all()
    assert storage.resolve(db.get(RenderedVideo, v.id).video_path).exists(), "video kept after failed publish"

    graph.fail_finish = False
    assert client.post(f"/api/publishing/publications/{pub['id']}/retry").json()["status"] == "uploading"
    run_jobs()
    ok = next(p for p in client.get("/api/publishing/publications").json() if p["id"] == pub["id"])
    assert ok["status"] == "scheduled"
    finish = [rq for rq in graph.requests if b"upload_phase=finish" in rq.content][-1]
    assert b"video_state=SCHEDULED" in finish.content and b"scheduled_publish_time=" in finish.content


def test_parse_metrics_reports_missing_values_honestly():
    m = analytics.parse_metrics([], None)
    assert all(v is None for v in m.values())
    m = analytics.parse_metrics([{"name": "total_video_views", "values": [{"value": "12"}]}],
                                {"id": "1", "shares": {"count": 3}})
    assert m["views"] == 12 and m["shares"] == 3 and m["reach"] is None
