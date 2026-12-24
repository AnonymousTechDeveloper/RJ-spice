"""Talk-over mode: two-part scripts sized to the music windows."""

from rj.expression import output_schema, parse_talkover
from rj.models import TalkOverWindows
from rj.prompts import talkover_budgets, word_budget

from .test_api import BODY, FakeLLM, FakeTTS, make_client  # noqa: F401  (fixture re-export)

TALK = {**BODY, "talkover": {"outro_ms": 8000, "intro_ms": 6000}}


def test_budgets():
    assert word_budget(8000) == 18 and word_budget(6000) == 13
    assert talkover_budgets(TalkOverWindows(outro_ms=8000, intro_ms=6000), True) == (18, 13)
    # Tiny windows still get a minimum; no next song = no intro part.
    assert talkover_budgets(TalkOverWindows(outro_ms=500, intro_ms=200), True) == (6, 3)
    assert talkover_budgets(TalkOverWindows(outro_ms=8000, intro_ms=6000), False) == (18, 0)


def test_schema_and_parse():
    assert output_schema(talkover=True)["required"] == ["mood", "outro", "intro"]
    assert parse_talkover('{"mood":"chill","outro":"What a ride.","intro":"Here is Song B."}') == (
        "What a ride.", "Here is Song B.", "chill")
    assert parse_talkover('{"mood":"chill","script":"single"}') is None


def test_segment_returns_two_timed_parts(make_client):
    reply = '{"mood": "energetic", "outro": "That was Song A [chuckle], what a finish.", "intro": "And now, Song B!"}'
    tts = FakeTTS()
    llm = FakeLLM("fake-llm", reply)
    client = make_client([llm], tts=tts)
    data = client.post("/segment", json=TALK).json()
    assert data["audio_url"] is None
    parts = data["parts"]
    assert [p["name"] for p in parts] == ["outro", "intro"]
    assert parts[0]["tts_text"] == "That was Song A [chuckle], what a finish." and parts[0]["word_budget"] == 18
    assert parts[1]["script"] == "And now, Song B!" and parts[1]["duration_ms"] == 100
    assert all(p["audio_url"] for p in parts)
    assert data["script"] == "That was Song A, what a finish. And now, Song B!"
    assert len(tts.calls) == 2 and tts.calls[0][2] == tts.calls[1][2]  # same voice settings for both parts
    assert "TALK-OVER MODE" in llm.last_system


def test_parts_are_capped_to_budget(make_client):
    long = " ".join(["word"] * 80) + "."
    client = make_client([FakeLLM("fake-llm", f'{{"mood":"warm","outro":"{long}","intro":"Song B."}}')])
    outro = client.post("/segment", json=TALK).json()["parts"][0]
    assert len(outro["script"].split()) <= round(18 * 1.3) + 2


def test_outro_only_when_queue_is_empty(make_client):
    client = make_client([FakeLLM("fake-llm", '{"mood":"warm","outro":"Thanks for listening.","intro":""}')])
    data = client.post("/segment", json={**TALK, "upcoming": []}).json()
    assert [p["name"] for p in data["parts"]] == ["outro"]


def test_falls_back_to_single_script(make_client):
    client = make_client([FakeLLM("fake-llm", '{"mood":"warm","script":"Just one part."}')])
    data = client.post("/segment", json=TALK).json()
    assert data["parts"] is None and data["audio_url"] and data["script"] == "Just one part."
