# Changelog

All notable changes to this project. Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased] - branch `feature/talk-over`

### Added
- **Talk-over mode** (radio style, the new default break style). The music ducks, the RJ talks over the end of the song (part 1), there's a short gap, then the next song starts ducked and the RJ introduces it over the instrumental intro (part 2), ending when the vocals come in. Then the volume fades back up. See `docs/talk-over.md`.
  - Vocal timing from Spotify's synced lyrics (fallback: audio-analysis sections, then defaults) → outro/intro windows (`timing.ts`, `timingSources.ts`).
  - Timeline planner (`talkover.ts`) that aligns part 1 with the ending song's end and part 2 with the next song's vocals, spilling into the gap when a part is too long.
  - Server: `talkover: {outro_ms, intro_ms}` on `/segment` → word budgets (2.3 words/s), LLM JSON `{mood, outro, intro}`, each part capped and voiced separately → `parts[]` with real durations. Falls back to a single clip.
  - Settings: break style, music volume while talking, fade, gap, max/unknown outro and intro.
- **Background-proof timing.** Break triggers and the whole talk-over timeline run on the Web Audio clock (`clock.ts`), which Chromium doesn't throttle when Spotify is minimized. The pause-mode trigger uses it too.
- Tests: 9 new extension tests (timing, windows, planner) and 6 server tests (budgets, two-part segments, caps, outro-only, fallback).

### Changed
- **Renamed the project from SpotifyRJ to RJ-spice.**
  - Extension file `rj-spice.js` (was `spotify-rj.js`); profile menu entry and settings popup "RJ-spice"; console prefix `[RJ-spice]`; DevTools handle `window.RJSpice` (was `window.SpotifyRJ`); settings key `rj-spice:settings`.
  - npm package `rj-spice`, Python project `rj-spice-server`, server User-Agent `RJ-spice/0.1`.
  - Upgrading: `npm run install-extension` removes and unregisters the old `spotify-rj.js`. Saved settings are read from the old key until you save again. See `docs/setup-extension.md`.

## [0.2.0] - 2026-12-23

### Added
- **Voice selection.** Any audio clip in `server/voices/` is a selectable voice (Chatterbox voice cloning), next to the built-in one.
  - Server: `GET /voices`, `POST /voices` (upload, validated by the TTS model), `DELETE /voices/{id}`, and a `voice` field on `/segment` and `/tts`. Voice conditioning is cached per clip, so switching voices is free after first use.
  - Extension: a Voice section in Settings with a voice picker, mood preview, upload and delete.
  - Config: `VOICES_DIR`, `TTS_DEFAULT_VOICE`, `VOICE_UPLOAD_MAX_MB`. This replaces `TTS_VOICE_PROMPT`.
- **Dynamic expression.** The LLM returns JSON `{mood, script}` through Gemini/Ollama structured output, and the mood (energetic, cheerful, warm, chill, dramatic, nostalgic, playful, hushed) shapes the voice:
  - Turbo: a style tag (`[happy]`, `[dramatic]`, `[narration]`, `[whispering]`), mood temperature, and optional inline sound cues (`[chuckle]`, `[laugh]`, `[sigh]`, `[gasp]`, `[clear throat]`; at most 2 kept). The tags were verified in Turbo's tokenizer.
  - Standard: per-mood `exaggeration` and `cfg_weight`.
  - `TTS_EXPRESSIVE` and `TTS_SOUND_TAGS` config; an *Expressive voice* toggle in the extension (per-request `expressive`).
  - `/segment` returns `mood`, `voice`, `tts_text` (with cues) and `tts_params`; `script` is now tag-free. The notification shows a mood emoji.
- Gemini: the overload (503) cooldown doubles with consecutive failures (30 s → 15 min max) and resets on success, so a model that is overloaded all evening stops adding ~6 s to every segment.
- `docs/voices-and-expression.md`; tests for moods, cue handling, voice upload/list/delete and the 503 backoff (33 server tests).

### Changed
- `python-multipart` added (voice uploads). Run `uv sync --extra tts` after updating.
- The extension's *Test voice* button became *Preview* (selected voice + mood).

## [0.1.2] - 2026-12-23

### Fixed
- Chatterbox failed to load on a fresh Windows install with `TypeError: 'NoneType' object is not callable` (`perth.PerthImplicitWatermarker`). The cause: `resemble-perth` 1.0.1 imports `pkg_resources`, which was removed in setuptools 81. The `tts` extra now pins `setuptools<81`.
- Silenced the Hugging Face "symlinks not supported" warning on Windows (harmless; the cache falls back to copying).

## [0.1.1] - 2026-12-23

### Changed
- Default `GEMINI_MODELS` is now `gemini-3.5-flash,gemini-3.5-flash-lite,gemini-3.1-flash-lite`. `gemini-2.5-*` returns 404 "no longer available to new users" for new keys.
- The Gemini provider uses `thinking_level="minimal"` for Gemini 3+ models (they reject `thinking_budget=0` with HTTP 400) and keeps `thinking_budget=0` for 2.x. Any 400 now triggers one retry without a thinking setting.
- 503 "high demand" puts a model on a 30 s cooldown and 404 on a 1 h cooldown, so the next model is used instead of failing the request. Error messages are shortened to one line per model.

### Added
- `server/scripts/list_gemini_models.py [--probe]` lists, and optionally probes, the models your key can use.
- First end-to-end run against the real Gemini API with live grounding: ~6 s per segment (without TTS) and correct grounded facts.

## [0.1.0] - 2026-12-23

First working version: pause, talk, play.

### Added
- **Spicetify extension** (`extension/`)
  - RJ controller state machine (`idle → prefetching → ready → speaking`, plus `holding` when generation is slower than the song).
  - Reads the current track, up to 5 upcoming tracks (`Player.data.nextItems`, falling back to `Queue.nextTracks`) and the playback context (playlist name/description via `PlaylistAPI`, album, artist, Liked Songs).
  - Generates segments while the song plays. Pauses about 1.2 s before the end, plays the RJ clip through Web Audio, then calls `next()` and `play()`.
  - Handles skips, queue changes (regenerate or discard), and the user pressing play during a break.
  - Browser `speechSynthesis` fallback when the server sends text only.
  - Profile sub-menu (*Enabled*, *Talk after this song*, *Settings…*) and a settings popup with *Test connection* and *Test voice*.
  - esbuild build plus a deploy script that works from Windows and WSL.
  - Unit tests for the decision logic and the track converters (`npm test`).
- **Companion server** (`server/`)
  - FastAPI app: `POST /segment`, `POST /tts`, `GET /audio/{id}.wav`, `GET /health`.
  - Fact grounding: MusicBrainz (original single release date), Wikipedia (song and artist lead paragraphs), optional Last.fm. Per-source timeouts, a 429 cooldown, and a 30-day JSON cache that skips results with failed sources.
  - LLM fallback chain: several Gemini free-tier models with per-model rate-limit cooldowns, then local Ollama (thinking disabled, fast connect timeout).
  - Prompting: RJ persona, five segment styles with a no-repeat picker, a strict "facts only from the FACTS block" rule, and an output cleaner (markdown, emojis, stage directions, speaker labels, word cap).
  - Chatterbox TTS (Turbo or standard): background model loading, CPU fallback, optional voice cloning, sentence chunking, single GPU worker thread.
  - CORS with Chromium Private Network Access support.
  - pytest suite with fake providers and mocked HTTP (`uv run pytest`).
- **Documentation**: README, architecture, server setup, extension setup, API reference, models/VRAM guide, troubleshooting.

### Notes from development
- MusicBrainz *recording* search was replaced with *release-group (Single)* search after it returned a reissue year (1994) instead of the original (1991) for a well-known song.
- Wikipedia lookups try direct titles through the cached REST API before using the more tightly rate-limited search API.
