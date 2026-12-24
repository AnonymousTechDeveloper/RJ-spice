"""TTS provider interface and shared audio helpers."""

from __future__ import annotations

import re
import wave
from pathlib import Path
from typing import Protocol, runtime_checkable

import numpy as np


@runtime_checkable
class TTSProvider(Protocol):
    """A speech synthesizer.

    ``load()`` and ``synthesize()`` are **blocking** and are run in a single
    worker thread by the server (one GPU job at a time).
    """

    name: str

    def load(self) -> None:
        """Load model weights (slow; called once at startup in the background)."""
        ...

    #: "turbo" / "standard" for Chatterbox; decides which expression params apply.
    variant: str

    def prepare_voice(self, voice) -> None:
        """Pre-compute/validate a voice (raise ``ValueError`` if the clip is unusable)."""
        ...

    def synthesize(self, text: str, voice=None, params: dict | None = None) -> tuple[np.ndarray, int]:
        """Return ``(mono float32 samples in [-1, 1], sample_rate)``.

        ``voice`` is a :class:`rj.voices.Voice` (None = built-in); ``params``
        comes from :func:`rj.expression.tts_params`.
        """
        ...

    def status(self) -> dict:
        ...


def write_wav(path: Path, samples: np.ndarray, sample_rate: int) -> None:
    """Write mono float samples as a 16-bit PCM WAV (stdlib only)."""
    samples = np.asarray(samples, dtype=np.float32).reshape(-1)
    pcm = (np.clip(samples, -1.0, 1.0) * 32767).astype("<i2")
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(sample_rate)
        wav.writeframes(pcm.tobytes())


_SENTENCE = re.compile(r"(?<=[.!?…])\s+")


def chunk_text(text: str, max_chars: int) -> list[str]:
    """Split text into sentence-aligned chunks of at most ``max_chars``.

    TTS models degrade (or truncate) on long inputs; short chunks keep the
    prosody stable. A single over-long sentence is split on commas, then words.
    """
    chunks: list[str] = []
    current = ""
    for sentence in _SENTENCE.split(text.strip()):
        pieces = [sentence]
        if len(sentence) > max_chars:
            pieces = _split_long(sentence, max_chars)
        for piece in pieces:
            if current and len(current) + 1 + len(piece) > max_chars:
                chunks.append(current)
                current = piece
            else:
                current = f"{current} {piece}".strip()
    if current:
        chunks.append(current)
    return chunks


def _split_long(sentence: str, max_chars: int) -> list[str]:
    parts: list[str] = []
    current = ""
    for word in sentence.split():
        if current and len(current) + 1 + len(word) > max_chars:
            parts.append(current)
            current = word
        else:
            current = f"{current} {word}".strip()
    if current:
        parts.append(current)
    return parts


def silence(seconds: float, sample_rate: int) -> np.ndarray:
    return np.zeros(int(seconds * sample_rate), dtype=np.float32)
