"""FastAPI application: the HTTP API used by the Spicetify extension.

Endpoints (full reference in ``docs/api.md``):

* ``POST /segment``        - write + voice one RJ talk-break
* ``POST /tts``            - voice arbitrary text (voice preview in the settings)
* ``GET  /voices``         - available voices + moods
* ``POST /voices``         - upload a reference clip as a new voice
* ``DELETE /voices/{id}``  - remove an uploaded voice
* ``GET  /audio/{file}``   - download a generated WAV
* ``GET  /health``         - readiness of LLM/TTS/grounding

Run with ``uv run python -m rj`` (or ``uv run uvicorn rj.main:app --port 8765``).
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path

import httpx
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

from . import __version__
from . import expression
from .config import Settings, get_settings
from .grounding import Grounder, TrackFacts
from .llm import FallbackChain, LLMError, build_chain
from .models import (SegmentPart, SegmentRequest, SegmentResponse, SpeakRequest, SpeakResponse, VoiceInfo,
                     VoicesResponse)
from .prompts import StylePicker, build_system_prompt, build_user_prompt, clean_script, talkover_budgets
from .tts import TTSProvider, build_tts, write_wav
from .voices import Voice, VoiceLibrary

log = logging.getLogger("rj")

AUDIO_NAME = re.compile(r"^[0-9a-f]{32}\.wav$")
#: How long a segment request waits for a still-loading TTS model.
TTS_LOAD_WAIT_S = 120


@dataclass
class TTSRuntime:
    """Holds the TTS provider and its loading state.

    The model is loaded in the background so the HTTP server is reachable
    immediately; requests that need audio wait on ``ready``.
    """

    provider: TTSProvider | None
    state: str = "disabled"  # disabled | loading | ready | error
    error: str | None = None
    ready: asyncio.Event = field(default_factory=asyncio.Event)
    # One worker thread = one GPU job at a time (and torch isn't re-entrant).
    executor: ThreadPoolExecutor = field(default_factory=lambda: ThreadPoolExecutor(max_workers=1, thread_name_prefix="tts"))

    async def run(self, fn, *args):
        return await asyncio.get_running_loop().run_in_executor(self.executor, fn, *args)


class App:
    """Application services, created once in the FastAPI lifespan."""

    def __init__(self, settings: Settings, client: httpx.AsyncClient, llm: FallbackChain | None = None,
                 tts: TTSProvider | None = None, grounder: Grounder | None = None) -> None:
        self.settings = settings
        self.client = client
        self.grounder = grounder if grounder is not None else (Grounder(settings, client) if settings.grounding_enabled else None)
        self.llm = llm or build_chain(settings, client)
        self.tts = TTSRuntime(provider=tts)
        self.styles = StylePicker()
        self.voices = VoiceLibrary(settings.resolve_path(settings.voices_dir), settings.tts_default_voice)
        self.audio_dir = settings.resolve_path(settings.audio_dir)
        self.audio_dir.mkdir(parents=True, exist_ok=True)

    async def start_tts(self) -> None:
        """Load the TTS model in the background (doesn't block startup)."""
        rt = self.tts
        if rt.provider is None:
            rt.state = "disabled"
            return
        rt.state = "loading"
        try:
            await rt.run(rt.provider.load)
            rt.state = "ready"
            default = self.voices.resolve(None)
            if default.path is not None:  # warm the default voice so the first segment is fast
                try:
                    await rt.run(rt.provider.prepare_voice, default)
                except ValueError as exc:
                    log.warning("Default voice %r is unusable (%s) - using the built-in voice", default.id, exc)
        except Exception as exc:  # noqa: BLE001 - report it via /health, keep serving text
            rt.state, rt.error = "error", f"{type(exc).__name__}: {exc}"
            log.exception("TTS failed to load - segments will be text-only (browser speech fallback)")
        finally:
            rt.ready.set()

    @property
    def tts_variant(self) -> str | None:
        """'turbo' / 'standard' when TTS is configured, else None."""
        return getattr(self.tts.provider, "variant", None)

    async def tts_ready(self) -> bool:
        """Wait (bounded) for a still-loading model; True if TTS can be used."""
        rt = self.tts
        if rt.provider is None:
            return False
        if not rt.ready.is_set():
            try:
                await asyncio.wait_for(rt.ready.wait(), timeout=TTS_LOAD_WAIT_S)
            except asyncio.TimeoutError:
                return False
        return rt.state == "ready"

    async def synthesize_to_file(self, text: str, voice: Voice | None = None,
                                 params: dict | None = None) -> tuple[str, int] | None:
        """Voice ``text`` into a new WAV; returns ``(clip_id, duration_ms)`` or None if TTS is unavailable."""
        if not await self.tts_ready():
            return None
        rt = self.tts
        samples, sample_rate = await rt.run(rt.provider.synthesize, text, voice, params)
        clip_id = uuid.uuid4().hex
        await asyncio.to_thread(write_wav, self.audio_dir / f"{clip_id}.wav", samples, sample_rate)
        self._prune_audio()
        return clip_id, int(len(samples) / sample_rate * 1000)

    def _prune_audio(self) -> None:
        """Keep only the newest ``AUDIO_KEEP`` clips."""
        clips = sorted(self.audio_dir.glob("*.wav"), key=lambda p: p.stat().st_mtime, reverse=True)
        for old in clips[self.settings.audio_keep:]:
            old.unlink(missing_ok=True)

    async def facts(self, req: SegmentRequest) -> tuple[TrackFacts | None, TrackFacts | None]:
        """Facts for (next song, song that ended) - fetched concurrently."""
        if self.grounder is None:
            return None, None
        nxt = req.upcoming[0] if req.upcoming else None
        tasks = [
            self.grounder.facts_for(nxt) if nxt else _none(),
            # Artist bio for the ending song is rarely useful - skip it to save requests.
            self.grounder.facts_for(req.current, include_artist=False) if req.current else _none(),
        ]
        facts_next, facts_current = await asyncio.gather(*tasks)
        return facts_next, facts_current


async def _none():
    return None


def create_app(services: App | None = None) -> FastAPI:
    """Build the FastAPI app. Tests pass pre-built ``services``."""
    settings = services.settings if services else get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if services is not None:
            app.state.rj = services
            yield
            return
        client = httpx.AsyncClient(headers={"User-Agent": settings.user_agent}, timeout=10, follow_redirects=True)
        rj = App(settings, client, tts=build_tts(settings))
        app.state.rj = rj
        loader = asyncio.create_task(rj.start_tts())
        log.info("SpotifyRJ server %s listening on http://%s:%s", __version__, settings.host, settings.port)
        try:
            yield
        finally:
            loader.cancel()
            rj.tts.executor.shutdown(wait=False, cancel_futures=True)
            await client.aclose()

    app = FastAPI(title="SpotifyRJ companion server", version=__version__, lifespan=lifespan)
    # CORS: the extension runs on https://xpui.app.spotify.com and calls this
    # localhost server. allow_private_network answers Chromium's "Private
    # Network Access" preflight (public origin -> loopback address).
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
        allow_headers=["*"],
        allow_private_network=True,
    )

    @app.get("/health")
    async def health(request: Request) -> dict:
        rj: App = request.app.state.rj
        tts = rj.tts
        return {
            "status": "ok",
            "version": __version__,
            "llm": await rj.llm.status(),
            "tts": {"state": tts.state, "error": tts.error, **(tts.provider.status() if tts.provider and tts.state == "ready" else {})},
            "grounding": {"enabled": rj.grounder is not None, "lastfm": bool(rj.grounder and rj.grounder.lastfm)},
        }

    @app.post("/segment", response_model=SegmentResponse)
    async def segment(req: SegmentRequest, request: Request) -> SegmentResponse:
        """Write and voice one talk-break.

        Normal mode returns one clip (``audio_url``). Talk-over mode (``req.talkover``
        set) returns two separately voiced ``parts`` - "outro" over the end of the
        current song and "intro" over the next song's intro - sized to the windows
        the extension measured. If the LLM doesn't produce two parts, the response
        silently degrades to normal mode (``parts`` = null).
        """
        rj: App = request.app.state.rj
        timings: dict[str, int] = {}
        t0 = time.perf_counter()

        facts_next, facts_current = await rj.facts(req)
        timings["grounding"] = _ms(t0)

        style = rj.styles.pick(req, facts_next)
        talkover = req.talkover is not None
        budgets = talkover_budgets(req.talkover, bool(req.upcoming)) if talkover else None
        prompt = build_user_prompt(req, style, facts_next, facts_current, budgets=budgets)

        # Expression: the LLM always returns a mood; it shapes the voice only when enabled.
        expressive = rj.settings.tts_expressive if req.expressive is None else req.expressive
        variant = rj.tts_variant
        sound_tags = expressive and rj.settings.tts_sound_tags and variant == "turbo"
        keep_tags = expression.SOUND_TAGS if sound_tags else ()
        system = build_system_prompt(rj.settings, sound_tags=sound_tags, talkover=talkover)
        log.debug("LLM prompt:\n%s", prompt)

        t1 = time.perf_counter()
        try:
            raw, llm_used = await rj.llm.generate(system, prompt, json_schema=expression.output_schema(talkover))
        except LLMError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        timings["llm"] = _ms(t1)

        def clean(text: str, cap: int) -> str:
            return clean_script(text, cap, speaker_names=(rj.settings.rj_name,), keep_tags=keep_tags)

        # --- Parse into one script, or two talk-over parts ------------------------
        texts: list[tuple[str, str, int]] = []  # (part name, tts text, word budget)
        parsed = expression.parse_talkover(raw) if talkover else None
        if parsed is not None:
            outro_raw, intro_raw, raw_mood = parsed
            outro_budget, intro_budget = budgets
            # Allow a little overrun; the extension absorbs it with a short silent gap.
            texts.append(("outro", clean(outro_raw, round(outro_budget * 1.3) + 2), outro_budget))
            if intro_budget and intro_raw.strip():
                texts.append(("intro", clean(intro_raw, round(intro_budget * 1.3) + 2), intro_budget))
        else:
            if talkover:
                log.warning("LLM didn't return outro/intro parts - falling back to a single script")
            raw_script, raw_mood = expression.parse_llm_output(raw)
            texts.append(("script", clean(raw_script, rj.settings.rj_max_words), rj.settings.rj_max_words))

        mood = expression.normalize_mood(raw_mood)
        tts_text = " ".join(t for _, t, _ in texts if t)
        script = expression.strip_tags(tts_text)
        params = expression.tts_params(mood if expressive else None, variant, rj.settings)
        voice = rj.voices.resolve(req.voice)
        for name, text, budget in texts:
            log.info("[%s | %s | voice %s via %s] %s(%d/%d words) %s", style.value, mood, voice.id, llm_used,
                     "" if name == "script" else f"{name} ", len(expression.strip_tags(text).split()), budget, text)

        # --- Voice each piece -------------------------------------------------------
        clips: list[tuple[str, int] | None] = []
        if req.synthesize:
            t2 = time.perf_counter()
            for _, text, _ in texts:
                try:
                    clips.append(await rj.synthesize_to_file(text, voice, params) if text else None)
                except Exception:  # noqa: BLE001 - text-only response is still useful
                    log.exception("TTS synthesis failed")
                    clips.append(None)
            timings["tts"] = _ms(t2)
        else:
            clips = [None] * len(texts)

        def url(clip: tuple[str, int] | None) -> str | None:
            return str(request.url_for("audio", filename=f"{clip[0]}.wav")) if clip else None

        tts_used = rj.tts.provider.name if any(clips) else None
        parts = None
        audio_url = None
        if parsed is not None:
            parts = [
                SegmentPart(name=name, script=expression.strip_tags(text), tts_text=text, word_budget=budget,
                            audio_url=url(clip), duration_ms=clip[1] if clip else None)
                for (name, text, budget), clip in zip(texts, clips)
            ]
        else:
            audio_url = url(clips[0])

        timings["total"] = _ms(t0)
        used_facts = [*(facts_next.facts if facts_next else []), *(facts_current.facts if facts_current else [])]
        return SegmentResponse(
            id=uuid.uuid4().hex, script=script, tts_text=tts_text, style=style, mood=mood, voice=voice.id,
            tts_params=params, audio_url=audio_url, llm_provider=llm_used, tts_provider=tts_used,
            facts_used=used_facts, timings_ms=timings, parts=parts,
        )

    @app.post("/tts", response_model=SpeakResponse)
    async def tts(req: SpeakRequest, request: Request) -> SpeakResponse:
        rj: App = request.app.state.rj
        if req.voice and rj.voices.get(req.voice) is None:
            raise HTTPException(status_code=404, detail=f"Unknown voice {req.voice!r}")
        if req.mood is not None and req.mood not in expression.MOODS:
            raise HTTPException(status_code=422, detail=f"Unknown mood {req.mood!r}; known: {', '.join(expression.MOODS)}")
        variant = rj.tts_variant
        # Tags only mean something to Turbo; other models would read them out loud.
        text = req.text if variant == "turbo" else expression.strip_tags(req.text)
        params = expression.tts_params(req.mood, variant, rj.settings)
        try:
            result = await rj.synthesize_to_file(text, rj.voices.resolve(req.voice), params)
        except ValueError as exc:  # unusable voice clip
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if not result:
            raise HTTPException(status_code=503, detail=f"TTS unavailable (state: {rj.tts.state}, {rj.tts.error or ''})")
        clip_id, duration = result
        return SpeakResponse(id=clip_id, audio_url=str(request.url_for("audio", filename=f"{clip_id}.wav")),
                             duration_ms=duration)

    @app.get("/voices", response_model=VoicesResponse)
    async def list_voices(request: Request) -> VoicesResponse:
        rj: App = request.app.state.rj
        return VoicesResponse(
            default=rj.voices.resolve(None).id,
            voices=[VoiceInfo(**v.to_api()) for v in rj.voices.all()],
            moods=expression.moods_for_api(),
            tts_model=rj.tts_variant,
            expressive_default=rj.settings.tts_expressive,
            sound_tags=list(expression.SOUND_TAGS) if rj.tts_variant == "turbo" else [],
        )

    @app.post("/voices", response_model=VoiceInfo)
    async def upload_voice(request: Request, file: UploadFile = File(...), name: str = Form("")) -> VoiceInfo:
        """Add a reference clip as a new voice (validated by the TTS model when it's loaded)."""
        rj: App = request.app.state.rj
        limit = rj.settings.voice_upload_max_mb * 1024 * 1024
        data = await file.read(limit + 1)
        if len(data) > limit:
            raise HTTPException(status_code=413, detail=f"Clip is larger than {rj.settings.voice_upload_max_mb} MB")
        if not data:
            raise HTTPException(status_code=400, detail="Empty file")
        try:
            voice = rj.voices.save(name, file.filename or "voice.wav", data)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if rj.tts.state == "ready":
            try:
                await rj.tts.run(rj.tts.provider.prepare_voice, voice)
            except ValueError as exc:
                rj.voices.delete(voice)
                raise HTTPException(status_code=400, detail=str(exc)) from exc
        log.info("Added voice %r (%s)", voice.id, voice.path.name)
        return VoiceInfo(**voice.to_api())

    @app.delete("/voices/{voice_id}")
    async def delete_voice(voice_id: str, request: Request) -> dict:
        rj: App = request.app.state.rj
        voice = rj.voices.get(voice_id)
        if voice is None:
            raise HTTPException(status_code=404, detail=f"Unknown voice {voice_id!r}")
        if voice.path is None:
            raise HTTPException(status_code=400, detail="The built-in voice can't be deleted")
        rj.voices.delete(voice)
        return {"deleted": voice.id}

    @app.get("/audio/{filename}", name="audio")
    async def audio(filename: str, request: Request) -> FileResponse:
        rj: App = request.app.state.rj
        if not AUDIO_NAME.match(filename):
            raise HTTPException(status_code=400, detail="bad file name")
        path: Path = rj.audio_dir / filename
        if not path.exists():
            raise HTTPException(status_code=404, detail="clip expired or unknown")
        return FileResponse(path, media_type="audio/wav")

    return app


def _ms(start: float) -> int:
    return int((time.perf_counter() - start) * 1000)


def _configure_logging() -> None:
    level = getattr(logging, get_settings().log_level.upper(), logging.INFO)
    logging.basicConfig(level=level, format="%(asctime)s %(levelname)-7s %(name)s: %(message)s", datefmt="%H:%M:%S")
    # httpx logs every request at INFO, which is noisy.
    logging.getLogger("httpx").setLevel(max(level, logging.WARNING))


_configure_logging()
#: ASGI entry point for ``uvicorn rj.main:app``.
app = create_app()
