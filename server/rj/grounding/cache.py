"""A tiny JSON-file cache for looked-up facts, keyed by Spotify track URI.

Facts about a song don't change, and MusicBrainz asks clients to stay under
1 request/second, so caching saves time and is polite. Entries expire after
``FACTS_CACHE_TTL_DAYS``.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)


class JsonCache:
    """Thread-safe key -> JSON value store persisted to a single file."""

    def __init__(self, path: Path, ttl_seconds: float) -> None:
        self.path = path
        self.ttl = ttl_seconds
        self._lock = threading.Lock()
        self._data: dict[str, dict[str, Any]] = {}
        self._load()

    def _load(self) -> None:
        try:
            self._data = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            self._data = {}
        except (OSError, json.JSONDecodeError) as exc:
            log.warning("Ignoring unreadable cache %s: %s", self.path, exc)
            self._data = {}

    def get(self, key: str) -> Any | None:
        """Return the cached value, or ``None`` if missing/expired."""
        with self._lock:
            entry = self._data.get(key)
            if not entry or time.time() - entry.get("t", 0) > self.ttl:
                return None
            return entry.get("v")

    def set(self, key: str, value: Any) -> None:
        """Store a value and flush the cache to disk (atomic replace)."""
        with self._lock:
            self._data[key] = {"t": time.time(), "v": value}
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self._data, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, self.path)
