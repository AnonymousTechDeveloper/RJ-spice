"""The voice library: Chatterbox's built-in voice plus reference clips in ``voices/``.

Chatterbox clones a voice from a short reference recording, so a "voice" is
just an audio file. Every ``.wav/.mp3/.flac/.ogg`` in ``VOICES_DIR`` becomes a
selectable voice whose id is its file name without extension. Clips can also
be uploaded through ``POST /voices`` (the extension's *Upload voice…* button).

Good reference clips: 7-15 s, one speaker, no music/noise, natural pace.
Chatterbox Turbo requires **more than 5 seconds**. Only use voices you have
the right to use (your own, or e.g. public-domain LibriVox recordings).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

BUILTIN = "builtin"
AUDIO_EXTENSIONS = (".wav", ".mp3", ".flac", ".ogg")
_ID = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")


@dataclass(frozen=True)
class Voice:
    id: str
    name: str
    path: Path | None  # None = Chatterbox's built-in voice

    @property
    def cache_key(self) -> str:
        """Changes when the file is replaced, so cached conditioning is refreshed."""
        if self.path is None:
            return BUILTIN
        try:
            return f"{self.id}:{self.path.stat().st_mtime_ns}"
        except OSError:
            return self.id

    def to_api(self) -> dict:
        return {"id": self.id, "name": self.name, "builtin": self.path is None}


def slugify(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:48]
    return slug or "voice"


def _display_name(stem: str) -> str:
    return re.sub(r"[-_]+", " ", stem).strip().title()


class VoiceLibrary:
    """Lists, resolves and stores voices."""

    def __init__(self, directory: Path, default: str = BUILTIN) -> None:
        self.directory = directory
        self.directory.mkdir(parents=True, exist_ok=True)
        self.default = default or BUILTIN

    def all(self) -> list[Voice]:
        voices = [Voice(BUILTIN, "Built-in (Chatterbox default)", None)]
        for path in sorted(self.directory.iterdir(), key=lambda p: p.name.lower()):
            if path.is_file() and path.suffix.lower() in AUDIO_EXTENSIONS and _ID.match(path.stem.lower()):
                voices.append(Voice(path.stem.lower(), _display_name(path.stem), path))
        return voices

    def get(self, voice_id: str) -> Voice | None:
        voice_id = voice_id.lower().strip()
        return next((v for v in self.all() if v.id == voice_id), None)

    def resolve(self, requested: str | None) -> Voice:
        """The requested voice, else the configured default, else built-in."""
        for candidate in (requested, self.default):
            if candidate and (voice := self.get(candidate)) is not None:
                return voice
        return self.all()[0]

    def save(self, name: str, filename: str, data: bytes) -> Voice:
        """Store an uploaded clip under a unique id derived from ``name``."""
        ext = Path(filename).suffix.lower()
        if ext not in AUDIO_EXTENSIONS:
            raise ValueError(f"Unsupported file type {ext or '(none)'}; use one of {', '.join(AUDIO_EXTENSIONS)}")
        base = slugify(name or Path(filename).stem)
        if base == BUILTIN:
            base = "custom-builtin"
        voice_id, n = base, 2
        while self.get(voice_id) is not None:
            voice_id, n = f"{base}-{n}", n + 1
        path = self.directory / f"{voice_id}{ext}"
        path.write_bytes(data)
        return Voice(voice_id, _display_name(voice_id), path)

    def delete(self, voice: Voice) -> None:
        if voice.path is not None:
            voice.path.unlink(missing_ok=True)
