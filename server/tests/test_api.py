"""API tests with fake LLM/TTS providers (no network, no GPU)."""

from __future__ import annotations

import httpx
import numpy as np
import pytest
from fastapi.testclient import TestClient

from rj.config import Settings
from rj.llm import FallbackChain, LLMError
from rj.main import App, create_app


class FakeLLM:
    def __init__(self, name: str, reply: str | None):
        self.name, self.reply, self.calls = name, reply, 0

    async def generate(self, system, prompt, json_schema=None):
        self.calls += 1
        self.last_system = system
        if self.reply is None:
            raise LLMError("boom")
        return self.reply, self.name

    async def status(self):
        return {"provider": self.name}


class FakeTTS:
    name = "fake-tts"
    variant = "turbo"

    def __init__(self):
        self.calls = []

    def load(self):
        pass

    def prepare_voice(self, voice):
        if voice.path is not None and voice.path.read_bytes() == b"bad":
            raise ValueError("Voice clip rejected: Audio prompt must be longer than 5 seconds!")

    def synthesize(self, text, voice=None, params=None):
        self.calls.append((text, voice.id if voice else None, params))
        return np.zeros(2400, dtype=np.float32), 24000

    def status(self):
        return {"provider": self.name}


@pytest.fixture
def make_client(tmp_path):
    def _make(llms, tts="fake"):
        tts = FakeTTS() if tts == "fake" else tts
        settings = Settings(_env_file=None, grounding_enabled=False, audio_dir=str(tmp_path / "audio"),
                            voices_dir=str(tmp_path / "voices"), rj_max_words=40)
        services = App(settings, httpx.AsyncClient(), llm=FallbackChain(llms), tts=tts)
        client = TestClient(create_app(services))
        client.__enter__()
        client.portal.call(services.start_tts)
        return client

    return _make


BODY = {
    "current": {"uri": "spotify:track:1", "name": "Song A", "artists": ["Artist A"]},
    "upcoming": [{"uri": "spotify:track:2", "name": "Song B", "artists": ["Artist B"]}],
    "context": {"type": "playlist", "name": "Test Mix"},
}


def test_segment_returns_script_and_audio(make_client):
    client = make_client([FakeLLM("fake-llm", "RJ: Coming up, Song B! 🎶")])
    res = client.post("/segment", json=BODY)
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["script"] == "Coming up, Song B!"
    assert data["llm_provider"] == "fake-llm"
    assert data["tts_provider"] == "fake-tts"
    audio = client.get(data["audio_url"])
    assert audio.status_code == 200 and audio.content[:4] == b"RIFF"


def test_fallback_chain_uses_second_provider(make_client):
    broken, backup = FakeLLM("broken", None), FakeLLM("backup", "Here comes Song B.")
    client = make_client([broken, backup])
    data = client.post("/segment", json=BODY).json()
    assert data["llm_provider"] == "backup" and broken.calls == 1


def test_all_llms_failing_returns_503(make_client):
    client = make_client([FakeLLM("broken", None)])
    assert client.post("/segment", json=BODY).status_code == 503


def test_text_only_when_tts_disabled(make_client):
    client = make_client([FakeLLM("fake-llm", "Hello there.")], tts=None)
    data = client.post("/segment", json=BODY).json()
    assert data["audio_url"] is None and data["script"] == "Hello there."
    assert client.post("/tts", json={"text": "hi"}).status_code == 503


def test_audio_rejects_path_traversal(make_client):
    client = make_client([FakeLLM("fake-llm", "x")])
    assert client.get("/audio/..%2Fsecrets.wav").status_code in (400, 404)
    assert client.get("/audio/notahexname.wav").status_code == 400


def test_health_and_cors_preflight(make_client):
    client = make_client([FakeLLM("fake-llm", "x")])
    health = client.get("/health").json()
    assert health["tts"]["state"] == "ready"
    pre = client.options("/segment", headers={
        "Origin": "https://xpui.app.spotify.com",
        "Access-Control-Request-Method": "POST",
        "Access-Control-Request-Private-Network": "true",
    })
    assert pre.status_code == 200
    assert pre.headers.get("access-control-allow-private-network") == "true"


def test_gemini_thinking_config_per_generation():
    from rj.llm.gemini import thinking_kwargs

    assert thinking_kwargs("gemini-2.5-flash")["thinking_config"].thinking_budget == 0
    cfg = thinking_kwargs("gemini-3.5-flash-lite")["thinking_config"]
    assert cfg.thinking_budget is None and str(cfg.thinking_level).lower().endswith("minimal")


async def test_gemini_overload_backoff_escalates(monkeypatch):
    """Consecutive 503s double a model's cooldown; the next model answers meanwhile."""
    from google.genai import errors

    from rj.llm import gemini as g

    class Resp:
        text = '{"mood":"warm","script":"Hi."}'

    calls = []

    class Models:
        async def generate_content(self, model, contents, config):
            calls.append(model)
            if model == "busy":
                raise errors.ServerError(503, {"error": {"message": "high demand"}})
            return Resp()

    provider = g.GeminiProvider(Settings(_env_file=None, gemini_models="busy,ok"))
    provider._client = type("C", (), {"aio": type("A", (), {"models": Models()})()})()
    clock = [1000.0]
    monkeypatch.setattr(g.time, "time", lambda: clock[0])

    waits = []
    for _ in range(3):
        _, used = await provider.generate("s", "p")
        assert used == "gemini:ok"
        waits.append(provider._cooldown_until["busy"] - clock[0])
        clock[0] = provider._cooldown_until["busy"] + 1  # let the cooldown expire
    assert waits == [30, 60, 120]
