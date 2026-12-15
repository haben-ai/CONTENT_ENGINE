"""Single gateway for every Claude call in the application.

- Uses the official Anthropic Python SDK; model/effort configured via env.
- Requests JSON via structured outputs (`output_config.format`) and then validates with
  Pydantic. Responses that fail validation are retried with the validation error fed back.
- Deterministic tasks can be cached in the `llm_cache` table so identical requests are
  never sent twice.
- Server-side refusal fallbacks are enabled by default (CLAUDE_FALLBACKS=default).
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
from typing import Any, TypeVar

import anthropic
from pydantic import BaseModel, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.models import LlmCacheEntry

log = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)

FALLBACK_BETA = "server-side-fallback-2026-07-01"


class ClaudeError(RuntimeError):
    """A Claude call failed in a way the user should see."""


class ClaudeNotConfigured(ClaudeError):
    pass


def image_block(data: bytes, media_type: str) -> dict[str, Any]:
    return {
        "type": "image",
        "source": {
            "type": "base64",
            "media_type": media_type,
            "data": base64.standard_b64encode(data).decode(),
        },
    }


def strict_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """Make every object in a JSON schema strict: all properties required, no extras."""
    schema = json.loads(json.dumps(schema))

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            if node.get("type") == "object" and "properties" in node:
                node["additionalProperties"] = False
                node["required"] = list(node["properties"].keys())
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    walk(schema)
    return schema


class ClaudeService:
    def __init__(self, client: Any | None = None, settings: Settings | None = None):
        self.settings = settings or get_settings()
        self._client = client

    @property
    def model(self) -> str:
        return self.settings.claude_model

    @property
    def client(self) -> Any:
        if self._client is None:
            auth = self.settings.claude_auth
            if auth is None:
                raise ClaudeNotConfigured(
                    "Claude is not connected. Run `ant auth login` (Claude Console sign-in) "
                    "or set ANTHROPIC_API_KEY in .env."
                )
            # With no key, the SDK uses the `ant auth login` profile on this machine.
            self._client = (anthropic.Anthropic(api_key=self.settings.anthropic_api_key)
                            if auth == "api_key" else anthropic.Anthropic())
        return self._client

    # ------------------------------------------------------------------ public API

    def structured(
        self,
        *,
        task: str,
        system: str,
        content: list[dict[str, Any]] | str,
        schema: dict[str, Any],
        output_model: type[T],
        db: Session | None = None,
        cache_key: dict[str, Any] | None = None,
        max_tokens: int | None = None,
    ) -> T:
        """Call Claude and return a validated `output_model` instance."""
        schema = strict_schema(schema)
        req_hash = None
        if db is not None and cache_key is not None:
            req_hash = self._hash(task, system, schema, cache_key)
            hit = db.scalar(select(LlmCacheEntry).where(LlmCacheEntry.request_hash == req_hash))
            if hit is not None:
                try:
                    log.info("Claude cache hit for task=%s", task)
                    return output_model.model_validate(hit.response)
                except ValidationError:
                    db.delete(hit)
                    db.flush()

        blocks = [{"type": "text", "text": content}] if isinstance(content, str) else list(content)
        attempts = 1 + max(0, self.settings.claude_validation_retries)
        last_error = ""
        for attempt in range(1, attempts + 1):
            extra = []
            if last_error:
                extra = [{
                    "type": "text",
                    "text": (
                        "Your previous answer was rejected by validation:\n"
                        f"{last_error}\nReturn a corrected answer that satisfies every rule."
                    ),
                }]
            text = self._call(system, blocks + extra, schema, max_tokens or self.settings.claude_max_tokens)
            try:
                data = json.loads(text)
                result = output_model.model_validate(data)
            except (json.JSONDecodeError, ValidationError) as exc:
                last_error = str(exc)[:2000]
                log.warning("Claude %s response invalid (attempt %d/%d): %s", task, attempt, attempts, last_error[:300])
                continue
            if req_hash is not None and db is not None:
                db.add(LlmCacheEntry(request_hash=req_hash, task=task, model=self.model,
                                     response=result.model_dump(mode="json")))
                db.flush()
            return result
        raise ClaudeError(f"Claude returned malformed output for '{task}' after {attempts} attempts: {last_error[:300]}")

    # ------------------------------------------------------------------ internals

    def _call(self, system: str, blocks: list[dict], schema: dict, max_tokens: int) -> str:
        params: dict[str, Any] = {
            "model": self.model,
            "max_tokens": max_tokens,
            # The system prompt is stable per task, so mark it cacheable.
            "system": [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
            "messages": [{"role": "user", "content": blocks}],
            "output_config": {
                "effort": self.settings.claude_effort,
                "format": {"type": "json_schema", "schema": schema},
            },
        }
        try:
            if self.settings.claude_fallbacks.lower() != "off":
                response = self.client.beta.messages.create(
                    betas=[FALLBACK_BETA], fallbacks=self.settings.claude_fallbacks, **params
                )
            else:
                response = self.client.messages.create(**params)
        except ClaudeError:
            raise
        except anthropic.AuthenticationError as exc:
            raise ClaudeError("Claude rejected the API key (check ANTHROPIC_API_KEY).") from exc
        except anthropic.PermissionDeniedError as exc:
            raise ClaudeError(f"Claude permission denied: {exc.message}") from exc
        except anthropic.NotFoundError as exc:
            raise ClaudeError(f"Claude model '{self.model}' not found (check CLAUDE_MODEL).") from exc
        except anthropic.RateLimitError as exc:
            raise ClaudeError("Claude rate limit reached after retries; try again shortly.") from exc
        except anthropic.BadRequestError as exc:
            raise ClaudeError(f"Claude rejected the request: {exc.message}") from exc
        except anthropic.APIStatusError as exc:
            raise ClaudeError(f"Claude API error {exc.status_code}: {exc.message}") from exc
        except anthropic.APIConnectionError as exc:
            raise ClaudeError("Could not reach the Claude API (network error).") from exc

        if response.stop_reason == "refusal":
            raise ClaudeError("Claude declined this request. Adjust the topic or wording and retry.")
        text = "".join(b.text for b in response.content if getattr(b, "type", None) == "text")
        if response.stop_reason == "max_tokens":
            # Truncated JSON will fail validation and be retried; log for visibility.
            log.warning("Claude response hit max_tokens (%s)", max_tokens)
        usage = getattr(response, "usage", None)
        if usage is not None:
            log.info(
                "Claude usage in=%s out=%s cache_read=%s",
                getattr(usage, "input_tokens", "?"),
                getattr(usage, "output_tokens", "?"),
                getattr(usage, "cache_read_input_tokens", "?"),
            )
        return text

    def _hash(self, task: str, system: str, schema: dict, key: dict) -> str:
        payload = json.dumps(
            {"task": task, "model": self.model, "system": system, "schema": schema, "key": key},
            sort_keys=True,
        )
        return hashlib.sha256(payload.encode()).hexdigest()


_default: ClaudeService | None = None


def get_claude() -> ClaudeService:
    global _default
    if _default is None:
        _default = ClaudeService()
    return _default


def set_claude(service: ClaudeService | None) -> None:
    """Override the shared service (used by tests)."""
    global _default
    _default = service
