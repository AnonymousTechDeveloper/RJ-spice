# Models, cost and VRAM

The goal is **$0 running cost** on a Windows laptop with an **RTX 3050 (6 GB VRAM)**.

## The LLM: who writes the lines

| Option | Cost | Quality of music facts | Speed | Used here as |
|---|---|---|---|---|
| **Gemini 3.x Flash / Flash-Lite** (free tier) | $0 within free quota | Very good world knowledge | ~1–5 s | **Primary** |
| Ollama + 3–4B model (`qwen3:4b`, `llama3.2:3b`, `gemma3:4b`) | $0, local | Weak; invents facts without grounding | 3–15 s on a 3050 | **Fallback** |
| Groq free tier (large open models) | $0 within quota | Good | Very fast | Not implemented; easy to add as a provider |
| OpenRouter `:free` models | $0 within quota | Varies | Varies | Not implemented |

### Why not local-only?

A 6 GB GPU fits roughly 4–8B models at 4-bit. They're fine for *mood* lines but bad at *facts*:
they confidently invent release years, chart positions and anecdotes. They also compete with
the TTS model for the same 6 GB. Grounding (see [architecture](architecture.md#grounding-why-it-exists))
reduces the problem a lot, but a large cloud model still writes noticeably better links.
For a fully offline RJ, set `LLM_PROVIDERS=ollama`.

### Free-tier quota math

One talk-break is **one LLM request** (plus at most one retry per model). A song is about 3.5 minutes,
so an hour of listening at "every song" is about 17 requests. Free-tier daily request limits are
per model and change over time, so check your current numbers on the
[rate-limits page](https://ai.google.dev/gemini-api/docs/rate-limits). To stretch the quota:

- List several models in `GEMINI_MODELS`, because each has its own quota. On a 429, the server moves on
  to the next model and cools the limited one down (65 s per-minute limits, 1 h daily limits).
- Raise **Talk every N songs** in the extension.
- Keep the Ollama fallback configured, so it takes over when every Gemini model is exhausted.

Thinking is kept as low as possible, because a three-sentence radio link doesn't need it and
thinking tokens cost latency and output budget. Gemini 2.x uses `thinking_budget=0`. Gemini 3+
models **reject** that with an unexplained HTTP 400, so they get `thinking_level="minimal"`
instead. Any model that still answers 400 is retried once without a thinking setting, and that's
remembered.

### Default model list (tested 2026-12-23 with a new free key)

| Model | Result |
|---|---|
| `gemini-3.5-flash` | 503 "high demand" at the time of testing; kept first because it's the strongest Flash, and the server skips it for 30 s when overloaded |
| `gemini-3.5-flash-lite` | ✅ ~0.5 s for a short reply, 3–5 s for a full segment prompt |
| `gemini-3.1-flash-lite` | ✅ ~1 s for a short reply |
| `gemini-2.5-flash` / `-lite` | ❌ 404 "no longer available to new users" |

Run `uv run python scripts/list_gemini_models.py --probe` to re-check with your key.

## The TTS: the RJ's voice

| Option | License | Quality | Runs on | Notes |
|---|---|---|---|---|
| **Chatterbox Turbo** (`TTS_MODEL=turbo`) | MIT | Very natural | GPU (CPU slow) | **Default.** ~350M params, faster, lower VRAM. Expression via tags (`[happy]`, `[whispering]`, `[chuckle]`…), no exaggeration/CFG knobs. |
| Chatterbox (`TTS_MODEL=standard`) | MIT | Very natural, expressive | GPU | ~500M params. `TTS_EXAGGERATION` (emotion) and `TTS_CFG_WEIGHT` (pacing). |
| Kokoro-82M | Apache-2.0 | Very good | CPU or GPU | Tiny and fast; a good alternative if VRAM is tight (not implemented yet). |
| Piper | MIT | OK, a bit robotic | CPU | Extremely light. |
| Browser `speechSynthesis` (`TTS_PROVIDER=none`) | built-in | Robotic to OK | Windows voices | Zero setup. The extension falls back to it automatically. |

Both Chatterbox variants:

- ship with a good **default voice**, or can **clone** one from a short reference clip (any file in `server/voices/`, selectable in the extension). Only use voices you have the right to use.
- can change their delivery per break from the LLM's mood: Turbo through style tags and sound cues, standard through exaggeration and pacing. See [voices-and-expression.md](voices-and-expression.md).
- embed an inaudible **Perth watermark** in the generated audio (Resemble AI's responsible-AI measure).
- are English-first. For other languages Chatterbox has a separate multilingual model (not wired up here).

## VRAM budget on a 6 GB RTX 3050

These are approximate; check `vram_allocated_mb` in `/health` and `nvidia-smi` on your machine.

| Resident | Approx. VRAM |
|---|---|
| Windows desktop + Spotify | 0.3–0.8 GB |
| Chatterbox Turbo (loaded, idle) | ~2–3 GB |
| Chatterbox standard (loaded, idle) | ~3–4 GB |
| Ollama `qwen3:4b` Q4 (while loaded) | ~3 GB |

Chatterbox Turbo plus a 4B Ollama model is tight but works: Ollama spills layers to the CPU if needed,
which is slower but fine because generation runs while the song plays. Using Gemini as the primary
keeps the GPU free for TTS most of the time. If you hit out-of-memory errors:

- set `OLLAMA_KEEP_ALIVE=0` (Ollama unloads right after each request),
- use a smaller Ollama model (`llama3.2:3b`, `qwen3:1.7b`),
- or set `TTS_DEVICE=cpu` (slower synthesis, but no VRAM use).

## Adding another provider

- **LLM:** create `rj/llm/<name>.py` with a class that has `name`, `async generate(system, prompt) -> (text, used_name)` and `async status() -> dict`, then register it in `build_chain()` in `rj/llm/__init__.py`. `LLM_PROVIDERS` then accepts the new name.
- **TTS:** implement `load()`, `synthesize(text) -> (float32 samples, sample_rate)` and `status()` (see `rj/tts/base.py`), then add it to `build_tts()` in `rj/tts/__init__.py`.
