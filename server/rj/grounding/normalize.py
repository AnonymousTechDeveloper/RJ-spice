"""Helpers that turn Spotify track titles into search-friendly strings.

Spotify titles often carry decorations that break lookups on MusicBrainz or
Wikipedia, e.g. ``"Bohemian Rhapsody - Remastered 2011"`` or
``"Lean On (feat. MØ & DJ Snake)"``.
"""

from __future__ import annotations

import re

# " - Remastered 2011", " - Live at Wembley", " - Radio Edit", " - 2015 Remaster" ...
_DASH_SUFFIX = re.compile(r"\s+-\s+.*$")
# "(feat. X)", "[with Y]", "(Remastered)", "(Live)", "(From the film ...)"
_BRACKETS = re.compile(r"\s*[\(\[][^\)\]]*[\)\]]")
_WS = re.compile(r"\s+")


def clean_title(title: str) -> str:
    """Strip version/feature decorations from a Spotify track title.

    >>> clean_title("Bohemian Rhapsody - Remastered 2011")
    'Bohemian Rhapsody'
    >>> clean_title("Lean On (feat. MØ & DJ Snake)")
    'Lean On'
    """
    cleaned = _DASH_SUFFIX.sub("", title)
    cleaned = _BRACKETS.sub("", cleaned)
    cleaned = _WS.sub(" ", cleaned).strip()
    # Never return an empty string (e.g. a title that is entirely "(Intro)").
    return cleaned or title.strip()


def loose_key(text: str) -> str:
    """Lower-case alphanumeric key used for fuzzy equality checks."""
    return re.sub(r"[^0-9a-z]+", "", text.lower())


def titles_match(a: str, b: str) -> bool:
    """True if two titles look like the same song (ignoring decorations/case)."""
    ka, kb = loose_key(clean_title(a)), loose_key(clean_title(b))
    return bool(ka) and bool(kb) and (ka == kb or ka in kb or kb in ka)


def first_sentences(text: str, max_chars: int) -> str:
    """Return whole sentences from ``text`` up to roughly ``max_chars``."""
    text = _WS.sub(" ", text).strip()
    if len(text) <= max_chars:
        return text
    sentences = re.split(r"(?<=[.!?])\s+", text)
    out = ""
    for sentence in sentences:
        if out and len(out) + len(sentence) + 1 > max_chars:
            break
        out = f"{out} {sentence}".strip()
    return out or text[:max_chars].rsplit(" ", 1)[0] + "…"
