/**
 * Reads the current playback state from Spicetify and builds the
 * `POST /segment` payload: current track, upcoming tracks, playback context.
 */

import { log } from "./log";
import {
  contextTypeFromUri,
  localTimeString,
  type RJContext,
  type RJTrack,
  stripHtml,
  toRJTrack,
  upcomingTracks,
} from "./tracks";

export interface SegmentPayload {
  current: RJTrack;
  upcoming: RJTrack[];
  context: RJContext | null;
  local_time: string;
}

export function currentTrack(): RJTrack | null {
  return toRJTrack(Spicetify.Player.data?.item);
}

/** The upcoming songs, preferring the typed `Player.data.nextItems`, falling back to the legacy queue. */
export function nextTracks(count: number): RJTrack[] {
  const fromState = upcomingTracks(Spicetify.Player.data?.nextItems, count);
  if (fromState.length > 0) return fromState;
  return upcomingTracks(Spicetify.Queue?.nextTracks, count);
}

export function nextTrackUri(): string | null {
  return nextTracks(1)[0]?.uri ?? null;
}

const contextCache = new Map<string, RJContext>();

/**
 * Describe where playback comes from. The context URI is always available;
 * the human-readable name needs a lookup depending on the type, done
 * defensively because Spotify's internal APIs change between versions.
 */
export async function playbackContext(): Promise<RJContext | null> {
  const state = Spicetify.Player.data;
  const uri = state?.context?.uri;
  if (!uri) return null;
  const cached = contextCache.get(uri);
  if (cached) return cached;

  const md = state?.context?.metadata ?? {};
  const ctx: RJContext = { type: contextTypeFromUri(uri), uri };
  ctx.name = md.context_description || md.title || undefined;

  try {
    if (ctx.type === "playlist" && !ctx.name) {
      const meta = await Spicetify.Platform?.PlaylistAPI?.getMetadata?.(uri);
      ctx.name = meta?.name;
      ctx.description = stripHtml(meta?.description);
    } else if (ctx.type === "album" && !ctx.name) {
      const album = state?.item?.album;
      if (album?.uri === uri) ctx.name = album.name;
    } else if (ctx.type === "artist" && !ctx.name) {
      ctx.name = state?.item?.artists?.find((a) => a.uri === uri)?.name;
    } else if (ctx.type === "collection") {
      ctx.name = ctx.name || "Liked Songs";
    }
  } catch (err) {
    log.warn("Could not resolve context name for", uri, err);
  }

  contextCache.set(uri, ctx);
  return ctx;
}

export async function buildPayload(upcomingCount: number): Promise<SegmentPayload | null> {
  const current = currentTrack();
  if (!current) return null;
  return {
    current,
    upcoming: nextTracks(upcomingCount),
    context: await playbackContext(),
    local_time: localTimeString(),
  };
}
