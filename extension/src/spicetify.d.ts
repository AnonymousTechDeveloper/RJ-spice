/**
 * Minimal type declarations for the parts of the Spicetify API this extension uses.
 *
 * The full (and authoritative) typings live in the Spicetify CLI repo:
 * https://github.com/spicetify/cli/blob/main/globals.d.ts
 * Keeping our own small subset documents exactly which APIs we depend on.
 */

declare namespace Spicetify {
  /** A track as exposed in `Player.data.item` / `Player.data.nextItems`. */
  interface PlayerTrack {
    uri: string;
    uid?: string;
    name?: string;
    type?: string;
    duration?: { milliseconds: number };
    album?: { name?: string; uri?: string };
    artists?: { name?: string; uri?: string }[];
    metadata?: Record<string, string | undefined>;
    provider?: string;
  }

  interface PlayerState {
    item?: PlayerTrack;
    context?: { uri?: string; url?: string; metadata?: Record<string, string | undefined> };
    nextItems?: PlayerTrack[];
    isPaused: boolean;
    duration?: number;
  }

  namespace Player {
    const data: PlayerState | undefined;
    function addEventListener(type: "songchange" | "onplaypause" | "onprogress", cb: (event?: Event & { data?: unknown }) => void): void;
    function removeEventListener(type: string, cb: (event?: Event) => void): void;
    function getProgress(): number;
    function getDuration(): number;
    function isPlaying(): boolean;
    function play(): void;
    function pause(): void;
    function next(): void;
    /** 0-1 */
    function getVolume(): number;
    /** 0-1 */
    function setVolume(level: number): void;
  }

  /** Spotify's authenticated HTTP client (used for the internal lyrics endpoint). */
  namespace CosmosAsync {
    function get(url: string, body?: unknown, headers?: Record<string, string>): Promise<any>;
  }

  /** Audio analysis (sections, segments, beats...) of a track - internal API. */
  function getAudioData(uri?: string): Promise<any>;

  /** Legacy queue object; items look like `{ contextTrack: { uri, metadata }, provider }`. */
  const Queue: { nextTracks?: any[] } | undefined;

  namespace LocalStorage {
    function get(key: string): string | null;
    function set(key: string, value: string): void;
  }

  namespace Menu {
    class Item {
      constructor(name: string, isEnabled: boolean, onClick: (self: Item) => void, icon?: string);
      setState(isEnabled: boolean): void;
      register(): void;
    }
    class SubMenu {
      constructor(name: string, subItems: Item[]);
      register(): void;
    }
  }

  namespace PopupModal {
    function display(content: { title: string; content: string | Element; isLarge?: boolean }): void;
    function hide(): void;
  }

  /** Internal Spotify platform APIs (shape varies by Spotify version - always guard calls). */
  const Platform: any;

  function showNotification(message: string, isError?: boolean, msTimeout?: number): void;
}
