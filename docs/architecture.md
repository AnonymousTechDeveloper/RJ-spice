# Architecture

## Components

```
┌──────────────────────────── Spotify desktop (Windows) ────────────────────────────┐
│  Spicetify extension  (extension/dist/spotify-rj.js)                                │
│                                                                                     │
│  app.ts ──▶ RJController (controller.ts)                                            │
│               │  listens: songchange, onplaypause, 250 ms tick                      │
│               │  reads:   playerState.ts  (current, nextItems/Queue, context)       │
│               │  decides: decide.ts       (pure: speak / hold / refetch / discard)  │
│               │  talks:   rjClient.ts ─────────────── HTTP (localhost) ──────┐      │
│               │  plays:   audio.ts (Web Audio, or speechSynthesis fallback)  │      │
└───────────────┼──────────────────────────────────────────────────────────────┼──────┘
                ▼                                                              ▼
┌──────────────────────────── Companion server (Windows, Python) ────────────────────┐
│  FastAPI  (rj/main.py)      POST /segment   POST /tts   GET /audio/{id}   GET /health│
│                                                                                     │
│   grounding/  ──▶  prompts.py  ──▶  llm/ (FallbackChain)  ──▶  tts/ (Chatterbox)    │
│   MusicBrainz       persona,        Gemini models in order       1 worker thread    │
│   Wikipedia         style picker,   → Ollama (local)             on the GPU         │
│   Last.fm (opt.)    clean_script                                  → WAV in data/audio│
│   JSON cache                                                                        │
└─────────────────────────────────────────────────────────────────────────────────────┘
```

### Why a companion server instead of doing everything in the extension?

- **The models need Python and a GPU.** Chatterbox runs on PyTorch/CUDA, which can't run inside Spotify's embedded browser.
- **API keys stay out of the Spotify client.** The Gemini key lives in `server/.env`, not in browser storage.
- **Swappable.** Changing the LLM or TTS only touches the server, and the extension just sees `script` + `audio_url`.
- **Testable.** You can exercise the server with `curl` or pytest without Spotify running.

## Request flow (`POST /segment`)

1. **Grounding** (`rj/grounding/facts.py`). The next song and the song that just ended are looked up concurrently:
   - *MusicBrainz:* the original **single** release date (release-group search; reissues, live versions and remixes are filtered out).
   - *Wikipedia:* the lead paragraph of the song's article (`"Song (Artist song)"`, `"Song (song)"`, …) and of the artist's article (`"Artist (band)"`, `"Artist (singer)"`, …). Direct titles go through the edge-cached REST API first; search is only a fallback.
   - *Last.fm* (optional key): tags, listener count, wiki blurb.

   Each source has its own timeout. Failures are logged and skipped, never fatal. Complete results are cached per track URI for 30 days (`data/facts_cache.json`); a result with a failed source is not cached, so it gets retried.
2. **Style** (`StylePicker`). One of `fact`, `mood`, `context`, `intro` (or `outro` when nothing is queued). `fact` is only allowed when facts exist and `context` only when the playlist/album name is known, and the same style never comes twice in a row.
3. **Prompt** (`prompts.py`). The system prompt sets the persona, hard rules (2–4 sentences, at most `RJ_MAX_WORDS` words, **only facts from the FACTS block**) and the **JSON output format** `{"mood", "script"}` with the list of moods, plus the allowed sound cues on Turbo. The user prompt lists the ending song, the next songs, the context, the local time, the facts and the task.
4. **LLM** (`llm/`). `FallbackChain` tries Gemini models in order. A model that returns 429 goes on cooldown (65 s per-minute, 1 h per-day), one that returns 503 "high demand" for 30 s (doubling with each consecutive 503, up to 15 min), and one that returns 404 for an hour. Then the next model is tried, and after all of them, Ollama. Thinking is minimised per model generation (see [models.md](models.md#default-model-list-tested-2026-12-23-with-a-new-free-key)).
5. **Parse + clean-up** (`expression.parse_llm_output`, `clean_script`). Reads the mood and script out of the JSON (falling back to plain text). Strips markdown, emojis, stage directions (`*music swells*`) and speaker labels (`RJ:`), keeps at most 2 allowed sound cues, and trims at a sentence boundary. `script` is the tag-free version for display and the browser voice; `tts_text` keeps the cues.
6. **Expression + voice** (`expression.tts_params`, `voices.VoiceLibrary`). The mood becomes TTS settings (a Turbo style tag + temperature, or standard exaggeration/CFG), and the requested voice id becomes a reference clip. See [voices-and-expression.md](voices-and-expression.md).
7. **TTS** (`tts/chatterbox.py`). The voice's cached conditioning is swapped in. Text is split into ≤280-character sentence chunks (each prefixed with the style tag), synthesized one by one in a single worker thread, joined with short pauses, and written as a 16-bit WAV.
8. The response carries `script`, `tts_text`, `style`, `mood`, `voice`, `tts_params`, `audio_url`, which providers were used, the facts used, and per-stage timings.

## Grounding: why it exists

LLMs, especially small local ones, invent music trivia confidently: wrong years, fake chart positions, made-up anecdotes. The RJ is only allowed to state facts that came from a public source in this request. When nothing is found (an obscure track), the prompt says FACTS is empty and the `fact` style is disabled, so the RJ talks about mood instead.

During development, a naive MusicBrainz *recording* search returned "1994" for *Smells Like Teen Spirit* (a compilation reissue; the real answer is 1991). That's why the lookup now only uses release groups of type *Single* with no secondary type, matched on exact title and credited artist.

## Break styles

- **Pause** (below): pause, play the clip, next song.
- **Talk-over** ([talk-over.md](talk-over.md)): the same prefetch and states, but the break is two clips scheduled on the Web Audio clock around a ducked Spotify volume: part 1 over the ending song, a short gap, part 2 over the next song's intro, timed with synced lyrics to end at the vocals.

## Extension state machine

```
             songchange (slot?)                 segment + audio ready
   ┌──────┐ ─────(prefetchDelayS)────▶ ┌─────────────┐ ───────────────▶ ┌───────┐
   │ idle │                            │ prefetching │                  │ ready │
   └──────┘ ◀── skip / error ───────── └─────────────┘                  └───────┘
      ▲                                       │ song ends first             │ ≤ triggerMs left
      │                                       ▼                             ▼
      │                                 ┌─────────┐  ready / timeout  ┌──────────┐
      │                                 │ holding │ ────────────────▶ │ speaking │
      │                                 └─────────┘  (paused)         └──────────┘
      │                                                                     │ clip ended
      └───────────────────── next() + play() ◀──────────────────────────────┘
```

- **RJ slot:** every `everyNSongs` songs, or forced with *Talk after this song*.
- **Prefetch delay:** waiting a few seconds into the song avoids spending LLM quota on songs you skip right away.
- **Tick (250 ms)** runs `decideTick()` (`decide.ts`):
  - `speak`: phase is `ready`, the song is playing, and remaining time ≤ `triggerMs`.
  - `hold`: still `prefetching` at the end of the song. Spotify pauses and waits up to `maxHoldS`.
  - `refetch`: the next track changed (queue edited or shuffled) and more than 25 s are left.
  - `discard`: the current song isn't the one the segment was made for (a skip), or the queue changed too late.
- **User wins:** pressing play or skipping during the break stops the RJ immediately. `transitioning` marks the `next()` the extension issues itself, so that isn't mistaken for a user skip.
- **Stale results:** every (re)fetch increments `generation`, and late responses from older generations are dropped.

## Timing budget

On the target machine (RTX 3050 laptop, 6 GB) a segment roughly costs:

| Stage | Typical |
|---|---|
| Grounding (cold / cached) | 1–3 s measured / ~0 s |
| Gemini 3.5 Flash-Lite (minimal thinking) | 3–5 s (measured) |
| Ollama `qwen3:4b` (fallback) | 3–15 s |
| Chatterbox Turbo, ~15 s of speech | a few seconds on GPU; much slower on CPU |

These are estimates; check the real numbers in `timings_ms` or the server log. The whole pipeline runs while the song plays, so anything under ~2 minutes is invisible to the listener.

## Audio path

The extension fetches the WAV and decodes it with the Web Audio API (`AudioContext.decodeAudioData`) before the song ends, then plays it through a `GainNode`. That gives an instant start and an RJ volume that's independent of Spotify's volume. If the server returns no audio (TTS off or failed), the script is spoken with the browser's `speechSynthesis`, which uses the Windows voices.

## Security notes

- The server binds to `127.0.0.1` only. CORS allows any origin by default, which is acceptable for a loopback-only service; narrow it with `CORS_ORIGINS=https://xpui.app.spotify.com` if you like.
- `/audio/{file}` only serves names matching `^[0-9a-f]{32}\.wav$`, so path traversal isn't possible.
- Chromium's *Private Network Access* preflight (from an https page to localhost) is answered via Starlette's `allow_private_network`.
