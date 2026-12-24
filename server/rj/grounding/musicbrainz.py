"""MusicBrainz lookups (free, no API key).

API docs: https://musicbrainz.org/doc/MusicBrainz_API
Etiquette: max ~1 request/second and a descriptive User-Agent. Anonymous
traffic is throttled globally, so 503 responses are common; we retry once
and otherwise give up quietly (grounding is best-effort).

Precision over recall: we only ask for **release groups of type Single**
matching the song. A release group's ``first-release-date`` is the original
release (not a reissue), which makes "released as a single in <Month Year>"
a fact we can state safely. Recording-level searches were tried and dropped:
popular songs have hundreds of recordings, and the earliest date among the
top results is often a reissue (e.g. "1994" for a 1991 song).
"""

from __future__ import annotations

import asyncio
import logging
import time

import httpx

from .normalize import clean_title, loose_key

log = logging.getLogger(__name__)

API = "https://musicbrainz.org/ws/2/release-group"


class MusicBrainz:
    """Finds the original single release date of a song."""

    def __init__(self, client: httpx.AsyncClient) -> None:
        self.client = client
        self._lock = asyncio.Lock()
        self._last_call = 0.0

    async def _throttle(self) -> None:
        """Ensure at least 1.1 s between requests (MusicBrainz rate limit)."""
        async with self._lock:
            wait = 1.1 - (time.monotonic() - self._last_call)
            if wait > 0:
                await asyncio.sleep(wait)
            self._last_call = time.monotonic()

    async def _get(self, params: dict) -> dict:
        for attempt in range(2):
            await self._throttle()
            resp = await self.client.get(API, params=params)
            if resp.status_code == 503 and attempt == 0:
                await asyncio.sleep(1.5)  # throttled - try once more
                continue
            resp.raise_for_status()
            return resp.json()
        return {}

    async def facts(self, title: str, artist: str) -> list[str]:
        """Return e.g. ``['"Blinding Lights" by The Weeknd was released as a single in November 2019.']``."""
        song = clean_title(title)
        query = f'releasegroup:"{_escape(song)}" AND artist:"{_escape(artist)}" AND primarytype:single'
        data = await self._get({"query": query, "fmt": "json", "limit": 10})

        singles = [
            rg for rg in data.get("release-groups", [])
            if rg.get("score", 0) >= 90
            and rg.get("primary-type") == "Single"
            and not rg.get("secondary-types")  # skip Live / Remix / Compilation ...
            and loose_key(rg.get("title", "")) == loose_key(song)
            and rg.get("first-release-date")
            and _credited(rg, artist)
        ]
        if not singles:
            return []
        first = min(singles, key=lambda rg: rg["first-release-date"])
        return [f'"{song}" by {artist} was released as a single in {_pretty_date(first["first-release-date"])}.']


def _credited(release_group: dict, artist: str) -> bool:
    """True if ``artist`` is among the release group's credited artists."""
    names = [c.get("name", "") for c in release_group.get("artist-credit", []) if isinstance(c, dict)]
    return any(loose_key(n) == loose_key(artist) for n in names) if names else True


def _escape(text: str) -> str:
    """Escape characters that are special inside a quoted Lucene phrase."""
    return text.replace("\\", "\\\\").replace('"', '\\"')


def _pretty_date(date: str) -> str:
    """'1975-10-31' -> 'October 1975'; '1975' -> '1975'."""
    months = ["January", "February", "March", "April", "May", "June", "July",
              "August", "September", "October", "November", "December"]
    parts = date.split("-")
    if len(parts) >= 2 and parts[1].isdigit() and 1 <= int(parts[1]) <= 12:
        return f"{months[int(parts[1]) - 1]} {parts[0]}"
    return parts[0]
