"""Google Gemini via the official ``google-genai`` SDK (free tier).

Get a key at https://aistudio.google.com/apikey. Free-tier limits are per
project and per model, and change over time - check your live limits at
https://ai.google.dev/gemini-api/docs/rate-limits. Which models a key may use
also changes (older models get closed to new users); list them with
``uv run python scripts/list_gemini_models.py``.

Model strategy: ``GEMINI_MODELS`` is a list tried in order. A model that is
rate limited (HTTP 429) or overloaded (HTTP 503 "high demand") is put on a
cooldown and the next one is tried, so several models' free quotas are used
before the chain falls back to Ollama.

Thinking: a 3-sentence radio link doesn't need "thinking" - it only adds
latency and eats the output budget. Gemini 2.x turns it off with
``thinking_budget=0``; Gemini 3+ models reject that (HTTP 400) and use
``thinking_level="minimal"`` instead. If a model rejects whichever setting we
send, we retry once without any thinking config and remember that.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time

from ..config import Settings
from .base import LLMError

log = logging.getLogger(__name__)

#: Cooldown after a per-minute rate limit (429).
MINUTE_COOLDOWN_S = 65
#: Cooldown after a per-day quota is exhausted (quota resets at midnight Pacific).
DAY_COOLDOWN_S = 60 * 60
#: Cooldown after "model overloaded / high demand" (503). It doubles with each
#: consecutive 503 from the same model (30 s, 1 min, 2 min ... capped) and resets
#: on success - a model that is overloaded for hours stops costing ~6 s per segment.
OVERLOAD_COOLDOWN_S = 30
OVERLOAD_COOLDOWN_MAX_S = 15 * 60

_GEN2 = re.compile(r"^gemini-2(\.|-)")


def thinking_kwargs(model: str) -> dict:
    """The 'thinking as low as possible' setting appropriate for ``model``."""
    from google.genai import types

    if _GEN2.match(model):
        return {"thinking_config": types.ThinkingConfig(thinking_budget=0)}
    return {"thinking_config": types.ThinkingConfig(thinking_level="minimal")}


class GeminiProvider:
    """Calls Gemini models in order, skipping ones that are rate-limited or overloaded."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.models = settings.gemini_model_list
        self.name = "gemini"
        self._cooldown_until: dict[str, float] = {}
        self._overload_strikes: dict[str, int] = {}
        # Models that rejected our thinking config: call them without one.
        self._no_thinking_cfg: set[str] = set()
        self._client = None
        if settings.gemini_api_key:
            from google import genai  # imported lazily so the server starts without it configured

            self._client = genai.Client(api_key=settings.gemini_api_key)

    def _config(self, system: str, model: str, json_schema: dict | None = None):
        from google.genai import types

        kwargs: dict = dict(
            system_instruction=system,
            temperature=self.settings.llm_temperature,
            max_output_tokens=self.settings.llm_max_output_tokens,
        )
        if json_schema is not None:
            kwargs.update(response_mime_type="application/json", response_json_schema=json_schema)
        if model not in self._no_thinking_cfg:
            kwargs.update(thinking_kwargs(model))
        return types.GenerateContentConfig(**kwargs)

    def _cool_down(self, model: str, seconds: float, why: str) -> None:
        self._cooldown_until[model] = time.time() + seconds
        log.warning("Gemini %s %s - skipping it for %ds", model, why, seconds)

    async def generate(self, system: str, prompt: str, json_schema: dict | None = None) -> tuple[str, str]:
        if self._client is None:
            raise LLMError("GEMINI_API_KEY is not set")
        from google.genai import errors

        now = time.time()
        available = [m for m in self.models if self._cooldown_until.get(m, 0) <= now]
        if not available:
            raise LLMError("all Gemini models are rate-limited or overloaded (cooling down)")

        failures: list[str] = []
        for model in available:
            for _attempt in range(2):  # 2nd attempt only after dropping a rejected thinking config
                try:
                    resp = await asyncio.wait_for(
                        self._client.aio.models.generate_content(
                            model=model, contents=prompt, config=self._config(system, model, json_schema)),
                        timeout=self.settings.gemini_timeout_s,
                    )
                    text = (resp.text or "").strip()
                    if not text:
                        raise LLMError(f"no text (finish reason: {_finish_reason(resp)})")
                    self._overload_strikes.pop(model, None)
                    return text, f"gemini:{model}"
                except errors.ClientError as exc:
                    if exc.code == 429:
                        per_day = "day" in str(exc).lower()
                        self._cool_down(model, DAY_COOLDOWN_S if per_day else MINUTE_COOLDOWN_S,
                                        "hit its daily quota" if per_day else "is rate-limited")
                    elif exc.code == 400 and model not in self._no_thinking_cfg:
                        # Most likely the thinking setting isn't supported by this model.
                        log.info("Gemini %s rejected the request (400); retrying without thinking config", model)
                        self._no_thinking_cfg.add(model)
                        continue
                    elif exc.code == 404:
                        self._cool_down(model, DAY_COOLDOWN_S, "is not available to this key (404)")
                    failures.append(f"{model}: {exc.code} {_short(exc)}")
                    break
                except errors.ServerError as exc:
                    if exc.code == 503:
                        strikes = self._overload_strikes.get(model, 0) + 1
                        self._overload_strikes[model] = strikes
                        wait = min(OVERLOAD_COOLDOWN_S * 2 ** (strikes - 1), OVERLOAD_COOLDOWN_MAX_S)
                        self._cool_down(model, wait, f"is overloaded (503, {strikes}x in a row)")
                    failures.append(f"{model}: {exc.code} {_short(exc)}")
                    break
                except (errors.APIError, asyncio.TimeoutError, LLMError) as exc:
                    failures.append(f"{model}: {type(exc).__name__} {_short(exc)}")
                    break
        raise LLMError("Gemini failed - " + "; ".join(failures))

    async def status(self) -> dict:
        now = time.time()
        return {
            "provider": "gemini",
            "configured": self._client is not None,
            "models": [
                {"model": m, "cooling_down_s": max(0, int(self._cooldown_until.get(m, 0) - now))}
                for m in self.models
            ],
        }


def _short(exc: Exception) -> str:
    """First line of an SDK error, without the huge JSON payload."""
    message = getattr(exc, "message", None) or str(exc)
    return str(message).split("\n")[0][:160]


def _finish_reason(resp) -> str:
    try:
        return str(resp.candidates[0].finish_reason)
    except (AttributeError, IndexError, TypeError):
        return "unknown"
