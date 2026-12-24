/**
 * Pure helpers that convert Spotify client objects into the server's payload
 * shapes. No Spicetify globals in here, so the logic is unit-testable with
 * `node --test` (see tests/).
 */

/** Track shape sent to the server (`POST /segment`). */
export interface RJTrack {
  uri: string;
  name: string;
  artists: string[];
  album?: string;
  duration_ms?: number;
}

/** Playback context shape sent to the server. */
export interface RJContext {
  type: string;
  uri: string;
  name?: string;
  description?: string;
}

/** Track-like object from `Player.data.item`, `nextItems` or `Queue.nextTracks[].contextTrack`. */
export interface RawTrack {
  uri?: string;
  name?: string;
  duration?: { milliseconds?: number };
  album?: { name?: string; uri?: string };
  artists?: { name?: string; uri?: string }[];
  metadata?: Record<string, string | undefined>;
}

/** Only real songs get an RJ (no ads, podcast episodes, delimiters...). */
export function isMusicUri(uri: string | undefined): boolean {
  return !!uri && (uri.startsWith("spotify:track:") || uri.startsWith("spotify:local:"));
}

/**
 * Normalize any of the client's track shapes into an {@link RJTrack}.
 * Newer objects carry `name/artists/album`; older/queue ones only `metadata`.
 */
export function toRJTrack(raw: RawTrack | undefined | null): RJTrack | null {
  if (!raw || !isMusicUri(raw.uri)) return null;
  const md = raw.metadata ?? {};

  let artists = (raw.artists ?? []).map((a) => a?.name ?? "").filter(Boolean);
  if (artists.length === 0) {
    // metadata stores artists as artist_name, artist_name:1, artist_name:2 ...
    artists = Object.keys(md)
      .filter((k) => k === "artist_name" || k.startsWith("artist_name:"))
      .sort()
      .map((k) => md[k] ?? "")
      .filter(Boolean);
  }

  const name = raw.name || md.title || "";
  if (!name) return null;

  const durationMs = raw.duration?.milliseconds ?? (md.duration ? Number(md.duration) : undefined);
  const track: RJTrack = { uri: raw.uri!, name, artists };
  const album = raw.album?.name || md.album_title;
  if (album) track.album = album;
  if (durationMs && Number.isFinite(durationMs)) track.duration_ms = durationMs;
  return track;
}

/** First `count` playable music tracks from a list of next items. */
export function upcomingTracks(items: (RawTrack | { contextTrack?: RawTrack })[] | undefined, count: number): RJTrack[] {
  const out: RJTrack[] = [];
  for (const item of items ?? []) {
    const raw = (item as { contextTrack?: RawTrack }).contextTrack ?? (item as RawTrack);
    const track = toRJTrack(raw);
    if (track) out.push(track);
    if (out.length >= count) break;
  }
  return out;
}

/**
 * Derive the context type from its URI.
 * e.g. spotify:playlist:..., spotify:album:..., spotify:user:<id>:collection (Liked Songs)
 */
export function contextTypeFromUri(uri: string): string {
  if (uri.includes(":collection")) return "collection";
  const parts = uri.split(":");
  const kind = parts[1] ?? "unknown";
  if (kind === "user" && parts[3]) return parts[3]; // legacy spotify:user:<id>:playlist:<id>
  return ["playlist", "album", "artist", "station", "show", "episode", "search", "track"].includes(kind) ? kind : "unknown";
}

/** Strip HTML tags/entities from playlist descriptions. */
export function stripHtml(text: string | undefined): string | undefined {
  if (!text) return undefined;
  const cleaned = text
    .replace(/<[^>]*>/g, "")
    .replace(/&amp;/g, "&")
    .replace(/&quot;/g, '"')
    .replace(/&#x27;|&#39;/g, "'")
    .replace(/&[a-z]+;/gi, " ")
    .replace(/\s+/g, " ")
    .trim();
  return cleaned || undefined;
}

/** "Tuesday 21:40" - helps the LLM pick a time-appropriate mood. */
export function localTimeString(date: Date = new Date()): string {
  const day = date.toLocaleDateString("en-US", { weekday: "long" });
  const hh = String(date.getHours()).padStart(2, "0");
  const mm = String(date.getMinutes()).padStart(2, "0");
  return `${day} ${hh}:${mm}`;
}
