"""Chatterbox TTS by Resemble AI (MIT license) - https://github.com/resemble-ai/chatterbox

Two variants are supported via ``TTS_MODEL``:

* ``turbo``    - ``ChatterboxTurboTTS`` (~350M params). Faster, lower VRAM.
  Recommended for a 6 GB laptop GPU. Understands bracketed tags in the text:
  style tags (``[happy]``, ``[dramatic]``, ``[narration]``, ``[whispering]`` …)
  and sound cues (``[chuckle]``, ``[laugh]``, ``[sigh]`` …). Ignores
  exaggeration/CFG.
* ``standard`` - ``ChatterboxTTS`` (~500M params). No tags, but supports
  ``exaggeration`` (emotion) and ``cfg_weight`` (pacing).

**Voices.** Both ship with a built-in voice and can clone any voice from a
short reference clip (see :mod:`rj.voices`). Turning a clip into "voice
conditioning" takes a moment, so the result is cached per voice and swapped
into the model before each generation.

**Expression.** :func:`rj.expression.tts_params` turns the LLM's mood into
``params`` (a style-tag ``prefix`` for Turbo, or exaggeration/CFG for
standard, plus temperature) that :meth:`ChatterboxProvider.synthesize` applies.

Model weights download from Hugging Face on first start (~4 GB for Turbo,
cached in ``%USERPROFILE%\\.cache\\huggingface``).

Note: Chatterbox embeds an inaudible "Perth" watermark in generated audio.
"""

from __future__ import annotations

import logging
import os
import time

import numpy as np

from ..config import Settings
from ..voices import BUILTIN, Voice
from .base import chunk_text, silence

log = logging.getLogger(__name__)


class ChatterboxProvider:
    """Wraps Chatterbox (standard or turbo) behind the :class:`TTSProvider` API."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.variant = settings.tts_model.lower().strip()
        if self.variant not in {"turbo", "standard"}:
            raise ValueError(f"TTS_MODEL must be 'turbo' or 'standard', got {settings.tts_model!r}")
        self.name = f"chatterbox-{self.variant}"
        self.model = None
        self.device: str | None = None
        self.sample_rate: int | None = None
        self.load_seconds: float | None = None
        #: Voice cache: Voice.cache_key -> chatterbox Conditionals.
        self._conds: dict[str, object] = {}
        self.last_voice: str = BUILTIN

    # -- loading -----------------------------------------------------------
    def _pick_device(self) -> str:
        import torch

        wanted = self.settings.tts_device.lower()
        if wanted == "auto":
            return "cuda" if torch.cuda.is_available() else "cpu"
        if wanted == "cuda" and not torch.cuda.is_available():
            log.warning("TTS_DEVICE=cuda but CUDA is not available (CPU-only torch build?) - using CPU")
            return "cpu"
        return wanted

    def _load_on(self, device: str):
        # Windows without Developer Mode can't create symlinks; the HF cache still works
        # (it just copies files), so silence the long warning about it.
        os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
        if self.variant == "turbo":
            from chatterbox.tts_turbo import ChatterboxTurboTTS

            return ChatterboxTurboTTS.from_pretrained(device=device)
        from chatterbox.tts import ChatterboxTTS

        return ChatterboxTTS.from_pretrained(device=device)

    def load(self) -> None:
        """Load weights (downloads them on first run), falling back to CPU on GPU errors."""
        import torch

        start = time.perf_counter()
        device = self._pick_device()
        try:
            self.model = self._load_on(device)
        except (torch.cuda.OutOfMemoryError, RuntimeError) as exc:
            if device == "cpu":
                raise
            log.warning("Loading Chatterbox on %s failed (%s); falling back to CPU", device, exc)
            torch.cuda.empty_cache()
            device = "cpu"
            self.model = self._load_on(device)
        self.device = device
        self.sample_rate = int(self.model.sr)
        self._conds[BUILTIN] = self.model.conds  # the built-in voice shipped with the model

        self.load_seconds = time.perf_counter() - start
        log.info("Chatterbox %s loaded on %s in %.1fs", self.variant, device, self.load_seconds)
        # Warm-up: the first generation compiles kernels and is much slower.
        self.synthesize("Warming up.")

    # -- voices ------------------------------------------------------------
    def prepare_voice(self, voice: Voice) -> None:
        """Compute (and cache) the conditioning for a reference clip.

        Raises ``ValueError`` with a readable message if the clip is unusable
        (e.g. shorter than 5 s, which Turbo rejects).
        """
        if voice.path is None or voice.cache_key in self._conds:
            return
        if self.model is None:
            raise RuntimeError("Chatterbox model is not loaded yet")
        kwargs = {} if self.variant == "turbo" else {"exaggeration": self.settings.tts_exaggeration}
        start = time.perf_counter()
        try:
            self.model.prepare_conditionals(str(voice.path), **kwargs)
        except AssertionError as exc:  # Chatterbox validates clips with asserts
            raise ValueError(f"Voice clip rejected: {exc}") from exc
        except Exception as exc:  # noqa: BLE001 - unreadable/corrupt audio etc.
            raise ValueError(f"Could not read voice clip {voice.path.name}: {exc}") from exc
        self._conds[voice.cache_key] = self.model.conds
        log.info("Prepared voice %r in %.1fs", voice.id, time.perf_counter() - start)

    def _use_voice(self, voice: Voice | None) -> None:
        if voice is None or voice.path is None:
            self.model.conds = self._conds[BUILTIN]
            self.last_voice = BUILTIN
            return
        self.prepare_voice(voice)
        self.model.conds = self._conds[voice.cache_key]
        self.last_voice = voice.id

    # -- synthesis -----------------------------------------------------------
    def _generate(self, text: str, params: dict) -> np.ndarray:
        import torch

        kwargs = {"temperature": params.get("temperature", self.settings.tts_temperature)}
        if self.variant == "standard":
            kwargs["exaggeration"] = params.get("exaggeration", self.settings.tts_exaggeration)
            kwargs["cfg_weight"] = params.get("cfg_weight", self.settings.tts_cfg_weight)
        with torch.inference_mode():
            wav = self.model.generate(text, **kwargs)
        return wav.squeeze(0).detach().cpu().numpy().astype(np.float32)

    def synthesize(self, text: str, voice: Voice | None = None, params: dict | None = None) -> tuple[np.ndarray, int]:
        """Speak ``text`` with ``voice`` and expression ``params``.

        For Turbo, ``params["prefix"]`` (a style tag such as ``[dramatic]``) is
        prepended to every chunk so the whole line keeps the same colour.
        """
        if self.model is None:
            raise RuntimeError("Chatterbox model is not loaded yet")
        params = params or {}
        self._use_voice(voice)
        prefix = params.get("prefix", "") if self.variant == "turbo" else ""
        parts: list[np.ndarray] = []
        for i, chunk in enumerate(chunk_text(text, self.settings.tts_chunk_chars)):
            if i:
                parts.append(silence(0.18, self.sample_rate))  # natural breath between chunks
            parts.append(self._generate(f"{prefix} {chunk}".strip(), params))
        audio = np.concatenate(parts) if parts else silence(0.1, self.sample_rate)
        return audio, self.sample_rate

    def status(self) -> dict:
        info: dict = {"provider": self.name, "model": self.variant, "device": self.device,
                      "last_voice": self.last_voice, "voices_cached": len(self._conds),
                      "load_seconds": round(self.load_seconds, 1) if self.load_seconds else None}
        if self.device == "cuda":
            import torch

            info["vram_allocated_mb"] = int(torch.cuda.memory_allocated() / 2**20)
        return info
