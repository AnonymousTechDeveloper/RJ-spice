"""Pydantic schemas for the HTTP API (see ``docs/api.md``)."""

from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, Field


class Track(BaseModel):
    """A track as seen by the Spotify client."""

    uri: str = Field(description="Spotify URI, e.g. spotify:track:4uLU6hMCjMI75M1A2tKUQC")
    name: str
    artists: list[str] = Field(default_factory=list)
    album: str | None = None
    release_date: str | None = None
    duration_ms: int | None = None


class PlaybackContext(BaseModel):
    """Where playback is coming from (playlist, album, artist, radio ...)."""

    type: str | None = Field(default=None, description="playlist | album | artist | collection | station | show | unknown")
    uri: str | None = None
    name: str | None = Field(default=None, description="Human readable name, e.g. the playlist title")
    description: str | None = None


class SegmentStyle(str, Enum):
    """The kind of talk-break the RJ should do."""

    mood = "mood"  #: set the vibe / transition feeling, no facts needed
    fact = "fact"  #: share a grounded fact about the upcoming song or artist
    context = "context"  #: talk about the playlist/album currently playing
    intro = "intro"  #: classic "that was X, up next Y" back-announce + intro
    outro = "outro"  #: nothing is queued next - sign-off


class TalkOverWindows(BaseModel):
    """Time available for talking over music (talk-over mode), measured by the extension."""

    outro_ms: int = Field(ge=0, le=60_000, description="Talk-over window at the end of the ending song")
    intro_ms: int = Field(ge=0, le=60_000, description="Time from the next song's start until its vocals begin")


class SegmentRequest(BaseModel):
    """Body of ``POST /segment``."""

    current: Track | None = Field(default=None, description="The song that is ending")
    upcoming: list[Track] = Field(default_factory=list, max_length=5, description="Next songs; upcoming[0] plays right after the RJ")
    context: PlaybackContext | None = None
    style: SegmentStyle | None = Field(default=None, description="Force a style; omitted = server picks")
    local_time: str | None = Field(default=None, description="Listener's local time, e.g. 'Tuesday 21:40'")
    synthesize: bool = Field(default=True, description="False = return the script only (no TTS)")
    voice: str | None = Field(default=None, description="Voice id from GET /voices; omitted = server default")
    expressive: bool | None = Field(default=None, description="Mood-driven voice expression; omitted = TTS_EXPRESSIVE")
    talkover: TalkOverWindows | None = Field(
        default=None, description="Talk-over mode: write two parts sized to these windows (see docs/talk-over.md)")


class SegmentPart(BaseModel):
    """One separately voiced piece of a talk-over break."""

    name: str = Field(description="outro (over the ending song) | intro (over the next song's intro)")
    script: str
    tts_text: str
    word_budget: int
    audio_url: str | None
    duration_ms: int | None


class SegmentResponse(BaseModel):
    """Response of ``POST /segment``."""

    id: str
    script: str = Field(description="What the RJ says, without voice tags (for display / browser speech)")
    tts_text: str = Field(description="Exact text sent to the TTS, including any sound cues like [chuckle]")
    style: SegmentStyle
    mood: str = Field(description="Mood the LLM chose (drives voice expression when enabled)")
    voice: str = Field(description="Voice id used")
    tts_params: dict = Field(default_factory=dict, description="Expression settings applied to the TTS")
    audio_url: str | None = Field(description="Absolute URL of the WAV, or null if TTS is disabled/failed")
    llm_provider: str
    tts_provider: str | None
    facts_used: list[str]
    timings_ms: dict[str, int]
    parts: list[SegmentPart] | None = Field(
        default=None, description="Talk-over mode only: the outro and intro parts, each with its own clip")


class SpeakRequest(BaseModel):
    """Body of ``POST /tts`` (synthesize arbitrary text; used by the voice Preview button)."""

    text: str = Field(min_length=1, max_length=1000, description="May contain Turbo tags like [chuckle]")
    voice: str | None = Field(default=None, description="Voice id; omitted = server default")
    mood: str | None = Field(default=None, description="Apply a mood preset (see GET /voices); omitted = neutral")


class SpeakResponse(BaseModel):
    id: str
    audio_url: str
    duration_ms: int


class VoiceInfo(BaseModel):
    id: str
    name: str
    builtin: bool


class MoodInfo(BaseModel):
    name: str
    hint: str


class VoicesResponse(BaseModel):
    """Response of ``GET /voices``."""

    default: str
    voices: list[VoiceInfo]
    moods: list[MoodInfo]
    tts_model: str | None = Field(description="turbo | standard | null (TTS off)")
    expressive_default: bool
    sound_tags: list[str] = Field(description="Inline cues the RJ may use (Turbo only)")
