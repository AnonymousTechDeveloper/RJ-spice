"""Text-to-speech providers.

``build_tts(settings)`` returns the provider named by ``TTS_PROVIDER``:

* ``chatterbox`` - Resemble AI's Chatterbox, running locally (GPU if available);
* ``none`` - no server-side audio; the extension speaks the script with the
  browser's built-in ``speechSynthesis`` instead.
"""

from __future__ import annotations

from ..config import Settings
from .base import TTSProvider, write_wav
from .chatterbox import ChatterboxProvider

__all__ = ["TTSProvider", "build_tts", "write_wav"]


def build_tts(settings: Settings) -> TTSProvider | None:
    name = settings.tts_provider.lower().strip()
    if name in {"", "none", "browser", "off"}:
        return None
    if name == "chatterbox":
        return ChatterboxProvider(settings)
    raise ValueError(f"Unknown TTS_PROVIDER {settings.tts_provider!r} (known: chatterbox, none)")
