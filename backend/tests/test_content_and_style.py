from app.services.content import content_hash, normalize_hashtags, reading_time_seconds
from tests.conftest import png_bytes, run_jobs


def test_helpers():
    assert normalize_hashtags(["#Self Respect", "selfrespect", "#growth!", ""]) == ["SelfRespect", "growth"]
    assert reading_time_seconds(" ".join(["w"] * 200)) == 60
    assert content_hash(["A b.", "C"]) == content_hash(["a  b", "c!"])


def test_generate_batch_edit_approve_flow(client, fake_claude):
    r = client.post("/api/posts/generate", json={"count": 7, "category": "Discipline", "word_count": 60})
    assert r.status_code == 200, r.text
    batch = r.json()["batch_id"]
    run_jobs()
    posts = client.get(f"/api/posts?batch_id={batch}").json()
    assert len(posts) == 7
    assert len(fake_claude.calls) == 2  # 5 + 2 posts per chunk
    p = posts[0]
    assert p["full_text"] == "\n\n".join(p["paragraphs"])
    assert p["estimated_reading_time"] > 0 and p["hashtags"] == ["discipline", "growth"]
    assert p["status"] == "draft" and p["workflow_stage"] == "content_review"

    # Avoid list of existing posts is sent to Claude to prevent repetition.
    assert "do not repeat" in fake_claude.calls[1]["messages"][0]["content"][0]["text"]

    pid = p["id"]
    assert client.post(f"/api/posts/{pid}/approve").json()["workflow_stage"] == "ready_to_render"
    edited = client.put(f"/api/posts/{pid}", json={"paragraphs": ["New hook.", "New truth.", "New lesson."]}).json()
    assert edited["status"] == "draft", "editing approved text requires re-approval"
    assert edited["full_text"] == "New hook.\n\nNew truth.\n\nNew lesson."

    # Repeat the last batch with one click.
    r = client.post("/api/posts/generate/repeat")
    assert r.status_code == 200
    run_jobs()
    assert client.get("/api/dashboard").json()["stats"]["total_posts"] >= 14


def test_improve_caption_review_and_bulk(client, fake_claude):
    client.post("/api/posts/generate", json={"count": 2, "category": "Confidence"})
    run_jobs()
    ids = [p["id"] for p in client.get("/api/posts?status=draft").json()[:2]]
    improved = client.post(f"/api/posts/{ids[0]}/improve", json={"instruction": "Shorter"}).json()
    assert improved["title"] == "Improved"
    cap = client.post(f"/api/posts/{ids[0]}/caption").json()
    assert cap["facebook_caption"] == "Read that twice." and cap["hashtags"] == ["SelfRespect", "growth"]
    rev = client.post(f"/api/posts/{ids[0]}/review").json()
    assert rev["quality_review"]["score"] == 8
    calls = len(fake_claude.calls)
    client.post(f"/api/posts/{ids[0]}/review")
    assert len(fake_claude.calls) == calls, "identical review served from cache"
    r = client.post("/api/posts/bulk", json={"post_ids": ids, "action": "approve"}).json()
    assert sorted(r["post_ids"]) == sorted(ids)


def test_generation_rejects_invalid_params(client):
    assert client.post("/api/posts/generate", json={"count": 0}).status_code == 422
    assert client.post("/api/posts/generate", json={"count": 51}).status_code == 422
    assert client.post("/api/posts/generate", json={"emotional_intensity": "extreme"}).status_code == 422


def test_screenshot_upload_analysis_cache_and_apply(client, fake_claude):
    files = [("files", ("a.png", png_bytes(color=(0, 0, 0)), "image/png")),
             ("files", ("b.png", png_bytes(color=(1, 1, 1)), "image/png"))]
    r = client.post("/api/references", files=files).json()
    ids = [s["id"] for s in r["created"]]
    assert len(ids) == 2
    # Duplicate upload is detected.
    dup = client.post("/api/references", files=[("files", ("a.png", png_bytes(color=(0, 0, 0)), "image/png"))]).json()
    assert dup["duplicates"] and not dup["created"]
    # Bad file type rejected.
    assert client.post("/api/references", files=[("files", ("x.gif", b"GIF89a", "image/gif"))]).status_code == 400

    r = client.post("/api/styles/analyze", json={"screenshot_ids": ids}).json()
    assert r["job"] and not r["cached"]
    run_jobs()
    images = [b for b in fake_claude.calls[-1]["messages"][0]["content"] if b["type"] == "image"]
    assert len(images) == 2
    styles = client.get("/api/styles").json()
    props = styles[0]["properties"]
    assert props["background"] == "#000000" and props["text_alignment"] == "left"
    assert props["font_size"] == 54 and props["horizontal_margin"] == 76  # pct -> px at 1080 wide

    calls = len(fake_claude.calls)
    again = client.post("/api/styles/analyze", json={"screenshot_ids": list(reversed(ids))}).json()
    assert again["cached"] is True and len(fake_claude.calls) == calls

    sid = styles[0]["id"]
    edited = client.put(f"/api/styles/{sid}", json={"properties": {"font_size": 60}}).json()
    assert edited["manually_edited"] and edited["properties"]["font_size"] == 60
    applied = client.post(f"/api/styles/{sid}/apply", json={}).json()
    assert applied["template"]["settings"]["font_size"] == 60
    assert applied["template"]["settings"]["username_color"] == "#8A8A8A"
    assert applied["profile"]["style_profile_id"] == sid


def test_claude_not_configured_fails_job_cleanly(client):
    from app.services import claude as claude_mod

    svc = claude_mod.ClaudeService()
    svc.settings = svc.settings.model_copy(update={"anthropic_api_key": None})
    claude_mod.set_claude(svc)
    try:
        job = client.post("/api/posts/generate", json={"count": 1}).json()["job"]
        run_jobs()
        j = client.get(f"/api/jobs/{job['id']}").json()
        assert j["status"] == "failed" and "ANTHROPIC_API_KEY" in j["error"] and j["attempts"] == 1
    finally:
        claude_mod.set_claude(None)
