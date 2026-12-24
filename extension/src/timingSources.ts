/**
 * Fetches vocal timings for a track from Spotify's internal APIs.
 *
 * Both sources are *internal* Spotify endpoints reached through Spicetify; they
 * can change or disappear with Spotify updates, so every call is guarded and
 * the result falls back to UNKNOWN_TIMING (talk-over then uses default windows).
 *
 *   - Synced lyrics (the same endpoint the lyrics-plus extension uses):
 *     https://spclient.wg.spotify.com/color-lyrics/v2/track/{id}
 *   - Audio analysis via Spicetify.getAudioData(uri) → sections.
 */

import { log } from "./log";
import { type LyricLine, type Section, type TrackTiming, timingFromLyrics, timingFromSections, UNKNOWN_TIMING } from "./timing";

const cache = new Map<string, TrackTiming>();
const TIMEOUT_MS = 4000;

function withTimeout<T>(p: Promise<T>, ms: number): Promise<T> {
  return Promise.race([p, new Promise<T>((_, reject) => setTimeout(() => reject(new Error("timeout")), ms))]);
}

async function lyricLines(uri: string): Promise<LyricLine[] | null> {
  const id = uri.split(":")[2];
  if (!uri.startsWith("spotify:track:") || !id) return null;
  const body = await withTimeout(
    Spicetify.CosmosAsync.get(
      `https://spclient.wg.spotify.com/color-lyrics/v2/track/${id}?format=json&vocalRemoval=false&market=from_token`,
    ),
    TIMEOUT_MS,
  );
  const lyrics = body?.lyrics;
  if (!lyrics || !["LINE_SYNCED", "SYLLABLE_SYNCED"].includes(lyrics.syncType) || !Array.isArray(lyrics.lines)) return null;
  return lyrics.lines.map((l: any) => ({
    startMs: Number(l.startTimeMs) || 0,
    endMs: Number(l.endTimeMs) || undefined,
    words: String(l.words ?? ""),
  }));
}

async function sections(uri: string): Promise<Section[] | null> {
  if (typeof Spicetify.getAudioData !== "function") return null;
  const data = await withTimeout(Spicetify.getAudioData(uri), TIMEOUT_MS);
  if (!Array.isArray(data?.sections)) return null;
  return data.sections.map((s: any) => ({ startMs: Number(s.start) * 1000, durationMs: Number(s.duration) * 1000 }));
}

/** Best-known vocal timing for a track (cached per URI). */
export async function trackTiming(uri: string, durationMs: number): Promise<TrackTiming> {
  const cached = cache.get(uri);
  if (cached) return cached;
  let timing: TrackTiming = UNKNOWN_TIMING;
  try {
    const lines = await lyricLines(uri);
    timing = (lines && timingFromLyrics(lines, durationMs)) || timing;
  } catch (err) {
    log.info("No synced lyrics for", uri, (err as Error).message ?? err);
  }
  if (timing.source === "none") {
    try {
      const secs = await sections(uri);
      timing = (secs && timingFromSections(secs, durationMs)) || timing;
    } catch (err) {
      log.info("No audio analysis for", uri, (err as Error).message ?? err);
    }
  }
  cache.set(uri, timing);
  return timing;
}
