"""The LLM provider interface and the fallback chain."""

from __future__ import annotations

import logging
from typing import Protocol, runtime_checkable

log = logging.getLogger(__name__)


class LLMError(RuntimeError):
    """Raised when a provider (or every provider in a chain) fails."""


@runtime_checkable
class LLMProvider(Protocol):
    """Anything that can turn a system + user prompt into text."""

    #: Short identifier reported in API responses, e.g. ``"gemini:gemini-3.5-flash-lite"``.
    name: str

    async def generate(self, system: str, prompt: str, json_schema: dict | None = None) -> tuple[str, str]:
        """Return ``(text, detailed_name)``; raise :class:`LLMError` on failure.

        With ``json_schema`` the provider should use its structured-output mode
        so the text is a JSON document matching the schema.
        """
        ...

    async def status(self) -> dict:
        """Cheap readiness info for ``GET /health`` (must not spend quota)."""
        ...


class FallbackChain:
    """Tries each provider in order until one succeeds.

    Typical setup: Gemini (best world knowledge, free-tier quota) first, local
    Ollama second, so the RJ keeps talking when the quota runs out or the
    network is down.
    """

    def __init__(self, providers: list[LLMProvider]) -> None:
        self.providers = providers

    async def generate(self, system: str, prompt: str, json_schema: dict | None = None) -> tuple[str, str]:
        errors: list[str] = []
        for provider in self.providers:
            try:
                text, used = await provider.generate(system, prompt, json_schema)
                if text.strip():
                    return text, used
                errors.append(f"{provider.name}: empty response")
            except Exception as exc:  # noqa: BLE001 - any failure means "try the next one"
                log.warning("LLM provider %s failed: %s", provider.name, exc)
                errors.append(f"{provider.name}: {exc}")
        raise LLMError("All LLM providers failed - " + " | ".join(errors))

    async def status(self) -> list[dict]:
        return [await p.status() for p in self.providers]
