"""Unit tests for text helpers: title normalization, script cleaning, chunking, style picking."""

import random

from rj.grounding import TrackFacts
from rj.grounding.normalize import clean_title, first_sentences, titles_match
from rj.models import PlaybackContext, SegmentRequest, SegmentStyle, Track
from rj.prompts import StylePicker, build_user_prompt, clean_script
from rj.tts.base import chunk_text


def test_clean_title_strips_decorations():
    assert clean_title("Bohemian Rhapsody - Remastered 2011") == "Bohemian Rhapsody"
    assert clean_title("Lean On (feat. MØ & DJ Snake)") == "Lean On"
    assert clean_title("Song [with Someone] - Live") == "Song"
    assert clean_title("(Intro)") == "(Intro)"  # never empty


def test_titles_match():
    assert titles_match("Smells Like Teen Spirit", "Smells Like Teen Spirit (song)")
    assert not titles_match("Yesterday", "Let It Be")


def test_first_sentences():
    text = "One. Two is longer. Three is the longest sentence here."
    assert first_sentences(text, 20) == "One. Two is longer."


def test_clean_script_removes_noise():
    raw = '**RJ:** "Ooh, what a tune! 🎸 [laughs] *music swells* Up next: Nirvana."'
    assert clean_script(raw, 50) == "Ooh, what a tune! Up next: Nirvana."


def test_clean_script_strips_rj_name_label():
    assert clean_script("Nova: Here we go.", 50, speaker_names=("Nova",)) == "Here we go."


def test_clean_script_word_cap_prefers_sentence_end():
    raw = "This is sentence one here. And this second sentence keeps going on and on forever."
    assert clean_script(raw, 8) == "This is sentence one here."


def test_chunk_text_respects_limit():
    text = "Short one. " * 30
    chunks = chunk_text(text, 50)
    assert all(len(c) <= 50 for c in chunks)
    assert " ".join(chunks).split() == text.split()


def _req(**kw) -> SegmentRequest:
    base = dict(current=Track(uri="a", name="A", artists=["X"]),
                upcoming=[Track(uri="b", name="B", artists=["Y"])])
    base.update(kw)
    return SegmentRequest(**base)


def test_style_picker_rules():
    picker = StylePicker(random.Random(1))
    assert picker.pick(_req(upcoming=[]), None) == SegmentStyle.outro
    assert picker.pick(_req(style=SegmentStyle.intro), None) == SegmentStyle.intro
    # Without facts or context, only mood/intro are possible.
    for _ in range(20):
        assert picker.pick(_req(), TrackFacts(uri="b")) in {SegmentStyle.mood, SegmentStyle.intro}


def test_style_picker_never_repeats():
    picker = StylePicker(random.Random(7))
    req = _req(context=PlaybackContext(type="playlist", name="Chill"))
    facts = TrackFacts(uri="b", facts=["fact"])
    styles = [picker.pick(req, facts) for _ in range(50)]
    assert all(a != b for a, b in zip(styles, styles[1:]))


def test_user_prompt_contains_everything():
    req = _req(context=PlaybackContext(type="playlist", name="Chill Vibes"), local_time="Monday 23:10")
    facts = TrackFacts(uri="b", facts=["B was released in 1999."])
    prompt = build_user_prompt(req, SegmentStyle.fact, facts, None)
    for needle in ['"A" by X', '"B" by Y', "Chill Vibes", "Monday 23:10", "released in 1999"]:
        assert needle in prompt
