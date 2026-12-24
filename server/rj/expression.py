"""Dynamic voice expression: the LLM picks a *mood*, we turn it into TTS settings.

The LLM answers with JSON ``{"mood": "...", "script": "..."}`` (see
:func:`output_schema`). Each mood maps to settings for both Chatterbox variants:

* **Turbo** understands bracketed tags in the text (they are tokens in its
  tokenizer). *Style* tags such as ``[happy]``, ``[dramatic]``,
  ``[narration]`` or ``[whispering]`` are prepended to colour the whole line;
  *sound* tags such as ``[chuckle]`` or ``[sigh]`` may be placed inline by the
  LLM. Turbo ignores exaggeration/CFG, so temperature is the only numeric knob.
* **Standard** has no tags but supports ``exaggeration`` (emotion intensity)
  and ``cfg_weight`` (pacing; lower = slower and more deliberate, which
  balances out high exaggeration).

Tune the presets in :data:`MOODS`. Test them from the extension's settings
(Voice → mood preview) or with ``POST /tts {"text": ..., "mood": ...}``.
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass

from .config import Settings


@dataclass(frozen=True)
class Mood:
    name: str
    #: Shown to the LLM so it knows when to pick this mood.
    hint: str
    #: Turbo style tag prepended to the text (None = neutral delivery).
    turbo_tag: str | None
    #: Sampling temperature (both variants). Higher = livelier, less predictable.
    temperature: float
    #: Standard model: emotion intensity (0.25 calm … 0.5 neutral … 1.0+ intense).
    exaggeration: float
    #: Standard model: pacing/adherence (lower = slower; pair with high exaggeration).
    cfg_weight: float


MOODS: dict[str, Mood] = {m.name: m for m in [
    Mood("energetic", "big, hyped energy - party tracks, bangers, workout songs", "[happy]", 0.9, 0.85, 0.35),
    Mood("cheerful", "bright, smiling, friendly - feel-good pop, sunny tunes", "[happy]", 0.8, 0.65, 0.45),
    Mood("warm", "relaxed, friendly default radio voice", None, 0.75, 0.5, 0.5),
    Mood("chill", "laid-back and smooth - lo-fi, acoustic, late-night grooves", "[narration]", 0.7, 0.35, 0.55),
    Mood("dramatic", "epic, cinematic build-up - anthems, rock epics, big ballads", "[dramatic]", 0.8, 0.95, 0.3),
    Mood("nostalgic", "reflective, wistful - throwbacks and classics", "[narration]", 0.75, 0.4, 0.5),
    Mood("playful", "witty, teasing, tongue-in-cheek", None, 0.9, 0.7, 0.4),
    Mood("hushed", "soft and intimate, almost whispered - sad songs, very late at night", "[whispering]", 0.7, 0.3, 0.6),
]}
DEFAULT_MOOD = "warm"

#: Inline sound cues the LLM may use (Turbo only). Turbo also knows [cough],
#: [sniff], [groan], [shush] and more, but those rarely suit a radio host.
SOUND_TAGS: tuple[str, ...] = ("[chuckle]", "[laugh]", "[sigh]", "[gasp]", "[clear throat]")
#: Max sound cues kept per script (more sounds unnatural).
MAX_SOUND_TAGS = 2

_TAG = re.compile(r"\[[^\]\n]{1,24}\]")


def output_schema() -> dict:
    """JSON schema for the LLM's answer (used for Gemini/Ollama structured output)."""
    return {
        "type": "object",
        "properties": {
            "mood": {"type": "string", "enum": list(MOODS)},
            "script": {"type": "string"},
        },
        "required": ["mood", "script"],
    }


def parse_llm_output(text: str) -> tuple[str, str | None]:
    """Extract ``(script, mood)`` from the LLM answer.

    Tolerates code fences and stray text around the JSON; if no JSON can be
    found the whole answer is treated as the script (mood = None).
    """
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip(), flags=re.IGNORECASE)
    candidates = [cleaned]
    if (match := re.search(r"\{.*\}", cleaned, re.DOTALL)) is not None:
        candidates.append(match.group(0))
    for candidate in candidates:
        try:
            data = json.loads(candidate)
        except (json.JSONDecodeError, TypeError):
            continue
        if isinstance(data, dict) and isinstance(data.get("script"), str):
            mood = data.get("mood")
            return data["script"], (mood.lower().strip() if isinstance(mood, str) else None)
    return text, None


def normalize_mood(mood: str | None) -> str:
    return mood if mood in MOODS else DEFAULT_MOOD


def strip_tags(text: str) -> str:
    """Remove every bracketed tag (for display / the browser voice)."""
    text = re.sub(r"\s+([.,!?;:])", r"\1", _TAG.sub(" ", text))
    return re.sub(r"\s{2,}", " ", text).strip()


def tts_params(mood: str | None, variant: str | None, settings: Settings) -> dict:
    """TTS settings for a mood. ``mood=None`` = expression off (static .env values).

    Returns a dict with ``prefix`` (Turbo style tag or ""), ``temperature``,
    and for the standard model ``exaggeration``/``cfg_weight``.
    """
    if mood is None or mood not in MOODS:
        params = {"prefix": "", "temperature": settings.tts_temperature}
        if variant == "standard":
            params |= {"exaggeration": settings.tts_exaggeration, "cfg_weight": settings.tts_cfg_weight}
        return params
    m = MOODS[mood]
    if variant == "standard":
        return {"prefix": "", "temperature": m.temperature, "exaggeration": m.exaggeration, "cfg_weight": m.cfg_weight}
    return {"prefix": m.turbo_tag or "", "temperature": m.temperature}


def moods_for_api() -> list[dict]:
    return [{"name": m.name, "hint": m.hint} for m in MOODS.values()]


def mood_table() -> list[dict]:
    """Full presets (for docs/debugging)."""
    return [asdict(m) for m in MOODS.values()]
