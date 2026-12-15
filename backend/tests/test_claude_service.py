import json

import pytest

from app.services.claude import ClaudeError, ClaudeNotConfigured, ClaudeService, strict_schema
from app.services.content import CAPTION_SCHEMA, CaptionResult
from tests.conftest import FakeClaude


def test_strict_schema_marks_every_object():
    s = strict_schema({"type": "object", "properties": {
        "a": {"type": "string"},
        "b": {"type": "array", "items": {"type": "object", "properties": {"c": {"type": "number"}}}}}})
    assert s["additionalProperties"] is False and s["required"] == ["a", "b"]
    inner = s["properties"]["b"]["items"]
    assert inner["additionalProperties"] is False and inner["required"] == ["c"]


def test_request_shape_uses_configured_model_structured_output_and_fallbacks():
    fake = FakeClaude()
    svc = ClaudeService(client=fake)
    svc.structured(task="caption", system="captions and hashtags", content="Post", schema=CAPTION_SCHEMA,
                   output_model=CaptionResult)
    kw = fake.calls[0]
    assert kw["model"] == svc.settings.claude_model
    assert kw["output_config"]["format"]["type"] == "json_schema"
    assert kw["output_config"]["effort"] == svc.settings.claude_effort
    assert kw["fallbacks"] == "default" and kw["betas"] == ["server-side-fallback-2026-07-01"]
    assert kw["system"][0]["cache_control"] == {"type": "ephemeral"}


def test_malformed_response_is_retried_with_validation_feedback():
    fake = FakeClaude()
    fake.queue = ["{not json", {"facebook_caption": "", "hashtags": []},
                  {"facebook_caption": "Fine", "hashtags": ["#ok"]}]
    res = ClaudeService(client=fake).structured(task="caption", system="captions and hashtags", content="x",
                                                schema=CAPTION_SCHEMA, output_model=CaptionResult)
    assert res.facebook_caption == "Fine" and res.hashtags == ["ok"]
    assert len(fake.calls) == 3
    last_blocks = fake.calls[2]["messages"][0]["content"]
    assert "rejected by validation" in last_blocks[-1]["text"]


def test_gives_up_after_retries():
    fake = FakeClaude()
    fake.queue = ["bad", "bad", "bad"]
    with pytest.raises(ClaudeError, match="malformed"):
        ClaudeService(client=fake).structured(task="caption", system="s", content="x", schema=CAPTION_SCHEMA,
                                              output_model=CaptionResult)


def test_refusal_is_reported():
    fake = FakeClaude()
    fake.stop_reason = "refusal"
    with pytest.raises(ClaudeError, match="declined"):
        ClaudeService(client=fake).structured(task="caption", system="captions and hashtags", content="x",
                                              schema=CAPTION_SCHEMA, output_model=CaptionResult)


def test_identical_requests_are_served_from_cache(db):
    fake = FakeClaude()
    svc = ClaudeService(client=fake)
    args = dict(task="caption", system="captions and hashtags", content="same", schema=CAPTION_SCHEMA,
                output_model=CaptionResult, db=db, cache_key={"text": "same-text-" + json.dumps(1)})
    a = svc.structured(**args)
    b = svc.structured(**args)
    assert a == b and len(fake.calls) == 1


def test_missing_api_key_raises_clear_error():
    svc = ClaudeService()
    svc.settings = svc.settings.model_copy(update={"anthropic_api_key": None})
    with pytest.raises(ClaudeNotConfigured):
        _ = svc.client


def test_claude_sign_in_detected_without_key(tmp_path, monkeypatch):
    from app.core.config import Settings

    monkeypatch.setenv("ANTHROPIC_CONFIG_DIR", str(tmp_path))
    monkeypatch.delenv("ANTHROPIC_PROFILE", raising=False)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    s = Settings(anthropic_api_key=None)
    assert s.claude_auth is None and not s.claude_configured
    (tmp_path / "credentials").mkdir()
    (tmp_path / "credentials" / "default.json").write_text("{}")
    assert s.claude_auth == "sign_in" and s.claude_configured
    assert Settings(anthropic_api_key="k").claude_auth == "api_key"
