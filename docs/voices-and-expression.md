# Voices and expression

Two features control how the RJ sounds:

1. **Voice selection.** Pick which voice speaks: Chatterbox's built-in voice or any voice cloned from a short reference clip.
2. **Dynamic expression.** For every talk-break the LLM also picks a **mood**, and the voice follows it: a hyped Friday-night link sounds different from a hushed 2 AM one.

Both are controlled from **Spotify → avatar → Spotify RJ → Settings… → Voice**.

## Voices

Chatterbox clones a voice from a few seconds of reference audio, so **a voice is just an audio file**.

| Voice | Where it comes from |
|---|---|
| `builtin` | The default voice shipped with the Chatterbox model. Always available. |
| anything else | Every `.wav`, `.mp3`, `.flac` or `.ogg` file in `server/voices/`. Its id is the file name without the extension (e.g. `voices/late-night.wav` becomes the voice `late-night`). |

### Adding a voice

You can add one in either of two ways:

- **From Spotify:** *Settings… → Voice*, choose a file, give it a name, then click **Upload voice**. The server checks the clip with the TTS model straight away and rejects unusable ones (for example, shorter than 5 s). The new voice is selected automatically. Press **Preview**, then **Save**.
- **By hand:** copy the file into `server/voices/`. It shows up in the list the next time the settings are opened. No restart is needed.

**What makes a good reference clip**

- 7–15 seconds, **more than 5 s** (Chatterbox Turbo requires that).
- One speaker, no music, no background noise or reverb. WAV is best.
- The clip's delivery carries over. An upbeat, radio-style read gives an upbeat RJ, and a flat audiobook read gives a calmer one.
- **Only use voices you have the right to use:** your own voice, a friend's with their permission, or public-domain recordings (for example [LibriVox](https://librivox.org) readings, which are public domain). Don't clone real people without consent. Chatterbox also embeds an inaudible watermark in everything it generates.

Uploaded clips are capped at `VOICE_UPLOAD_MAX_MB` (20 MB). Turning a clip into "voice conditioning" takes a moment the first time; after that it's cached in memory, so switching voices is free. Replacing a file with the same name is picked up automatically.

### Choosing the voice

- **RJ voice** in the settings is saved per Spotify install and sent with every request.
- **Server default** uses `TTS_DEFAULT_VOICE` from `server/.env` (`builtin` unless you change it).
- **Delete voice** removes an uploaded clip from `server/voices/`.

## Dynamic expression

### How it works

1. The LLM answers with JSON instead of plain text, using Gemini's and Ollama's structured-output modes:
   ```json
   {"mood": "hushed", "script": "Those late night sad hours are hitting just right with Jeff Buckley..."}
   ```
   The system prompt lists the moods and when to use them. The model chooses from the songs, the transition, the playlist and the local time.
2. The server turns the mood into TTS settings (`rj/expression.py`). What that means depends on the Chatterbox model.

**Turbo** (`TTS_MODEL=turbo`, the default). Turbo's tokenizer understands bracketed tags:
- A **style tag** is put in front of the text: `[happy]`, `[dramatic]`, `[narration]`, `[whispering]`, … Turbo also knows `[sarcastic]`, `[advertisement]`, `[surprised]`, `[angry]`, `[fear]` and `[crying]`, but those aren't used by default.
- **Sound cues** inside the line: the LLM may add at most one of `[chuckle]`, `[laugh]`, `[sigh]`, `[gasp]`, `[clear throat]` where a real host naturally would. The server keeps at most 2 and strips every other bracketed text. (`TTS_SOUND_TAGS=false` disables cues.)
- **Temperature:** higher sounds livelier, lower steadier.
- Turbo ignores exaggeration and CFG.

**Standard** (`TTS_MODEL=standard`). No tags. Instead:
- **exaggeration** sets emotion intensity (0.25 calm … 0.5 neutral … 1.0+ intense),
- **cfg_weight** sets pacing. Lower is slower and more deliberate, which balances out high exaggeration (otherwise speech speeds up).

### Mood presets

| Mood | Used for | Turbo style tag | Temp. | Std. exaggeration | Std. cfg_weight |
|---|---|---|---|---|---|
| energetic | party tracks, bangers, workout songs | `[happy]` | 0.9 | 0.85 | 0.35 |
| cheerful | feel-good pop, sunny tunes | `[happy]` | 0.8 | 0.65 | 0.45 |
| warm | relaxed default radio voice | none | 0.75 | 0.5 | 0.5 |
| chill | lo-fi, acoustic, late-night grooves | `[narration]` | 0.7 | 0.35 | 0.55 |
| dramatic | anthems, rock epics, big ballads | `[dramatic]` | 0.8 | 0.95 | 0.3 |
| nostalgic | throwbacks and classics | `[narration]` | 0.75 | 0.4 | 0.5 |
| playful | witty, teasing links | none | 0.9 | 0.7 | 0.4 |
| hushed | sad songs, very late at night | `[whispering]` | 0.7 | 0.3 | 0.6 |

An unknown or missing mood falls back to **warm**. The presets live in `MOODS` in `server/rj/expression.py`; edit the values and restart the server to tune them.

### Hearing and tuning moods

In *Settings… → Voice*, pick a voice and a **Preview mood**, then press **Preview**. The sample line contains a `[chuckle]`, so you can hear sound cues on Turbo. The same works from PowerShell:

```powershell
Invoke-RestMethod -Method Post http://127.0.0.1:8765/tts -ContentType application/json `
  -Body '{"text": "Big night ahead [chuckle], here we go!", "voice": "builtin", "mood": "dramatic"}'
```

During playback, the DevTools console (filter `SpotifyRJ`) logs every break as
`Segment ready [style | mood | voice …]` with the exact text sent to the TTS and the applied settings. The notification shows a mood emoji (⚡ energetic, ☀️ cheerful, 🧡 warm, 🌙 chill, 🎭 dramatic, 📼 nostalgic, 😏 playful, 🤫 hushed).

### Turning it off

- **Per listener:** untick *Expressive voice (mood-based)* in the settings. The voice then uses the static `TTS_TEMPERATURE`/`TTS_EXAGGERATION`/`TTS_CFG_WEIGHT` values, and there are no cues.
- **Server default:** `TTS_EXPRESSIVE=false` (the extension's toggle still overrides it per request).

The LLM still returns a mood when expression is off; it's reported in the response but not applied.

### Turbo or standard?

| | Turbo | Standard |
|---|---|---|
| Speed / VRAM | faster, less VRAM | slower, more VRAM (~3–4 GB idle) |
| Expression | discrete styles + sound cues | continuous intensity and pacing |
| Laughs/sighs | ✅ | ❌ |

Try both by setting `TTS_MODEL` in `.env` and restarting the server. The standard model downloads its own weights on first use. Every mood has settings for both models.

## Measured so far (2026-12-23)

A live run with Gemini 3.x Flash-Lite picked these moods by itself:

| Transition | Local time / playlist | Mood |
|---|---|---|
| Blinding Lights → Levitating | Friday 23:40, "Party Starters" | energetic |
| Hallelujah (Jeff Buckley) → Skinny Love | Sunday 02:10, "Sad Hours" | hushed |
| Tum Hi Ho → Kesariya | Monday 08:00, artist radio | warm |
