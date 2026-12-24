/**
 * Where do a song's vocals start and end? (pure, unit-tested)
 *
 * Talk-over mode needs two numbers per transition:
 *   - the *outro window*: how long after the ending song's last vocal line the
 *     RJ can talk over it without covering the singer;
 *   - the *intro window*: how long the next song plays before its vocals come
 *     in ("the post" a radio host talks up to).
 *
 * Sources, best first (fetched in timingSources.ts):
 *   1. Spotify's synced lyrics: first line start = vocals start, last line end = vocals end.
 *   2. Spotify's audio analysis sections: first section end / last section start (rough).
 *   3. Nothing known: configurable defaults.
 */

export interface LyricLine {
  startMs: number;
  /** 0 / undefined when the lyrics provider doesn't give line ends. */
  endMs?: number;
  words: string;
}

export interface Section {
  startMs: number;
  durationMs: number;
}

export interface TrackTiming {
  /** When the singing starts (ms from track start), if known. */
  vocalStartMs: number | null;
  /** When the singing ends, if known. */
  vocalEndMs: number | null;
  source: "lyrics" | "analysis" | "none";
}

export const UNKNOWN_TIMING: TrackTiming = { vocalStartMs: null, vocalEndMs: null, source: "none" };

/** Lines like "♪", "" or "(instrumental)" aren't vocals. */
function isVocalLine(line: LyricLine): boolean {
  const w = line.words.trim();
  return w.length > 0 && !/^[♪♫\s]+$/.test(w) && !/^\(?instrumental\)?$/i.test(w);
}

/** Estimated length of the last sung line when the provider gives no end time. */
const LAST_LINE_MS = 4000;

export function timingFromLyrics(lines: LyricLine[], durationMs: number): TrackTiming | null {
  const vocal = lines.filter(isVocalLine).sort((a, b) => a.startMs - b.startMs);
  if (vocal.length === 0) return null;
  const first = vocal[0];
  const last = vocal[vocal.length - 1];
  const lastEnd = last.endMs && last.endMs > last.startMs ? last.endMs : last.startMs + LAST_LINE_MS;
  return { vocalStartMs: first.startMs, vocalEndMs: Math.min(durationMs, lastEnd), source: "lyrics" };
}

/**
 * Audio-analysis sections are a rough proxy: songs usually have a short intro
 * section and an outro section. Only trusted when the result is plausible.
 */
export function timingFromSections(sections: Section[], durationMs: number): TrackTiming | null {
  if (sections.length < 3) return null;
  const first = sections[0];
  const last = sections[sections.length - 1];
  const introEnd = first.startMs + first.durationMs;
  const outroStart = last.startMs;
  return {
    vocalStartMs: introEnd > 0 && introEnd <= 45_000 ? introEnd : null,
    vocalEndMs: outroStart >= durationMs - 60_000 && outroStart < durationMs ? outroStart : null,
    source: "analysis",
  };
}

export interface WindowConfig {
  /** Used when the ending song's vocal end is unknown. */
  defaultOutroMs: number;
  minOutroMs: number;
  maxOutroMs: number;
  /** Used when the next song's vocal start is unknown (kept conservative). */
  defaultIntroMs: number;
  maxIntroMs: number;
  /** Finish this long before the vocals come in. */
  postMarginMs: number;
}

export interface TalkOverWindows {
  outro_ms: number;
  intro_ms: number;
}

const clamp = (v: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, v));

/** Size the two talk-over windows for the transition current → next. */
export function talkoverWindows(
  current: { durationMs: number; timing: TrackTiming },
  next: { timing: TrackTiming } | null,
  cfg: WindowConfig,
): TalkOverWindows {
  const afterVocals = current.timing.vocalEndMs != null ? current.durationMs - current.timing.vocalEndMs : null;
  const outro = clamp(afterVocals ?? cfg.defaultOutroMs, cfg.minOutroMs, cfg.maxOutroMs);

  let intro = 0;
  if (next) {
    const start = next.timing.vocalStartMs;
    intro = start != null ? clamp(start - cfg.postMarginMs, 0, cfg.maxIntroMs) : Math.min(cfg.defaultIntroMs, cfg.maxIntroMs);
  }
  return { outro_ms: Math.round(outro), intro_ms: Math.round(intro) };
}
