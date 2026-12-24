# HTTP API

Base URL: `http://127.0.0.1:8765`. All bodies are JSON. Interactive docs (Swagger UI) are
available at `/docs` while the server runs.

## `POST /segment`

Write and voice one talk-break.

### Request

```json
{
  "current":  { "uri": "spotify:track:…", "name": "Bohemian Rhapsody - Remastered 2011",
                "artists": ["Queen"], "album": "A Night At The Opera", "duration_ms": 354320 },
  "upcoming": [
    { "uri": "spotify:track:…", "name": "Smells Like Teen Spirit", "artists": ["Nirvana"] }
  ],
  "context":  { "type": "playlist", "uri": "spotify:playlist:…", "name": "Rock Classics",
                "description": "optional" },
  "local_time": "Friday 22:15",
  "style": null,
  "synthesize": true,
  "voice": "late-night-host",
  "expressive": true
}
```

| Field | Required | Notes |
|---|---|---|
| `current` | no | The song that is ending. |
| `upcoming` | no | Up to 5 tracks. `upcoming[0]` plays right after the RJ. If it's empty, the RJ does an *outro*. |
| `context` | no | `type`: `playlist`, `album`, `artist`, `collection` (Liked Songs), `station`, `show` or `unknown`. |
| `local_time` | no | Helps the RJ match the time of day. |
| `style` | no | Force `mood`, `fact`, `context`, `intro` or `outro`. If omitted, the server picks one. |
| `synthesize` | no | `false` returns the script only (no TTS). |
| `voice` | no | Voice id from `GET /voices`. If omitted or unknown, `TTS_DEFAULT_VOICE` is used. |
| `expressive` | no | Mood-driven delivery on or off for this request. If omitted, `TTS_EXPRESSIVE` applies. |
| `talkover` | no | `{"outro_ms": 8000, "intro_ms": 6000}` turns on talk-over mode: the LLM writes two parts sized to these windows and they're voiced separately (see `parts` below and [talk-over.md](talk-over.md)). |

Track fields: `uri`, `name` (required), `artists` (list), `album`, `release_date`, `duration_ms`.

### Response `200`

```json
{
  "id": "4c1e…",
  "script": "From Queen's operatic epic straight into a grunge earthquake, released as a single in September 1991, here's Nirvana with Smells Like Teen Spirit.",
  "tts_text": "From Queen's operatic epic straight into a grunge earthquake [chuckle], released as a single in September 1991, here's Nirvana with Smells Like Teen Spirit.",
  "style": "fact",
  "mood": "energetic",
  "voice": "late-night-host",
  "tts_params": { "prefix": "[happy]", "temperature": 0.9 },
  "audio_url": "http://127.0.0.1:8765/audio/9f2b…e1.wav",
  "llm_provider": "gemini:gemini-3.5-flash-lite",
  "tts_provider": "chatterbox-turbo",
  "facts_used": ["\"Smells Like Teen Spirit\" by Nirvana was released as a single in September 1991.", "…"],
  "timings_ms": { "grounding": 2476, "llm": 3415, "tts": 4300, "total": 10191 }
}
```

- `script` is the display text without voice tags (also used by the browser-voice fallback); `tts_text` is exactly what the TTS spoke.
- `mood` is the LLM's choice (one of the moods in `GET /voices`, default `warm`). `tts_params` shows how it was applied: a Turbo style-tag `prefix` + `temperature`, or `exaggeration`/`cfg_weight` for the standard model. Without expression these are the static `.env` values.
- **Talk-over mode** (`talkover` sent): `audio_url` is `null` and `parts` holds the pieces, each with its own clip and real length:
  ```json
  "parts": [
    {"name": "outro", "script": "Late night Friday energy with The Weeknd right there.", "tts_text": "…", "word_budget": 20,
     "audio_url": "http://127.0.0.1:8765/audio/….wav", "duration_ms": 7120},
    {"name": "intro", "script": "Dua Lipa takes us into orbit now with Levitating.", "tts_text": "…", "word_budget": 16,
     "audio_url": "http://127.0.0.1:8765/audio/….wav", "duration_ms": 5480}
  ]
  ```
  The intro part is missing when nothing is queued. If the LLM fails to return two parts, `parts` is `null` and a single `audio_url` is returned (normal mode).
- `audio_url` is `null` when TTS is disabled, still loading after 120 s, or failed. The client should then fall back to its own speech.
- `tts_provider` is `null` in that case.

### Errors

| Status | When |
|---|---|
| `422` | Invalid body (FastAPI validation details in `detail`). |
| `503` | Every LLM provider failed. `detail` lists each provider's error, e.g. `gemini: GEMINI_API_KEY is not set \| ollama:qwen3:4b: … ConnectTimeout`. |

## `POST /tts`

Voice arbitrary text (used by the extension's voice *Preview* button).

```json
{ "text": "Hey there [chuckle], this is your RJ.", "voice": "builtin", "mood": "cheerful" }
```

- `voice` and `mood` are optional. Tags in `text` are only kept for Turbo; other models get them stripped.
- Response `200`: `{ "id": "…", "audio_url": "http://127.0.0.1:8765/audio/….wav", "duration_ms": 2140 }`
- `400`: the voice clip is unusable. `404`: unknown voice. `422`: unknown mood. `503`: TTS disabled, loading or failed.

## `GET /voices`

Voices, moods and the active TTS model, used to fill the extension's Voice section.

```json
{
  "default": "builtin",
  "voices": [
    { "id": "builtin", "name": "Built-in (Chatterbox default)", "builtin": true },
    { "id": "late-night-host", "name": "Late Night Host", "builtin": false }
  ],
  "moods": [ { "name": "energetic", "hint": "big, hyped energy - party tracks, bangers, workout songs" }, "…" ],
  "tts_model": "turbo",
  "expressive_default": true,
  "sound_tags": ["[chuckle]", "[laugh]", "[sigh]", "[gasp]", "[clear throat]"]
}
```

## `POST /voices`

Upload a reference clip as a new voice. The body is `multipart/form-data` with a `file` part (`.wav/.mp3/.flac/.ogg`, ≤ `VOICE_UPLOAD_MAX_MB`) and an optional `name` part.
The id is a slug of the name, made unique (`late-night-host`, `late-night-host-2`, …). If the TTS model is loaded, the clip is validated immediately; a rejected clip isn't kept.

```powershell
curl.exe -F "file=@C:\clips\me.wav" -F "name=My Voice" http://127.0.0.1:8765/voices
```

Response `200`: `{ "id": "my-voice", "name": "My Voice", "builtin": false }`. `400`: wrong type, empty, or rejected by the model (e.g. *"must be longer than 5 seconds"*). `413`: too large.

## `DELETE /voices/{id}`

Deletes an uploaded or copied clip. Response: `{ "deleted": "my-voice" }`. `400` for `builtin`, `404` for unknown ids.

## `GET /audio/{id}.wav`

Returns `audio/wav` (mono, 16-bit PCM, 24 kHz for Chatterbox). Only the newest `AUDIO_KEEP`
clips are kept; older ones return `404`. Names that aren't 32 hex characters + `.wav` return `400`.

## `GET /health`

Cheap status check. It never spends LLM quota.

```json
{
  "status": "ok",
  "version": "0.1.0",
  "llm": [
    { "provider": "gemini", "configured": true,
      "models": [ { "model": "gemini-3.5-flash", "cooling_down_s": 25 },
                  { "model": "gemini-3.5-flash-lite", "cooling_down_s": 0 },
                  { "model": "gemini-3.1-flash-lite", "cooling_down_s": 0 } ] },
    { "provider": "ollama", "model": "qwen3:4b", "reachable": true, "model_pulled": true }
  ],
  "tts": { "state": "ready", "error": null, "provider": "chatterbox-turbo", "device": "cuda",
           "voice": "built-in", "load_seconds": 21.4, "vram_allocated_mb": 2310 },
  "grounding": { "enabled": true, "lastfm": false }
}
```

`tts.state` is one of `disabled`, `loading`, `ready` or `error` (with `error` filled in).

## Examples

```powershell
# PowerShell
Invoke-RestMethod http://127.0.0.1:8765/health
Invoke-RestMethod -Method Post http://127.0.0.1:8765/tts -ContentType application/json -Body '{"text":"Hello!"}'
powershell -ExecutionPolicy Bypass -File scripts\try_segment.ps1 -Style mood
```

```bash
# bash / WSL
curl -s http://127.0.0.1:8765/health | python3 -m json.tool
curl -s -X POST http://127.0.0.1:8765/segment -H 'Content-Type: application/json' \
     -d @server/scripts/sample_segment.json | python3 -m json.tool
```

## CORS

The Spotify client's origin is `https://xpui.app.spotify.com`. The server answers CORS
preflights, including Chromium's *Private Network Access* header
(`Access-Control-Allow-Private-Network: true`), which a public https origin needs in order to call
a loopback address.
