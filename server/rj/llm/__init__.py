"""LLM providers that write the RJ's script.

``build_chain(settings, client)`` returns a :class:`FallbackChain` made of the
providers listed in ``LLM_PROVIDERS`` (default: Gemini, then Ollama).
"""

from __future__ import annotations

import httpx

from ..config import Settings
from .base import FallbackChain, LLMError, LLMProvider
from .gemini import GeminiProvider
from .ollama import OllamaProvider

__all__ = ["FallbackChain", "LLMError", "LLMProvider", "build_chain"]


def build_chain(settings: Settings, client: httpx.AsyncClient) -> FallbackChain:
    """Instantiate the configured providers, in order."""
    factories = {
        "gemini": lambda: GeminiProvider(settings),
        "ollama": lambda: OllamaProvider(settings, client),
    }
    providers: list[LLMProvider] = []
    for name in settings.llm_provider_list:
        if name not in factories:
            raise ValueError(f"Unknown LLM provider {name!r} in LLM_PROVIDERS (known: {', '.join(factories)})")
        providers.append(factories[name]())
    if not providers:
        raise ValueError("LLM_PROVIDERS is empty")
    return FallbackChain(providers)
