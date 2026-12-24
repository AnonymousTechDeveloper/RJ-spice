# Server setup (Windows)

The companion server runs **natively on Windows** next to Spotify. All commands are for
PowerShell, run from `D:\dev\spotifyRJ\server`.

## 1. Install uv

[uv](https://docs.astral.sh/uv/) manages Python and the dependencies.

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
# open a new terminal afterwards so `uv` is on PATH
uv --version
```

You don't need to install Python yourself; uv downloads a matching one (3.11 or 3.12).

## 2. Check the NVIDIA driver

```powershell
nvidia-smi
```

It should list the RTX 3050 and a driver supporting **CUDA 12.4 or newer** (driver ≥ 550). Update the
driver from NVIDIA if not. You don't need to install the CUDA toolkit; the PyTorch wheels bundle it.

## 3. Install dependencies

```powershell
cd D:\dev\spotifyRJ\server
uv sync --extra tts
```

- `--extra tts` installs Chatterbox and **CUDA-enabled PyTorch 2.6** from the PyTorch index (configured in `pyproject.toml`, because the default Windows wheel on PyPI is CPU-only). Expect a few GB of downloads.
- Without the extra (`uv sync`), the server still works with `TTS_PROVIDER=none`, and the extension then uses the browser's voice.

Check that CUDA is visible:

```powershell
uv run python -c "import torch; print(torch.__version__, torch.cuda.is_available(), torch.cuda.get_device_name(0))"
# 2.6.0+cu124 True NVIDIA GeForce RTX 3050 6GB Laptop GPU
```

## 4. Get a free Gemini API key

1. Go to https://aistudio.google.com/apikey and sign in with a Google account.
2. **Create API key.** No billing account is needed for the free tier.
3. Check which models your key can use (listing is free; `--probe` sends one tiny request per model):
   ```powershell
   uv run python scripts/list_gemini_models.py --probe
   ```
   Google closes older models to new users over time. For example, `gemini-2.5-flash` returns
   *404 "no longer available to new users"* for keys created in late 2026. Put the models that answer `OK` into `GEMINI_MODELS`.
4. Free-tier limits are **per project, per model** and change from time to time. Your current limits are on the [rate-limits page](https://ai.google.dev/gemini-api/docs/rate-limits) and in AI Studio. The server rotates through `GEMINI_MODELS` on rate limits, which stretches the quota.

> Privacy note: on the free tier Google may use prompts to improve its products. The prompts only
> contain song titles, artists, playlist names and public facts.

## 5. (Optional) Install Ollama for the offline fallback

1. Install from https://ollama.com/download (Windows installer). It runs as a background service on port 11434.
2. Pull a small model that fits next to Chatterbox in 6 GB of VRAM:
   ```powershell
   ollama pull qwen3:4b      # recommended; alternatives: llama3.2:3b, gemma3:4b
   ```
3. If VRAM is tight, Ollama automatically offloads layers to the CPU. Setting `OLLAMA_KEEP_ALIVE=0` frees VRAM right after each fallback request.

To use **only** the local model (fully offline): `LLM_PROVIDERS=ollama`.

## 6. Configure `.env`

```powershell
copy .env.example .env
notepad .env
```

Set at least `GEMINI_API_KEY`. All options:

| Variable | Default | Meaning |
|---|---|---|
| `HOST` / `PORT` | `127.0.0.1` / `8765` | Where the server listens. Keep `127.0.0.1`. If you change the port, update the extension's *Server URL*. |
| `CORS_ORIGINS` | `*` | Allowed browser origins (comma separated). The Spotify client is `https://xpui.app.spotify.com`. |
| `LOG_LEVEL` | `info` | `debug` also prints every LLM prompt. |
| `LLM_PROVIDERS` | `gemini,ollama` | Order in which providers are tried. |
| `LLM_TEMPERATURE` | `0.9` | Creativity. |
| `LLM_MAX_OUTPUT_TOKENS` | `400` | Output cap (the script is also capped by `RJ_MAX_WORDS`). |
| `GEMINI_API_KEY` | – | Your AI Studio key. |
| `GEMINI_MODELS` | `gemini-3.5-flash,gemini-3.5-flash-lite,gemini-3.1-flash-lite` | Models tried in order. A model that's rate-limited (429) or overloaded (503) cools down and the next is used. Which models a key may use changes over time; check with `uv run python scripts/list_gemini_models.py --probe`. |
| `GEMINI_TIMEOUT_S` | `20` | Per-request timeout. |
| `OLLAMA_URL` | `http://127.0.0.1:11434` | Ollama endpoint. |
| `OLLAMA_MODEL` | `qwen3:4b` | Must be pulled first (`ollama pull …`). |
| `OLLAMA_TIMEOUT_S` | `90` | Generation timeout. Connecting fails after 5 s if Ollama isn't running. |
| `OLLAMA_KEEP_ALIVE` | `5m` | How long Ollama keeps the model loaded. |
| `GROUNDING_ENABLED` | `true` | Look up real facts before writing. |
| `GROUNDING_TIMEOUT_S` | `10` | Per-source timeout. |
| `LASTFM_API_KEY` | – | Optional, free from https://www.last.fm/api/account/create. Adds tags and wiki blurbs. |
| `HTTP_CONTACT` | – | Optional contact (URL/e-mail) for the User-Agent sent to MusicBrainz/Wikipedia. Both sites ask for one, and Wikipedia rate-limits anonymous clients harder. It's only sent to those two sites. |
| `WIKIPEDIA_LANG` | `en` | Wikipedia edition used for facts. |
| `FACTS_CACHE_PATH` / `FACTS_CACHE_TTL_DAYS` | `data/facts_cache.json` / `30` | Fact cache. Delete the file to clear it. |
| `RJ_NAME` / `STATION_NAME` | `Nova` / `RJ Radio` | Persona. |
| `RJ_PERSONA` | – | Extra persona instructions, e.g. *"You love 80s synths and make gentle puns."* |
| `RJ_LANGUAGE` | `English` | Language of the script. Chatterbox (English model) sounds best in English. |
| `RJ_MAX_WORDS` | `55` | Hard cap on spoken words (≈ 20 s). |
| `TTS_PROVIDER` | `chatterbox` | `chatterbox` or `none` (browser voice in the extension). |
| `TTS_MODEL` | `turbo` | `turbo` (faster, less VRAM) or `standard` (supports exaggeration/CFG). |
| `TTS_DEVICE` | `auto` | `auto`, `cuda` or `cpu`. Falls back to CPU if loading on the GPU fails. |
| `VOICES_DIR` | `voices` | Folder of reference clips; each audio file is one selectable voice (id = file name without extension). See [voices-and-expression.md](voices-and-expression.md). |
| `TTS_DEFAULT_VOICE` | `builtin` | Voice used when the extension doesn't choose one. |
| `VOICE_UPLOAD_MAX_MB` | `20` | Size limit for clips uploaded from Spotify. |
| `TTS_EXPRESSIVE` | `true` | The LLM picks a mood per break and the voice follows it. The extension can override this. |
| `TTS_SOUND_TAGS` | `true` | Turbo only: allow cues like `[chuckle]`/`[sigh]` in the script. |
| `TTS_EXAGGERATION` | `0.5` | *Standard model, expression off.* Emotion intensity (0.25 calm … 1.0+ dramatic). |
| `TTS_CFG_WEIGHT` | `0.5` | *Standard model, expression off.* Lower = slower, more deliberate delivery. |
| `TTS_TEMPERATURE` | `0.8` | Sampling temperature for speech when expression is off (moods set their own). |
| `TTS_CHUNK_CHARS` | `280` | Long scripts are split into chunks of this size. |
| `AUDIO_DIR` / `AUDIO_KEEP` | `data/audio` / `30` | Where clips are written and how many are kept. |

Relative paths are relative to the `server/` folder.

## 7. Run

```powershell
uv run python -m rj
# or with auto-reload while developing:
uv run uvicorn rj.main:app --host 127.0.0.1 --port 8765 --reload
```

On the **first** start Chatterbox downloads its weights from Hugging Face into
`%USERPROFILE%\.cache\huggingface` (~1–3 GB). The HTTP server is reachable immediately;
`/health` shows `"tts": {"state": "loading"}` until the model is ready.

## 8. Test it without Spotify

```powershell
# Status of LLM / TTS / grounding
curl.exe http://127.0.0.1:8765/health

# A full segment for a sample transition (Queen → Nirvana) - prints the script and plays the audio
powershell -ExecutionPolicy Bypass -File scripts\try_segment.ps1
powershell -ExecutionPolicy Bypass -File scripts\try_segment.ps1 -Style fact
```

The server log shows each script plus timings, e.g.
`[fact via gemini:gemini-3.5-flash-lite] That was Queen taking us through the opera, and now it is time for some grunge. Nirvana ...`.

## 9. Run the tests

```powershell
uv run pytest
```

The tests use fake LLM/TTS providers and mocked HTTP, so they need no network, GPU or keys.

## Start automatically with Windows (optional)

Create a shortcut in `shell:startup` with this target:

```
powershell -WindowStyle Minimized -Command "cd D:\dev\spotifyRJ\server; uv run python -m rj"
```
