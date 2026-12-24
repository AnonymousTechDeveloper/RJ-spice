"""Local LLM through Ollama (https://ollama.com) - the offline / no-quota fallback.

VRAM note (RTX 3050 6 GB): Chatterbox Turbo already occupies ~2-3 GB, so use
a small model (``qwen3:4b``, ``llama3.2:3b``, ``gemma3:4b``). Ollama offloads
layers to CPU automatically if the GPU is full - slower, but it still works.
"""

from __future__ import annotations

import re

import httpx

from ..config import Settings
from .base import LLMError

_THINK_BLOCK = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)


class OllamaProvider:
    """Calls Ollama's ``/api/chat`` endpoint (non-streaming)."""

    def __init__(self, settings: Settings, client: httpx.AsyncClient) -> None:
        self.settings = settings
        self.client = client
        self.base = settings.ollama_url.rstrip("/")
        self.model = settings.ollama_model
        self.name = f"ollama:{self.model}"
        self._send_think_flag = True

    async def generate(self, system: str, prompt: str, json_schema: dict | None = None) -> tuple[str, str]:
        payload: dict = {
            "model": self.model,
            "stream": False,
            "keep_alive": self.settings.ollama_keep_alive,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": prompt},
            ],
            "options": {
                "temperature": self.settings.llm_temperature,
                "num_predict": self.settings.llm_max_output_tokens,
            },
        }
        if json_schema is not None:
            payload["format"] = json_schema  # Ollama structured outputs (JSON schema)
        if self._send_think_flag:
            # Disable "thinking" on reasoning models (qwen3, deepseek-r1...) for speed.
            payload["think"] = False

        # Fail fast if Ollama isn't running (connect), but allow slow generation (read).
        timeout = httpx.Timeout(self.settings.ollama_timeout_s, connect=5.0)
        try:
            resp = await self.client.post(f"{self.base}/api/chat", json=payload, timeout=timeout)
            if resp.status_code == 400 and "think" in resp.text.lower() and self._send_think_flag:
                # Older Ollama / non-thinking model rejected the flag: retry without it.
                self._send_think_flag = False
                payload.pop("think", None)
                resp = await self.client.post(f"{self.base}/api/chat", json=payload, timeout=timeout)
            resp.raise_for_status()
        except httpx.HTTPError as exc:
            raise LLMError(f"Ollama request failed: {exc!r}") from exc

        text = resp.json().get("message", {}).get("content", "")
        return _THINK_BLOCK.sub("", text).strip(), self.name

    async def status(self) -> dict:
        info = {"provider": "ollama", "model": self.model, "reachable": False, "model_pulled": False}
        try:
            resp = await self.client.get(f"{self.base}/api/tags", timeout=2)
            resp.raise_for_status()
            names = {m.get("name", "") for m in resp.json().get("models", [])}
            info["reachable"] = True
            info["model_pulled"] = self.model in names or f"{self.model}:latest" in names
        except httpx.HTTPError:
            pass
        return info
