"""Grounding tests with mocked HTTP (respx) - no network."""

import httpx
import respx

from rj.config import Settings
from rj.grounding import Grounder
from rj.grounding.musicbrainz import MusicBrainz
from rj.grounding.wikipedia import Wikipedia
from rj.models import Track

WIKI = "https://en.wikipedia.org/api/rest_v1/page/summary/"


def _rg(title, date, score=100, secondary=None, artist="Nirvana"):
    return {"title": title, "score": score, "primary-type": "Single", "first-release-date": date,
            "secondary-types": secondary or [], "artist-credit": [{"name": artist}]}


@respx.mock
async def test_musicbrainz_picks_original_single():
    respx.get("https://musicbrainz.org/ws/2/release-group").respond(json={"release-groups": [
        _rg("Smells Like Teen Spirit", "1996", secondary=["Live"]),  # live single: ignored
        _rg("Smells Like Teen Spirit 2003", "2003"),                 # different title: ignored
        _rg("Smells Like Teen Spirit", "1991-09-10"),
        _rg("Smells Like Teen Spirit", "1991-09-10", artist="Some Tribute Band"),  # wrong artist
    ]})
    async with httpx.AsyncClient() as client:
        facts = await MusicBrainz(client).facts("Smells Like Teen Spirit", "Nirvana")
    assert facts == ['"Smells Like Teen Spirit" by Nirvana was released as a single in September 1991.']


@respx.mock
async def test_wikipedia_skips_non_artist_pages():
    respx.get(WIKI + "Queen_%28band%29").respond(json={"type": "standard", "extract": "Queen are a British rock band."})
    async with httpx.AsyncClient() as client:
        assert await Wikipedia(client).artist_summary("Queen") == "Queen are a British rock band."


@respx.mock
async def test_wikipedia_song_requires_artist_mention():
    respx.get(WIKI + "Hello_%28Adele_song%29").respond(404)
    respx.get(WIKI + "Hello_%28song%29").respond(json={"type": "standard", "extract": "Hello is a song by Lionel Richie."})
    respx.get(WIKI + "Hello").respond(json={"type": "disambiguation", "extract": "Hello may refer to"})
    respx.get("https://en.wikipedia.org/w/api.php").respond(json={"query": {"search": []}})
    async with httpx.AsyncClient() as client:
        assert await Wikipedia(client).song_summary("Hello", "Adele") is None


@respx.mock
async def test_grounder_survives_failing_sources(tmp_path):
    respx.get(url__startswith="https://musicbrainz.org").respond(503)
    respx.get(url__startswith="https://en.wikipedia.org").respond(429)
    settings = Settings(_env_file=None, facts_cache_path=str(tmp_path / "c.json"))
    async with httpx.AsyncClient() as client:
        facts = await Grounder(settings, client).facts_for(Track(uri="spotify:track:1", name="X", artists=["Y"]))
    assert facts.empty
    assert not (tmp_path / "c.json").exists()  # failures are not cached
