# Troubleshooting

Start with **avatar → Spotify RJ → Settings… → Test connection**, the server's console log, and
the Spotify DevTools console filtered by `SpotifyRJ` (see [setup-extension.md](setup-extension.md#debugging-with-devtools)).

## Extension

**No "Spotify RJ" entry in the profile menu**
- Run `spicetify config extensions` and check that `spotify-rj.js` is listed, then `spicetify apply`.
- Check that the file exists: `dir $env:APPDATA\spicetify\Extensions\spotify-rj.js`.
- After a Spotify update Spicetify is removed. Run `spicetify backup apply` (or `spicetify restore backup apply`).

**"RJ unavailable: Cannot reach the RJ server…"**
- Is the server running? Open http://127.0.0.1:8765/health in a browser.
- Does *Server URL* in the settings match `HOST`/`PORT` in `.env`?
- A firewall prompt may have blocked Python. Allow it for private networks (loopback normally doesn't need it).

**Console shows a CORS or "private network" error**
- Make sure `CORS_ORIGINS` is `*` or includes `https://xpui.app.spotify.com`.
- The server needs Starlette ≥ 0.51 (installed by `uv sync`) for the Private Network Access header.

**The RJ never talks**
- Check that the menu item **Enabled** is ticked.
- With **Talk every N songs** > 1, the RJ only talks every N songs. Try **Talk after this song**.
- Podcasts and ads are skipped, and so is a song with less than 5 s left when its break would be prepared (e.g. very short tracks).
- In the console, look for `Requesting RJ segment` about 8 s into a song, then `Segment ready`.

**Music pauses for a long time before the RJ talks**
- The segment wasn't ready when the song ended (`holding` phase). Usually that's slow TTS on CPU or Ollama in fallback. Check `timings_ms` in the console. Lower **Max wait** to cap it, or reduce **Prepare after** so generation starts earlier.

**The RJ talks over the next song, or not at all, with Crossfade on**
- Spotify's Crossfade/Automix starts the next track early. Turn Crossfade off (Settings → Playback), or set **Start before end** above the crossfade duration (e.g. 6000 ms for a 5 s crossfade).

**The RJ is silent but the notification shows the text**
- The server returned no audio and *Browser voice fallback* is off, or Windows has no speech voices installed (Settings → Time & language → Speech).
- Check `/health`: `tts.state` should be `ready`.
- The Web Audio context may have been blocked by autoplay rules before you interacted with Spotify. Click anywhere in Spotify once.

**The next song doesn't start after the RJ**
- Some Spotify versions keep the paused state after `next()`. The extension calls `play()` 400 ms later. If that still fails, report the Spotify and Spicetify versions; `Spicetify.Player` internals change between versions.

## Talk-over mode

**The RJ talks over the singer**
- The song has no synced lyrics, so the defaults were used. Check the console (`Talk-over windows … source: "none"`). Lower *Intro if unknown* / *Outro if unknown*, or lower *Max talk over…*.

**The RJ voice gets quiet when the music ducks**
- Spotify's volume may also affect the extension's audio on your client. Raise *RJ volume* (up to 1.5) and report it.

**The volume stays low after a break**
- That shouldn't happen: every abort path restores the volume. If it does, set the volume manually and send the console log (`Talk-over aborted/finished`).

**Breaks start late or not at all with Spotify minimized**
- The audio context may not be running yet. Click once anywhere in Spotify after starting it.

## Voices and expression

**Upload fails with "Voice clip rejected: Audio prompt must be longer than 5 seconds"**
- Chatterbox Turbo needs more than 5 s of audio. Use a 7–15 s clip.

**Upload fails with "Could not read voice clip"**
- The file isn't decodable audio. Convert it to WAV (e.g. in Audacity: *File → Export → WAV*).

**The cloned voice sounds off, echoey or noisy**
- The reference clip has music, reverb or noise. Record a dry clip of one speaker at a natural pace.

**The RJ reads "[chuckle]" out loud**
- That only happens on non-Turbo models if a tag slips through. Report it; the server strips tags for `TTS_MODEL=standard`.

**All breaks sound the same**
- Check that *Expressive voice* is ticked in the settings and `TTS_EXPRESSIVE` isn't `false`. In the console, `Segment ready [… | mood | …]` shows the chosen mood; preview each mood in the settings to hear the difference.

## Server

**`uv sync --extra tts` fails on torch**
- Use Python 3.11 or 3.12: `uv python pin 3.12`, then sync again.
- Behind a proxy or with flaky internet, retry. The CUDA wheels are about 2.5 GB.

**TTS fails to load with `TypeError: 'NoneType' object is not callable` at `perth.PerthImplicitWatermarker()`**
- Chatterbox's watermark library (`resemble-perth` 1.0.1) imports `pkg_resources`, which `setuptools` removed in v81. Its import error is swallowed, so the class silently becomes `None`.
- Fixed in `pyproject.toml` by pinning `setuptools<81`. Run `uv sync --extra tts` again (only setuptools changes), then restart the server.
- Check: `uv run python -c "import perth; print(perth.PerthImplicitWatermarker)"` should print a class, not `None`.

**Warnings you can ignore on Windows**
- `huggingface_hub … cache-system uses symlinks …`: without Developer Mode, Windows can't create symlinks, so the cache copies files instead (it uses a bit more disk). The server now hides this warning.
- `LoRACompatibleLinear is deprecated`, from the `diffusers` package that Chatterbox uses. Harmless.

**`torch.cuda.is_available()` is `False`**
- A CPU-only torch got installed. Run `uv sync --extra tts --reinstall-package torch`.
- Update the NVIDIA driver (`nvidia-smi` must show CUDA ≥ 12.4).

**`CUDA out of memory`**
- Close other GPU apps (games, browsers with hardware acceleration).
- Use `TTS_MODEL=turbo`, set `OLLAMA_KEEP_ALIVE=0`, or pick a smaller Ollama model.
- As a last resort, set `TTS_DEVICE=cpu`. See the [VRAM budget](models.md#vram-budget-on-a-6-gb-rtx-3050).

**`/health` shows `tts.state: error`**
- The `error` field has the reason. The server keeps serving text-only segments in the meantime (browser voice).
- A first-start failure is often the Hugging Face download. Check your internet connection and retry; files are cached in `%USERPROFILE%\.cache\huggingface`.

**`503 All LLM providers failed`**
- `GEMINI_API_KEY is not set`: add it to `server/.env` and restart the server.
- `404 … no longer available to new users`: that model is closed to your key. Run `uv run python scripts/list_gemini_models.py --probe` and update `GEMINI_MODELS`.
- `400 INVALID_ARGUMENT` that persists: usually a model-specific setting. The server already retries without the thinking setting, so report the model name if it still fails.
- `503 … high demand`: Google's side is overloaded. The server skips that model for 30 s and uses the next one; list several models.
- `rate-limited or overloaded (cooling down)`: you've used the free quota, or every model is overloaded. Add more models to `GEMINI_MODELS`, wait, or rely on Ollama.
- `ollama … ConnectTimeout/ConnectError`: Ollama isn't running. Start the Ollama app or remove `ollama` from `LLM_PROVIDERS`.
- `ollama … 404`: the model isn't pulled. Run `ollama pull qwen3:4b`.

**The RJ states a wrong fact**
- Run the server with `LOG_LEVEL=debug` to see the exact FACTS block the LLM got. If the fact isn't in it, the model ignored the rule. Lower `LLM_TEMPERATURE`, or prefer Gemini over small local models.
- If the fact *is* in the FACTS block, the source was wrong. Delete `data/facts_cache.json` to refetch, and consider opening an issue with the song.

**Logs show `grounding source wikipedia-… failed: 429` or `musicbrainz … 503`**
- Both services throttle anonymous clients. Set `HTTP_CONTACT` (see [setup](setup-server.md#6-configure-env)). The RJ still works without facts and switches to mood lines. Failed lookups aren't cached, so they're retried next time.
