/**
 * User settings, persisted in Spicetify.LocalStorage (survives restarts).
 * Edited through the "RJ-spice → Settings…" profile-menu entry.
 */

export interface RJSettings {
  /** Master on/off switch. */
  enabled: boolean;
  /** Companion server base URL. */
  serverUrl: string;
  /** Talk after every N songs (1 = between every song). */
  everyNSongs: number;
  /** RJ voice volume (0-1.5, applied to the RJ clip only; Spotify's volume is untouched). */
  volume: number;
  /** Start the RJ when this many milliseconds of the song are left. */
  triggerMs: number;
  /** Wait this long into a song before generating its segment (avoids wasting quota on skipped songs). */
  prefetchDelayS: number;
  /** If the segment isn't ready at the end of the song, pause and wait at most this long. 0 = don't wait. */
  maxHoldS: number;
  /** How many upcoming songs to send as context. */
  upcomingCount: number;
  /** Use the browser's built-in voice if the server returns no audio. */
  browserVoiceFallback: boolean;
  /** Show the RJ's words as a notification while speaking. */
  showScript: boolean;
  /** Voice id from the server's GET /voices ("" = the server's default voice). */
  voice: string;
  /** Let the RJ's mood shape the voice (style tags / exaggeration). */
  expressive: boolean;

  // ---- Talk-over (docs/talk-over.md) ----
  /** "talkover" = speak over the outro/intro like a radio host; "pause" = stop the music and talk. */
  mode: "talkover" | "pause";
  /** Spotify volume while the RJ talks over music, as a fraction of the normal volume. */
  duckLevel: number;
  /** Length of the volume fades (ms). */
  fadeMs: number;
  /** Minimum silence between the two songs / breath between the two parts (ms). */
  gapMs: number;
  /** Talk over at most this much of the ending song (s). */
  maxOutroS: number;
  /** Outro window when the song's vocal timing is unknown (s). */
  defaultOutroS: number;
  /** Talk over at most this much of the next song's intro (s). */
  maxIntroS: number;
  /** Intro window when the next song's vocal start is unknown (s) - keep it short to avoid talking over the singer. */
  defaultIntroS: number;
}

export const DEFAULT_SETTINGS: RJSettings = {
  enabled: true,
  serverUrl: "http://127.0.0.1:8765",
  everyNSongs: 1,
  volume: 1,
  triggerMs: 1200,
  prefetchDelayS: 8,
  maxHoldS: 20,
  upcomingCount: 3,
  browserVoiceFallback: true,
  showScript: true,
  voice: "",
  expressive: true,
  mode: "talkover",
  duckLevel: 0.25,
  fadeMs: 1500,
  gapMs: 400,
  maxOutroS: 12,
  defaultOutroS: 8,
  maxIntroS: 15,
  defaultIntroS: 5,
};

const KEY = "rj-spice:settings";
/** Storage key used before the project was renamed from SpotifyRJ; read as a fallback so saved settings carry over. */
const LEGACY_KEY = "spotify-rj:settings";

export function loadSettings(): RJSettings {
  try {
    const raw = Spicetify.LocalStorage.get(KEY) ?? Spicetify.LocalStorage.get(LEGACY_KEY);
    return { ...DEFAULT_SETTINGS, ...(raw ? JSON.parse(raw) : {}) };
  } catch {
    return { ...DEFAULT_SETTINGS };
  }
}

export function saveSettings(settings: RJSettings): void {
  Spicetify.LocalStorage.set(KEY, JSON.stringify(settings));
}
