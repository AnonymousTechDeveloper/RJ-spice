"""Wikipedia lookups (free, no API key).

Strategy (cheapest first):

1. Try likely article titles directly with the REST ``page/summary``
   endpoint, which is edge-cached and rarely rate-limited:
   ``"Song (Artist song)"``, ``"Song (song)"``, ``"Song"`` /
   ``"Artist (band)"``, ``"Artist (singer)"``, ``"Artist"`` ...
2. Only if none fits, use the MediaWiki search API (stricter rate limits -
   Wikimedia asks for a User-Agent with contact info, see ``HTTP_CONTACT``).

A page only counts if it is a normal article (not a disambiguation page),
mentions the artist, and reads like a music article.
"""

from __future__ import annotations

import asyncio
import logging
import time
from urllib.parse import quote

import httpx

from .normalize import clean_title, first_sentences, loose_key, titles_match

log = logging.getLogger(__name__)

_MUSIC_WORDS = ("song", "single", "album", "singer", "band", "rapper", "musician",
                "record", "music", "track", "composer", "producer", "duo", "group", "dj")


_ARTIST_WORDS = ("singer", "band", "rapper", "musician", "songwriter", "composer", "vocalist",
                 "music producer", "record producer", "disc jockey", " dj", "musical duo", "musical group")


def _is_music(text: str) -> bool:
    lowered = text.lower()
    return any(word in lowered for word in _MUSIC_WORDS)


def _is_artist(text: str) -> bool:
    """Stricter check for artist pages (avoids e.g. 'Queen' the monarch)."""
    lowered = text.lower()
    return any(word in lowered for word in _ARTIST_WORDS)


class WikipediaThrottled(RuntimeError):
    """Raised while we're backing off after a 429 from Wikipedia."""


class Wikipedia:
    """Fetches lead-paragraph summaries for songs and artists.

    Requests are serialized with a small gap, and a 429 puts the whole client
    on cooldown (``Retry-After`` or 60 s) so we back off instead of hammering.
    """

    MIN_INTERVAL_S = 0.2

    def __init__(self, client: httpx.AsyncClient, lang: str = "en") -> None:
        self.client = client
        self.base = f"https://{lang}.wikipedia.org"
        self._lock = asyncio.Lock()
        self._last_call = 0.0
        self._cooldown_until = 0.0

    async def _get(self, url: str, **kwargs) -> httpx.Response:
        async with self._lock:
            if time.monotonic() < self._cooldown_until:
                raise WikipediaThrottled("Wikipedia rate limit - backing off")
            wait = self.MIN_INTERVAL_S - (time.monotonic() - self._last_call)
            if wait > 0:
                await asyncio.sleep(wait)
            resp = await self.client.get(url, **kwargs)
            self._last_call = time.monotonic()
            if resp.status_code == 429:
                retry = resp.headers.get("retry-after", "")
                self._cooldown_until = time.monotonic() + (float(retry) if retry.isdigit() else 60.0)
                raise WikipediaThrottled("Wikipedia answered 429 Too Many Requests")
            return resp

    async def _summary(self, page_title: str) -> dict | None:
        """REST summary of a page, or None if it doesn't exist."""
        url = f"{self.base}/api/rest_v1/page/summary/{quote(page_title.replace(' ', '_'), safe='')}"
        resp = await self._get(url)
        if resp.status_code == 404:
            return None
        resp.raise_for_status()
        data = resp.json()
        return data if data.get("type") == "standard" else None  # skip disambiguation pages

    async def _search(self, query: str, limit: int = 5) -> list[str]:
        resp = await self._get(
            f"{self.base}/w/api.php",
            params={"action": "query", "list": "search", "srsearch": query,
                    "srlimit": limit, "format": "json", "srprop": ""},
        )
        resp.raise_for_status()
        return [hit["title"] for hit in resp.json().get("query", {}).get("search", [])]

    async def _first_matching(self, titles: list[str], accept) -> str | None:
        for title in dict.fromkeys(titles):  # de-duplicate, keep order
            summary = await self._summary(title)
            if summary and accept(summary.get("extract", "")):
                return summary["extract"]
        return None

    async def song_summary(self, title: str, artist: str) -> str | None:
        """Lead paragraph of the song's article, if a convincing match exists."""
        song = clean_title(title)

        def accept(extract: str) -> bool:
            return loose_key(artist) in loose_key(extract) and _is_music(extract)

        extract = await self._first_matching([f"{song} ({artist} song)", f"{song} (song)", song], accept)
        if extract is None:
            hits = [p for p in await self._search(f'"{song}" {artist} song') if titles_match(p.split(" (")[0], song)]
            extract = await self._first_matching(hits[:3], accept)
        return first_sentences(extract, 600) if extract else None

    async def artist_summary(self, artist: str) -> str | None:
        """Lead paragraph of the artist's article."""
        # Qualified titles first: a bare name ("Queen", "Nirvana") is often another topic.
        candidates = [f"{artist} ({kind})" for kind in ("band", "singer", "musician", "rapper")] + [artist]
        extract = await self._first_matching(candidates, _is_artist)
        if extract is None:
            hits = [p for p in await self._search(f'"{artist}" musician OR band OR singer', 3)
                    if loose_key(p.split(" (")[0]) == loose_key(artist)]
            extract = await self._first_matching(hits, _is_artist)
        return first_sentences(extract, 450) if extract else None
