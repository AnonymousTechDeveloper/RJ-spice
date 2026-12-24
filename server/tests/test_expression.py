"""Mood-driven expression and the voice library (fake TTS, no GPU)."""

import pytest

from rj.config import Settings
from rj.expression import parse_llm_output, strip_tags, tts_params
from rj.prompts import build_system_prompt, clean_script

from .test_api import BODY, FakeLLM, FakeTTS, make_client  # noqa: F401  (fixture re-export)

S = Settings(_env_file=None)


def test_parse_llm_output_variants():
    assert parse_llm_output('{"mood": "chill", "script": "Easy now."}') == ("Easy now.", "chill")
    assert parse_llm_output('```json\n{"mood":"Dramatic","script":"Big one."}\n```') == ("Big one.", "dramatic")
    assert parse_llm_output('Sure! {"mood": "warm", "script": "Hi."} hope that helps') == ("Hi.", "warm")
    assert parse_llm_output("Just plain text.") == ("Just plain text.", None)


def test_clean_script_keeps_only_allowed_tags():
    raw = "[happy] Ha, what a tune [chuckle]! [music swells] Up next [laugh] [sigh] [gasp] Nirvana."
    out = clean_script(raw, 50, keep_tags=("[chuckle]", "[laugh]", "[sigh]", "[gasp]"))
    assert out == "Ha, what a tune [chuckle]! Up next [laugh] Nirvana."  # max 2 cues, others dropped
    assert clean_script(raw, 50) == "Ha, what a tune! Up next Nirvana."
    assert strip_tags(out) == "Ha, what a tune! Up next Nirvana."


def test_tts_params_per_model():
    assert tts_params("dramatic", "turbo", S) == {"prefix": "[dramatic]", "temperature": 0.8}
    std = tts_params("dramatic", "standard", S)
    assert std["exaggeration"] > 0.9 and std["cfg_weight"] < 0.5 and std["prefix"] == ""
    assert tts_params(None, "turbo", S) == {"prefix": "", "temperature": S.tts_temperature}


def test_system_prompt_mentions_moods_and_tags():
    with_tags = build_system_prompt(S, sound_tags=True)
    assert '"mood"' in with_tags and "dramatic" in with_tags and "[chuckle]" in with_tags
    assert "[chuckle]" not in build_system_prompt(S, sound_tags=False)


def test_segment_applies_mood_and_keeps_cues(make_client):
    reply = '{"mood": "dramatic", "script": "RJ: Brace yourselves [chuckle], here comes Song B! [music]"}'
    tts = FakeTTS()
    client = make_client([FakeLLM("fake-llm", reply)], tts=tts)
    data = client.post("/segment", json=BODY).json()
    assert data["mood"] == "dramatic"
    assert data["tts_text"] == "Brace yourselves [chuckle], here comes Song B!"
    assert data["script"] == "Brace yourselves, here comes Song B!"
    assert data["tts_params"]["prefix"] == "[dramatic]"
    assert tts.calls[-1][2]["prefix"] == "[dramatic]"


def test_segment_expression_off(make_client):
    reply = '{"mood": "dramatic", "script": "Here comes Song B [chuckle]."}'
    tts = FakeTTS()
    client = make_client([FakeLLM("fake-llm", reply)], tts=tts)
    data = client.post("/segment", json={**BODY, "expressive": False}).json()
    assert data["tts_params"]["prefix"] == "" and "[chuckle]" not in data["tts_text"]


def test_unknown_mood_falls_back_to_warm(make_client):
    client = make_client([FakeLLM("fake-llm", '{"mood": "furious", "script": "Hi."}')])
    assert client.post("/segment", json=BODY).json()["mood"] == "warm"


def test_voice_upload_list_use_delete(make_client):
    tts = FakeTTS()
    client = make_client([FakeLLM("fake-llm", '{"mood":"warm","script":"Hi."}')], tts=tts)
    voices = client.get("/voices").json()
    assert voices["default"] == "builtin" and [v["id"] for v in voices["voices"]] == ["builtin"]
    assert "chill" in [m["name"] for m in voices["moods"]] and voices["tts_model"] == "turbo"

    up = client.post("/voices", files={"file": ("my clip.wav", b"RIFFfake", "audio/wav")}, data={"name": "Late Night Host"})
    assert up.status_code == 200, up.text
    assert up.json() == {"id": "late-night-host", "name": "Late Night Host", "builtin": False}

    client.post("/segment", json={**BODY, "voice": "late-night-host"})
    assert tts.calls[-1][1] == "late-night-host"
    assert client.post("/tts", json={"text": "Hey [laugh]", "voice": "late-night-host", "mood": "chill"}).status_code == 200
    assert tts.calls[-1] == ("Hey [laugh]", "late-night-host", {"prefix": "[narration]", "temperature": 0.7})

    assert client.delete("/voices/late-night-host").json() == {"deleted": "late-night-host"}
    assert client.delete("/voices/builtin").status_code == 400


@pytest.mark.parametrize("filename,content,status", [
    ("clip.txt", b"x", 400),          # wrong type
    ("short.wav", b"bad", 400),       # rejected by the TTS model (too short)
])
def test_voice_upload_rejections(make_client, filename, content, status):
    client = make_client([FakeLLM("fake-llm", "x")])
    res = client.post("/voices", files={"file": (filename, content)}, data={"name": "x"})
    assert res.status_code == status
    assert [v["id"] for v in client.get("/voices").json()["voices"]] == ["builtin"]  # nothing left behind


def test_tts_rejects_unknown_voice_and_mood(make_client):
    client = make_client([FakeLLM("fake-llm", "x")])
    assert client.post("/tts", json={"text": "hi", "voice": "nope"}).status_code == 404
    assert client.post("/tts", json={"text": "hi", "mood": "nope"}).status_code == 422
