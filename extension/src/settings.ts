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
