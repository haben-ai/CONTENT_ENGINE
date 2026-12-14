from app.models import PageProfile, VideoTemplate
from app.services import templates
from tests.conftest import png_bytes


def test_settings_precedence_and_cleaning():
    t = VideoTemplate(kind="social_post", settings={"font_size": "64", "line_height": 1.5, "bogus": 1})
    p = PageProfile(page_name="P", username="@p", font_size=None, text_color="#EEEEEE", text_alignment="center")
    s = templates.resolve_settings(t, p, {"top_margin": 100})
    assert s["font_size"] == 64.0 and s["line_height"] == 1.5 and "bogus" not in s
    assert s["text_color"] == "#EEEEEE" and s["text_alignment"] == "center" and s["top_margin"] == 100
    assert s["background_color"] == "#000000"


def test_html_escapes_text_and_badge_requires_attestation():
    p = PageProfile(page_name="<b>Page</b>", username="@u", show_verified_badge=True, verified_attested_at=None,
                    video_width=1080, video_height=1920)
    html = templates.render_html(paragraphs=["<script>alert(1)</script>", "ok"], profile=p, template=None)
    assert "<script>alert(1)</script>" not in html and "&lt;script&gt;" in html
    assert 'aria-label="verified"' not in html


def test_profile_update_badge_and_avatar(client):
    r = client.put("/api/profile", json={"show_verified_badge": True})
    assert r.status_code == 400 and "verified" in r.json()["detail"]
    r = client.put("/api/profile", json={"show_verified_badge": True, "verified_attestation": True,
                                         "page_name": "Quiet Strength", "username": "@quietstrength"})
    assert r.status_code == 200 and r.json()["badge_will_render"] is True
    html = client.post("/api/preview", json={"paragraphs": ["Hello", "World"]}).text
    assert 'aria-label="verified"' in html and "Quiet Strength" in html
    r = client.put("/api/profile", json={"show_verified_badge": False})
    assert r.json()["badge_will_render"] is False

    assert client.put("/api/profile", json={"video_width": 1081}).status_code == 400
    assert client.put("/api/profile", json={"background_color": "black"}).status_code == 422

    r = client.post("/api/profile/avatar", files={"file": ("me.png", png_bytes(300, 200, (200, 0, 0)), "image/png")})
    assert r.status_code == 200 and r.json()["profile_image_url"].startswith("/media/profile/")
    assert "data:image/png;base64" in client.post("/api/preview", json={}).text


def test_template_crud_and_preview_overrides(client):
    t = client.post("/api/templates", json={"name": "Big", "settings": {"font_size": 80, "unknown": 1}}).json()
    assert t["settings"] == {"font_size": 80.0}
    html = client.post("/api/preview", json={"template_id": t["id"], "overrides": {"font_size": 90}}).text
    assert "const maxPx = Math.round(90.0 * scale)" in html
    assert client.post("/api/templates", json={"name": "x", "kind": "nope"}).status_code == 400
    assert client.delete(f"/api/templates/{t['id']}").status_code == 200
