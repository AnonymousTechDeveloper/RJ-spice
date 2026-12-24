"""Prompt construction and output clean-up for the RJ's talk-breaks.

The LLM gets:

* a **system prompt** - who the RJ is, hard rules (length, spoken style,
  *only use facts from the FACTS block*) and the JSON output format with the
  list of moods (and, for Chatterbox Turbo, the allowed sound cues);
* a **user prompt** - the ending song, the upcoming songs, the playback
  context, the listener's local time, the chosen segment style, and the
  verified facts.

It answers ``{"mood": ..., "script": ...}`` (parsed by
:func:`rj.expression.parse_llm_output`); the script is then cleaned
(:func:`clean_script`) so the TTS never reads out markdown, emojis or stage
directions - only the allowed sound cues survive.
"""

from __future__ import annotations

import random
import re
from collections import deque

from .config import Settings
from .expression import MAX_SOUND_TAGS, MOODS, SOUND_TAGS
from .grounding import TrackFacts
from .models import SegmentRequest, SegmentStyle, TalkOverWindows, Track

#: Speaking rate used to size talk-over parts (TTS voices average ~2.5 words/s;
#: a little lower leaves breathing room so a part rarely overruns its window).
WORDS_PER_SECOND = 2.3


def word_budget(ms: int, minimum: int = 0) -> int:
    """How many words fit into ``ms`` milliseconds of speech."""
    return max(minimum, int(ms / 1000 * WORDS_PER_SECOND))


def talkover_budgets(windows: TalkOverWindows, has_next: bool) -> tuple[int, int]:
    """Word budgets ``(outro, intro)`` for a talk-over break.

    The outro part gets at least 6 words; if the next song's intro is very
    short (or there is no next song) the intro part may be tiny or empty -
    the extension then lets the speech spill into a short silent gap.
    """
    outro = word_budget(windows.outro_ms, minimum=6)
    intro = word_budget(windows.intro_ms, minimum=3) if has_next else 0
    return outro, intro

STYLE_INSTRUCTIONS: dict[SegmentStyle, str] = {
    SegmentStyle.mood: (
        "Do a mood-setting link: react to the vibe of the song that just ended and set up the "
        "feeling of the next one. Do not state any facts; keep it about atmosphere and emotion."
    ),
    SegmentStyle.fact: (
        "Share ONE interesting fact about the next song or its artist, taken from the FACTS block, "
        "then introduce the song."
    ),
    SegmentStyle.context: (
        "Talk briefly about what the listener is playing (the playlist/album/artist named in "
        "CONTEXT) and how the next song fits in, then introduce it."
    ),
    SegmentStyle.intro: (
        "Do a classic back-announce: name the song that just played and its artist, then "
        "introduce the next song and its artist."
    ),
    SegmentStyle.outro: (
        "Nothing else is queued. Thank the listener, mention the last song that played, and sign off warmly."
    ),
}


def build_system_prompt(settings: Settings, sound_tags: bool = False, talkover: bool = False) -> str:
    """The RJ persona, the non-negotiable rules and the JSON output format.

    ``sound_tags`` allows inline cues like ``[chuckle]`` (Chatterbox Turbo only).
    ``talkover`` switches the output to two parts (outro/intro) spoken over music.
    """
    persona = (
        f"You are {settings.rj_name}, the radio jockey (RJ) of {settings.station_name}, speaking "
        "live between songs. You are warm, witty and concise, like a great late-night radio host."
    )
    rules = f"""
Rules:
- The script contains ONLY the words you will say out loud, in {settings.rj_language}. No stage directions, no markdown, no emojis, no hashtags, no lists.
- Keep it to 4-8 short sentences and at most {settings.rj_max_words} words in total. It will be read aloud by a text-to-speech voice.
- Only state facts that appear in the FACTS block. If FACTS is empty or doesn't support a claim, don't make one up - talk about the mood instead. Never invent dates, chart positions, awards, sales or anecdotes.
- Pronounce-friendly: write numbers and years the way you'd say them if unusual; avoid abbreviations and URLs.
- Don't greet the listener as if the show just started, and don't say "welcome back" every time.
- Vary your openings. Don't start with "Alright", "Okay" or "That was".
- End right as the next song is about to start (e.g. by naming it), so the music can kick in.
""".strip()
    moods = "\n".join(f"  - {m.name}: {m.hint}" for m in MOODS.values())
    if talkover:
        output = f"""
TALK-OVER MODE: like a real radio host, you speak OVER the music - the end of the song that is finishing, then the instrumental intro of the next song - and you stop right before the next song's vocals begin ("hitting the post").
Output: a JSON object {{"mood": "<mood>", "outro": "<part 1>", "intro": "<part 2>"}}.
- "outro" is spoken over the last seconds of the ending song: react to it, back-announce it, or share a fact. Do NOT name or introduce the next song in the outro - save that for "intro" (unless "intro" must be empty).
- "intro" is spoken over the next song's intro and must END by naming the next song (and/or artist), so the vocals come in right after your last word.
- Respect the WORD BUDGETS in the task strictly; they are timed to the music. They override the sentence count above.
- "mood" sets how your voice sounds for this link. Match it to the songs, the transition and the time of day. Pick one of:
{moods}""".rstrip()
    else:
        output = f"""
Output: a JSON object {{"mood": "<mood>", "script": "<what you say>"}}.
- "mood" sets how your voice sounds for this link. Match it to the songs, the transition and the time of day. Pick one of:
{moods}""".rstrip()
    if sound_tags:
        output += (
            "\n- Your words may contain at most ONE sound cue from this list, placed where a real host would "
            f"naturally do it (never as the first word): {' '.join(SOUND_TAGS)}. Most links need none. "
            "Never write any other bracketed text."
        )
    else:
        output += "\n- No sound effects or bracketed cues in the script."
    extra = f"\nExtra persona notes: {settings.rj_persona.strip()}" if settings.rj_persona.strip() else ""
    return f"{persona}\n\n{rules}\n{output}{extra}"


def _describe(track: Track | None) -> str:
    if track is None:
        return "(none)"
    who = ", ".join(track.artists) or "unknown artist"
    parts = [f'"{track.name}" by {who}']
    if track.album:
        parts.append(f'from the album "{track.album}"')
    if track.release_date:
        parts.append(f"released {track.release_date}")
    return " ".join(parts)


def build_user_prompt(
    req: SegmentRequest,
    style: SegmentStyle,
    facts_next: TrackFacts | None,
    facts_current: TrackFacts | None,
    budgets: tuple[int, int] | None = None,
) -> str:
    """The per-segment prompt describing what's playing and what to say.

    ``budgets`` = ``(outro_words, intro_words)`` in talk-over mode.
    """
    lines = [f"SONG THAT JUST ENDED: {_describe(req.current)}"]
    if req.upcoming:
        lines.append(f"NEXT SONG (plays right after you): {_describe(req.upcoming[0])}")
        if len(req.upcoming) > 1:
            later = "; ".join(_describe(t) for t in req.upcoming[1:4])
            lines.append(f"COMING UP LATER (you may tease, optional): {later}")
    else:
        lines.append("NEXT SONG: nothing is queued.")

    ctx = req.context
    if ctx and (ctx.name or ctx.type):
        desc = f"{ctx.type or 'unknown'}"
        if ctx.name:
            desc += f' named "{ctx.name}"'
        if ctx.description:
            desc += f" - description: {ctx.description[:200]}"
        lines.append(f"CONTEXT (what the listener is playing from): {desc}")
    if req.local_time:
        lines.append(f"LISTENER'S LOCAL TIME: {req.local_time}")

    facts: list[str] = []
    if facts_next and not facts_next.empty:
        facts += [f"- [next song] {f}" for f in facts_next.facts]
    if facts_current and not facts_current.empty:
        facts += [f"- [song that ended] {f}" for f in facts_current.facts]
    lines.append("FACTS (verified; the ONLY facts you may state):\n" + ("\n".join(facts) if facts else "(none)"))

    lines.append(f"YOUR TASK: {STYLE_INSTRUCTIONS[style]}")
    if budgets is not None:
        outro, intro = budgets
        lines.append(f'WORD BUDGETS: "outro" about {outro} words (never more than {round(outro * 1.15)}).')
        if intro:
            lines.append(f'"intro" about {intro} words (never more than {round(intro * 1.15)}), ending with the next song\'s name.')
        else:
            lines.append('"intro" must be an empty string "" (no next song).')
    return "\n".join(lines)


class StylePicker:
    """Chooses a segment style, avoiding repeats and impossible choices.

    * ``outro`` when nothing is queued;
    * ``fact`` only when we have verified facts for the next song;
    * ``context`` only when we know the playlist/album name;
    * otherwise weighted random, never the same style twice in a row.
    """

    WEIGHTS = {SegmentStyle.fact: 4, SegmentStyle.mood: 3, SegmentStyle.intro: 2, SegmentStyle.context: 2}

    def __init__(self, rng: random.Random | None = None) -> None:
        self.rng = rng or random.Random()
        self.recent: deque[SegmentStyle] = deque(maxlen=2)

    def pick(self, req: SegmentRequest, facts_next: TrackFacts | None) -> SegmentStyle:
        if req.style is not None:
            style = req.style
        elif not req.upcoming:
            style = SegmentStyle.outro
        else:
            options = dict(self.WEIGHTS)
            if not facts_next or facts_next.empty:
                options.pop(SegmentStyle.fact)
            if not (req.context and req.context.name):
                options.pop(SegmentStyle.context)
            if self.recent and len(options) > 1:
                options.pop(self.recent[-1], None)
            styles, weights = zip(*options.items())
            style = self.rng.choices(styles, weights=weights, k=1)[0]
        self.recent.append(style)
        return style


# --- output clean-up ---------------------------------------------------------------

_EMOJI = re.compile(
    "[\U0001F000-\U0001FAFF\U00002600-\U000027BF\U0001F900-\U0001F9FF\U0000FE0F\U0000200D\U00002B00-\U00002BFF]+"
)
_BOLD = re.compile(r"(\*\*|__)(.+?)\1")
_STAGE = re.compile(r"\[[^\]]*\]|\*[^*\n]{1,40}\*|\([^)]*(?:music|laugh|pause|sfx|sound|jingle|beat)[^)]*\)", re.IGNORECASE)
_SPEAKER = re.compile(r"^\s*(?:RJ|DJ|Host|Radio Host|Narrator)(?:\s+\w+)?\s*:\s*", re.IGNORECASE)
_MD = re.compile(r"[#*_`~>|]")
_WS = re.compile(r"\s+")


def clean_script(text: str, max_words: int, speaker_names: tuple[str, ...] = (),
                 keep_tags: tuple[str, ...] = ()) -> str:
    """Make LLM output safe to speak.

    Removes stage directions (``[laughs]``, ``*music swells*``), speaker
    labels (``RJ:``), markdown, emojis and wrapping quotes, then trims to
    ``max_words`` at a sentence boundary where possible.

    Bracketed tags listed in ``keep_tags`` (e.g. ``[chuckle]`` for Chatterbox
    Turbo) are preserved - at most ``MAX_SOUND_TAGS`` of them.
    """
    # Protect allowed tags as single placeholder tokens; drop every other [tag].
    kept: list[str] = []

    def protect(match: re.Match) -> str:
        tag = re.sub(r"\s+", " ", match.group(0).lower())
        if tag in keep_tags and len(kept) < MAX_SOUND_TAGS:
            kept.append(tag)
            return f" \u00a7{len(kept) - 1}\u00a7 "
        return " "

    text = re.sub(r"\[[^\]\n]*\]", protect, text)
    text = _BOLD.sub(r"\2", text)  # **bold** -> bold (before treating *x* as a stage direction)
    text = _SPEAKER.sub("", text.strip())
    for name in speaker_names:  # e.g. "Nova: ..." when RJ_NAME is Nova
        text = re.sub(rf"^\s*{re.escape(name)}\s*:\s*", "", text, flags=re.IGNORECASE)
    text = _STAGE.sub(" ", text)
    text = _EMOJI.sub(" ", text)
    text = _MD.sub("", text)
    text = _WS.sub(" ", text).strip().strip('"“”').strip()

    words = text.split()
    if len(words) > max_words:
        clipped = " ".join(words[:max_words])
        # Prefer ending on a full sentence if one ends reasonably late.
        cut = max(clipped.rfind(". "), clipped.rfind("! "), clipped.rfind("? "))
        text = clipped[: cut + 1] if cut > len(clipped) * 0.5 else clipped.rstrip(",;:") + "."

    # Restore protected tags (a placeholder cut off by the word cap simply disappears).
    text = re.sub(r"\u00a7(\d+)\u00a7", lambda m: kept[int(m.group(1))], text)
    text = re.sub(r"\s+([.,!?;:])", r"\1", text)  # "Spirit [chuckle] !" -> "Spirit [chuckle]!"
    return _WS.sub(" ", text).strip()
