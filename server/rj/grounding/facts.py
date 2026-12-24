"""Combine all fact sources for a track, with caching and timeouts."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import asdict, dataclass, field

import httpx

from ..config import Settings
from ..models import Track
from .cache import JsonCache
from .lastfm import LastFm
from .musicbrainz import MusicBrainz
from .wikipedia import Wikipedia

log = logging.getLogger(__name__)


@dataclass
class TrackFacts:
    """Verified facts about one track, with the sources they came from."""

    uri: str
    facts: list[str] = field(default_factory=list)
    sources: list[str] = field(default_factory=list)

    @property
    def empty(self) -> bool:
        return not self.facts


class Grounder:
    """Looks up facts for tracks from MusicBrainz, Wikipedia and Last.fm.

    Every source runs concurrently with its own timeout; a failing source is
    logged and skipped, so grounding can never block or crash a segment.
    Results (including empty ones) are cached per track URI.
    """

    def __init__(self, settings: Settings, client: httpx.AsyncClient) -> None:
        self.settings = settings
        self.timeout = settings.grounding_timeout_s
        self.cache = JsonCache(settings.resolve_path(settings.facts_cache_path),
                               ttl_seconds=settings.facts_cache_ttl_days * 86400)
        self.musicbrainz = MusicBrainz(client)
        self.wikipedia = Wikipedia(client, settings.wikipedia_lang)
        self.lastfm = LastFm(client, settings.lastfm_api_key) if settings.lastfm_api_key else None

    async def facts_for(self, track: Track, include_artist: bool = True) -> TrackFacts:
        """Return (possibly cached) facts for ``track``."""
        if track.uri and (cached := self.cache.get(track.uri)) is not None:
            return TrackFacts(**cached)
        if not track.artists:
            return TrackFacts(uri=track.uri)

        artist = track.artists[0]
        jobs = {
            "musicbrainz": self._guard("musicbrainz", self.musicbrainz.facts(track.name, artist)),
            "wikipedia-song": self._guard("wikipedia-song", self.wikipedia.song_summary(track.name, artist)),
        }
        if include_artist:
            jobs["wikipedia-artist"] = self._guard("wikipedia-artist", self.wikipedia.artist_summary(artist))
        if self.lastfm:
            jobs["lastfm"] = self._guard("lastfm", self.lastfm.facts(track.name, artist))

        results = dict(zip(jobs, await asyncio.gather(*jobs.values())))

        out = TrackFacts(uri=track.uri)
        all_sources_answered = all(ok for ok, _ in results.values())
        for source, (_, value) in results.items():
            if not value:
                continue
            items = value if isinstance(value, list) else [value]
            if source == "wikipedia-artist":
                items = [f"About {artist}: {items[0]}"]
            out.facts.extend(items)
            out.sources.append(source)

        # Only cache complete answers: a source that timed out should be retried next time.
        if track.uri and all_sources_answered:
            self.cache.set(track.uri, asdict(out))
        return out

    async def _guard(self, name: str, coro):
        """Run one source with a timeout; swallow and log any failure.

        Returns ``(succeeded, value)``.
        """
        try:
            return True, await asyncio.wait_for(coro, timeout=self.timeout)
        except Exception as exc:  # noqa: BLE001 - a broken source must never break a segment
            log.info("grounding source %s failed: %s", name, exc or type(exc).__name__)
            return False, None
