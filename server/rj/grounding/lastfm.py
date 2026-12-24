"""Last.fm lookups (free API key required: https://www.last.fm/api/account/create).

Optional: only used when ``LASTFM_API_KEY`` is set. Provides a short wiki
blurb, listener counts and community tags.
"""

from __future__ import annotations

import re

import httpx

from .normalize import clean_title, first_sentences

API = "https://ws.audioscrobbler.com/2.0/"
_HTML = re.compile(r"<[^>]+>")
_READ_MORE = re.compile(r"Read more on Last\.fm.*$", re.IGNORECASE | re.DOTALL)


class LastFm:
    """Fetches track info from Last.fm."""

    def __init__(self, client: httpx.AsyncClient, api_key: str) -> None:
        self.client = client
        self.api_key = api_key

    async def facts(self, title: str, artist: str) -> list[str]:
        resp = await self.client.get(API, params={
            "method": "track.getInfo", "api_key": self.api_key, "artist": artist,
            "track": clean_title(title), "autocorrect": 1, "format": "json",
        })
        resp.raise_for_status()
        track = resp.json().get("track")
        if not track:
            return []

        facts: list[str] = []
        listeners = int(track.get("listeners") or 0)
        if listeners >= 10_000:
            facts.append(f"It has about {_round_count(listeners)} listeners on Last.fm.")
        tags = [t["name"] for t in track.get("toptags", {}).get("tag", [])][:4]
        if tags:
            facts.append("Last.fm listeners tag it as: " + ", ".join(tags) + ".")
        summary = track.get("wiki", {}).get("summary", "")
        summary = _READ_MORE.sub("", _HTML.sub("", summary)).strip()
        if len(summary) > 40:
            facts.append(first_sentences(summary, 400))
        return facts


def _round_count(n: int) -> str:
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f} million".replace(".0 ", " ")
    return f"{n // 1000} thousand"
