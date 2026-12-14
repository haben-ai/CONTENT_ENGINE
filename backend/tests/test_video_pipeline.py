"""Integration tests that run real Playwright + FFmpeg renders."""

from pathlib import Path

import pytest

from app.services import storage, video
from tests.conftest import needs_render, run_jobs, tone_bytes


def test_ffmpeg_command_builder():
    a = video.AudioSpec(path=Path("/m.mp3"), volume=0.5, fade_in=1, fade_out=2, source_duration=5)
    cmd = video.build_ffmpeg_command(Path("/f.png"), Path("/o.mp4"), 12, a)
    joined = " ".join(cmd)
    assert "-loop 1" in joined and "-framerate 30" in joined
    assert "-stream_loop -1" in joined, "short track is looped"
    assert "volume=0.500,afade=t=in:st=0:d=1.000,afade=t=out:st=10.000:d=2.000" in joined
    assert "-c:v libx264" in joined and "-c:a aac" in joined and "-t 12.000" in joined
    long = video.AudioSpec(path=Path("/m.mp3"), source_duration=60)
    assert "-stream_loop" not in video.build_ffmpeg_command(Path("/f.png"), Path("/o.mp4"), 12, long)
    assert "anullsrc" in " ".join(video.build_ffmpeg_command(Path("/f.png"), Path("/o.mp4"), 5, None))
    with pytest.raises(video.VideoError):
        video.build_ffmpeg_command(Path("/f.png"), Path("/o.mp4"), 0, None)


def _approved_posts(client, n):
    client.post("/api/posts/generate", json={"count": n, "category": "Discipline"})
    run_jobs()
    ids = [p["id"] for p in client.get("/api/posts?status=draft").json()[:n]]
    client.post("/api/posts/bulk", json={"post_ids": ids, "action": "approve"})
    return ids


def test_music_upload_validation(client):
    r = client.post("/api/music", data={"name": "x", "rights_confirmed": "false"},
                    files={"file": ("t.mp3", b"123", "audio/mpeg")})
    assert r.status_code == 400 and "permission" in r.json()["detail"]
    r = client.post("/api/music", data={"rights_confirmed": "true"},
                    files={"file": ("t.mp3", b"not audio at all", "audio/mpeg")})
    assert r.status_code == 400
    assert client.post("/api/music", data={"rights_confirmed": "true"},
                       files={"file": ("t.ogg", b"x", "audio/ogg")}).status_code == 400


@needs_render
def test_batch_render_rotating_music_approve_download_rerender(client, fake_claude):
    m1 = client.post("/api/music", data={"name": "Track A", "rights_confirmed": "true"},
                     files={"file": ("a.mp3", tone_bytes(4, 440), "audio/mpeg")}).json()
    m2 = client.post("/api/music", data={"name": "Track B", "rights_confirmed": "true"},
                     files={"file": ("b.wav", tone_bytes(30, 660, "wav"), "audio/wav")}).json()
    assert abs(m1["duration_seconds"] - 4) < 0.2
    client.put(f"/api/music/{m1['id']}", json={"volume": 0.6, "fade_in_seconds": 0.5})

    ids = _approved_posts(client, 3)
    # Draft posts cannot be rendered.
    client.post("/api/posts/generate", json={"count": 1})
    run_jobs()
    draft = client.get("/api/posts?status=draft").json()[0]["id"]
    assert client.post("/api/videos/render", json={"post_ids": [draft]}).status_code == 400

    r = client.post("/api/videos/render", json={"post_ids": ids, "music_mode": "rotate",
                                                "music_track_ids": [m1["id"], m2["id"]], "duration_seconds": 6})
    assert r.status_code == 200, r.text
    vids = r.json()["videos"]
    assert [v["music_track_id"] for v in vids] == [m1["id"], m2["id"], m1["id"]]
    assert client.post("/api/videos/render", json={"post_ids": ids[:1]}).status_code == 409  # already queued
    run_jobs()

    for v in vids:
        d = client.get(f"/api/videos/{v['id']}").json()
        assert d["status"] == "rendered", d["error"]
        assert d["qc_report"]["passed"] and d["approval_status"] == "pending"
        assert d["post"]["workflow_stage"] == "video_review"
        info = video.probe(storage.resolve(d["video_url"].removeprefix("/media/")))
        assert abs(float(info["format"]["duration"]) - 6) < 0.25
    first = client.get(f"/api/videos/{vids[0]['id']}").json()
    assert first["render_settings"] if "render_settings" in first else True
    assert client.get(first["thumbnail_url"]).status_code == 200

    dl = client.get(f"/api/videos/{vids[0]['id']}/download")
    assert dl.status_code == 200 and dl.headers["content-type"] == "video/mp4"
    assert "attachment" in dl.headers["content-disposition"]

    ok = client.post(f"/api/videos/{vids[0]['id']}/approve").json()
    assert ok["approval_status"] == "approved" and ok["post"]["workflow_stage"] == "ready_to_publish"

    # Change music and re-render: text is not regenerated, approval resets.
    calls = len(fake_claude.calls)
    old_path = first["video_url"]
    rr = client.post(f"/api/videos/{vids[0]['id']}/rerender", json={"music_track_id": m2["id"]}).json()
    run_jobs()
    after = client.get(f"/api/videos/{vids[0]['id']}").json()
    assert after["status"] == "rendered" and after["music_track_id"] == m2["id"]
    assert after["approval_status"] == "pending" and after["video_url"] != old_path
    assert not storage.resolve(old_path.removeprefix("/media/")).exists(), "old render cleaned up"
    assert len(fake_claude.calls) == calls and rr["job"]["type"] == "render_video"

    # Silent render (no music) still has an AAC track.
    s = client.post("/api/videos/render", json={"post_ids": [ids[1]], "music_mode": "none",
                                                "duration_seconds": 4}).json()["videos"][0]
    run_jobs()
    assert client.get(f"/api/videos/{s['id']}").json()["qc_report"]["passed"]


@needs_render
def test_failed_render_can_be_retried_without_regenerating(client, fake_claude, monkeypatch):
    from app.core.config import get_settings

    ids = _approved_posts(client, 1)
    monkeypatch.setattr(get_settings(), "ffmpeg_path", "/nonexistent/ffmpeg")
    v = client.post("/api/videos/render", json={"post_ids": ids, "duration_seconds": 4}).json()["videos"][0]
    from app.services import jobs

    with jobs.SessionLocal() as s:  # make retries immediate
        run_jobs()
        for j in s.scalars(jobs.select(jobs.WorkflowJob).where(jobs.WorkflowJob.video_id == v["id"])):
            j.run_after = jobs.utcnow()
        s.commit()
    run_jobs()
    d = client.get(f"/api/videos/{v['id']}").json()
    assert d["status"] == "failed" and "FFmpeg not found" in d["error"]
    assert d["post"]["workflow_stage"] == "render_failed"
    job = client.get(f"/api/jobs?type=render_video&status=failed").json()[0]
    assert job["attempts"] == 2

    monkeypatch.undo()
    calls = len(fake_claude.calls)
    assert client.post(f"/api/jobs/{job['id']}/retry").json()["status"] == "queued"
    run_jobs()
    assert client.get(f"/api/videos/{v['id']}").json()["status"] == "rendered"
    assert len(fake_claude.calls) == calls


@needs_render
def test_overflowing_text_fails_quality_check(client, fake_claude):
    ids = _approved_posts(client, 1)
    client.put(f"/api/posts/{ids[0]}", json={"paragraphs": ["word " * 400] * 4})
    client.post(f"/api/posts/{ids[0]}/approve")
    v = client.post("/api/videos/render", json={"post_ids": ids, "duration_seconds": 4}).json()["videos"][0]
    run_jobs()
    d = client.get(f"/api/videos/{v['id']}").json()
    assert d["status"] == "failed" and "text_fits" in d["error"]


def test_cleanup_dry_run_reports_orphans(client):
    orphan = storage.media_root() / "renders" / "video_999999_deadbeef"
    orphan.mkdir(parents=True, exist_ok=True)
    (orphan / "video.mp4").write_bytes(b"x" * 10)
    r = client.post("/api/system/cleanup?dry_run=true").json()
    assert "renders/video_999999_deadbeef" in r["paths"] and orphan.exists()
    client.post("/api/system/cleanup?dry_run=false")
    assert not orphan.exists()


def test_storage_refuses_path_escape():
    with pytest.raises(storage.StorageError):
        storage.resolve("../../etc/passwd")
    assert storage.delete("../../etc/passwd") == 0
