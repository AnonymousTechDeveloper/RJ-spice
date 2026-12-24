# SpotifyRJ 🎙️

An AI **radio jockey for Spotify**. Between songs, playback pauses and an RJ voice
sets the mood, shares a (real, verified) fact about the next song, or riffs on the
playlist you're playing. Then the music continues.

It runs at **$0**: Gemini's free tier writes the lines (local Ollama is the fallback),
and Chatterbox speaks them on your own GPU.

```
 Spotify desktop (Spicetify extension)              Companion server (Python, localhost:8765)
 ┌───────────────────────────────────┐   POST      ┌─────────────────────────────────────────┐
 │ current song, next songs, context │ ─/segment─▶ │ 1. facts: MusicBrainz + Wikipedia (+fm) │
 │                                   │             │ 2. script: Gemini → Ollama fallback     │
 │ ~1s before the song ends:         │ ◀─ WAV ──── │ 3. voice: Chatterbox TTS (GPU)          │
 │ pause ▸ RJ speaks ▸ next song     │             └─────────────────────────────────────────┘
 └───────────────────────────────────┘
```

## How it works (short version)

1. A few seconds into a song, the extension sends the server the current song, the next
   few queued songs, and where you're playing from (playlist/album/artist…).
2. The server looks up **real facts** about the songs, asks the LLM for a 2–4 sentence
   radio link that may only use those facts, and turns it into speech.
3. The extension downloads and decodes the clip **while the song is still playing**.
4. About a second before the song ends, it pauses Spotify, plays the RJ clip, then skips
   to the next song and resumes.

**Talk-over mode** (the default) goes further: the music ducks, the RJ speaks over the end of the song,
and introduces the next one over its instrumental intro, finishing right as the vocals start. It's timed
with Spotify's synced lyrics; see [docs/talk-over.md](docs/talk-over.md).

The LLM also picks a **mood** for each break (energetic, chill, dramatic, hushed…), and the voice
follows it. You choose the **voice** (built-in or your own reference clips) in the extension's
settings; see [docs/voices-and-expression.md](docs/voices-and-expression.md).

There's more detail in [docs/architecture.md](docs/architecture.md).

## Requirements

| What | Why | Notes |
|---|---|---|
| Windows 10/11 + Spotify desktop | the host | Microsoft Store Spotify is not supported by Spicetify, so use the installer from spotify.com |
| [Spicetify](https://spicetify.app) ≥ 2.40 | loads the extension | already installed here (2.46.7) |
| Node.js ≥ 22.18 | builds the extension | only needed to build |
| [uv](https://docs.astral.sh/uv/) + Python 3.11/3.12 | runs the server | uv installs Python for you |
| NVIDIA GPU (≈4 GB+ VRAM) | Chatterbox TTS | CPU works but is slow. With `TTS_PROVIDER=none` the browser's voice is used instead |
| Gemini API key (free) | best scripts | https://aistudio.google.com/apikey |
| [Ollama](https://ollama.com) (optional) | offline / no-quota fallback | `ollama pull qwen3:4b` |

## Quick start (Windows, PowerShell)

```powershell
# 1. Server
cd D:\dev\spotifyRJ\server
copy .env.example .env          # then put your GEMINI_API_KEY in .env
uv sync --extra tts             # first time: downloads PyTorch (CUDA) + Chatterbox, several GB
uv run python -m rj             # first start downloads the voice model (~1-3 GB)

# 2. Extension (in a second terminal)
cd D:\dev\spotifyRJ\extension
npm install
npm run install-extension       # build + copy into Spicetify + `spicetify apply`
```

Then play a playlist in Spotify. Open the profile menu (avatar, top right), then
**Spotify RJ → Settings… → Test connection**.

Step-by-step guides:

- [Server setup](docs/setup-server.md): Python, CUDA, Chatterbox, Gemini, Ollama, every `.env` option
- [Extension setup](docs/setup-extension.md): build, deploy, settings, DevTools
- [Talk-over mode](docs/talk-over.md): the RJ speaks over the outro and the next intro, radio style
- [Voices and expression](docs/voices-and-expression.md): choose or upload voices, mood-driven delivery
- [Models and cost](docs/models.md): which LLM/TTS options exist, free-tier limits, VRAM budget
- [HTTP API](docs/api.md): `/segment`, `/tts`, `/audio`, `/health`
- [Architecture](docs/architecture.md): design, state machine, timing
- [Troubleshooting](docs/troubleshooting.md)
- [Changelog](CHANGELOG.md)

## Repository layout

```
spotifyRJ/
├── extension/                 Spicetify extension (TypeScript → dist/spotify-rj.js)
│   ├── src/app.ts             entry: menu, settings, starts the controller
│   ├── src/controller.ts      the state machine: prefetch → ready → pause/speak → next
│   ├── src/decide.ts          pure per-tick decision logic (unit tested)
│   ├── src/talkover.ts        talk-over timeline planner (unit tested)
│   ├── src/timing.ts          vocal start/end from lyrics/analysis + window sizing (unit tested)
│   ├── src/timingSources.ts   fetches synced lyrics / audio analysis from Spotify
│   ├── src/clock.ts           background-proof Web Audio alarms + volume ducking
│   ├── src/playerState.ts     reads current/next tracks + playback context from Spicetify
│   ├── src/tracks.ts          pure converters for Spotify track objects (unit tested)
│   ├── src/rjClient.ts        HTTP client for the server
│   ├── src/audio.ts           Web Audio playback + browser-voice fallback
│   ├── src/settings.ts        persisted settings + defaults
│   ├── src/settingsUI.ts      settings popup
│   ├── build.mjs              esbuild bundler config
│   └── scripts/deploy.mjs     copies the bundle into Spicetify's Extensions folder
├── server/                    companion server (FastAPI)
│   ├── rj/main.py             HTTP API, orchestration
│   ├── rj/config.py           all settings (read from .env)
│   ├── rj/prompts.py          RJ persona, prompt builder, style picker, output cleaner
│   ├── rj/expression.py       moods → voice settings (Turbo tags / standard exaggeration)
│   ├── rj/voices.py           voice library (built-in + clips in voices/)
│   ├── rj/grounding/          MusicBrainz, Wikipedia, Last.fm fact lookups + cache
│   ├── rj/llm/                Gemini + Ollama providers, fallback chain
│   ├── rj/tts/                Chatterbox provider, WAV helpers
│   ├── voices/                reference clips = selectable RJ voices
│   ├── scripts/               try_segment.ps1 / .sh, list_gemini_models.py, sample request
│   └── tests/                 pytest suite (no network/GPU needed)
└── docs/                      documentation
```

## Status and limitations (v0.1)

- Two break styles: **talk over** (ducking, radio style) and **pause, talk, play**.
- The last ~1 s of a song with a break is cut (pause mode: **Start before end**; talk-over: 0.7 s, under the ducked outro).
- Spotify **Crossfade/Automix** changes the track early. Turn it off, or set **Start before end** above the crossfade length.
- Podcasts, audiobooks and ads are skipped (no RJ).
