"""Server configuration, loaded from environment variables and ``server/.env``.

Every field maps to an upper-case environment variable of the same name
(e.g. ``gemini_api_key`` -> ``GEMINI_API_KEY``). See ``.env.example`` for a
commented template and ``docs/setup-server.md`` for explanations.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

#: Directory containing ``pyproject.toml`` (``server/``). Relative paths in the
#: config are resolved against it so the server works from any working dir.
SERVER_ROOT = Path(__file__).resolve().parent.parent


def _split_csv(value: str) -> list[str]:
    """Split a comma-separated config value into a clean list."""
    return [part.strip() for part in value.split(",") if part.strip()]


class Settings(BaseSettings):
    """All tunable options for the companion server."""

    model_config = SettingsConfigDict(
        env_file=str(SERVER_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # ---- HTTP server -------------------------------------------------------
    host: str = "127.0.0.1"
    port: int = 8765
    #: Comma-separated CORS origins. The Spotify desktop client uses
    #: ``https://xpui.app.spotify.com``; "*" is fine because we bind to localhost.
    cors_origins: str = "*"
    log_level: str = "info"

    # ---- LLM ---------------------------------------------------------------
    #: Order in which LLM providers are tried. Known: ``gemini``, ``ollama``.
    llm_providers: str = "gemini,ollama"
    llm_temperature: float = 0.9
    llm_max_output_tokens: int = 400

    gemini_api_key: str = ""
    #: Gemini models tried in order; on a rate-limit (HTTP 429) the next one is
    #: used. Each model has its own free-tier quota, so listing several stretches it.
    gemini_models: str = "gemini-3.5-flash,gemini-3.5-flash-lite,gemini-3.1-flash-lite"
    gemini_timeout_s: float = 20.0

    ollama_url: str = "http://127.0.0.1:11434"
    ollama_model: str = "qwen3:4b"
    ollama_timeout_s: float = 90.0
    #: How long Ollama keeps the model in (V)RAM after a request.
    ollama_keep_alive: str = "5m"

    # ---- Grounding (fact lookup) ------------------------------------------
    grounding_enabled: bool = True
    grounding_timeout_s: float = 10.0
    #: Optional free key from https://www.last.fm/api/account/create
    lastfm_api_key: str = ""
    #: Optional contact (URL or e-mail) appended to the User-Agent sent to
    #: MusicBrainz/Wikipedia, as their API etiquette recommends. Left blank by default.
    http_contact: str = ""
    wikipedia_lang: str = "en"
    facts_cache_path: str = "data/facts_cache.json"
    facts_cache_ttl_days: int = 30

    # ---- RJ persona ----------------------------------------------------------
    rj_name: str = "Nova"
    station_name: str = "RJ Radio"
    #: Free-form extra persona instructions appended to the system prompt.
    rj_persona: str = ""
    rj_language: str = "English"
    #: Hard cap on the spoken script length (words). ~2.5 words ≈ 1 second.
    rj_max_words: int = 120

    # ---- TTS -----------------------------------------------------------------
    #: ``chatterbox`` (local GPU) or ``none`` (server returns text only; the
    #: extension then falls back to the browser's built-in speech synthesis).
    tts_provider: str = "chatterbox"
    #: ``turbo`` (350M, faster, recommended for 6 GB GPUs) or ``standard`` (500M, supports exaggeration/CFG).
    tts_model: str = "turbo"
    #: ``auto`` (CUDA if available), ``cuda`` or ``cpu``.
    tts_device: str = "auto"
    #: Folder with voice reference clips (each audio file = one selectable voice).
    voices_dir: str = "voices"
    #: Voice used when the extension doesn't pick one: "builtin" or a clip's file name without extension.
    tts_default_voice: str = "builtin"
    #: Max size of a voice clip uploaded through POST /voices.
    voice_upload_max_mb: int = 20
    #: Let the LLM pick a mood per talk-break and shape the voice with it (see rj/expression.py).
    #: The extension can override this per request.
    tts_expressive: bool = True
    #: Turbo only: allow the LLM to put sound cues like [chuckle] or [sigh] in the script.
    tts_sound_tags: bool = True
    #: Static settings used when expression is off.
    #: Emotion intensity (standard model only). 0.5 neutral, higher = more dramatic.
    tts_exaggeration: float = 0.5
    #: Classifier-free guidance weight (standard model only). Lower = slower, more deliberate pacing.
    tts_cfg_weight: float = 0.5
    tts_temperature: float = 0.8
    #: Long scripts are split into chunks of at most this many characters.
    tts_chunk_chars: int = 280

    audio_dir: str = "data/audio"
    #: Number of generated clips to keep on disk; older ones are deleted.
    audio_keep: int = 30

    # ---- Derived helpers -----------------------------------------------------
    @property
    def llm_provider_list(self) -> list[str]:
        return [p.lower() for p in _split_csv(self.llm_providers)]

    @property
    def gemini_model_list(self) -> list[str]:
        return _split_csv(self.gemini_models)

    @property
    def cors_origin_list(self) -> list[str]:
        return _split_csv(self.cors_origins) or ["*"]

    def resolve_path(self, value: str) -> Path:
        """Resolve a possibly-relative config path against ``server/``."""
        path = Path(value).expanduser()
        return path if path.is_absolute() else SERVER_ROOT / path

    @property
    def user_agent(self) -> str:
        return f"SpotifyRJ/0.1 ({self.http_contact})" if self.http_contact else "SpotifyRJ/0.1"


@lru_cache
def get_settings() -> Settings:
    """Return the process-wide settings singleton."""
    return Settings()
