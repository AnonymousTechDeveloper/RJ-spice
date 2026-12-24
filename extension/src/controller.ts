/**
 * The RJ controller: watches playback and orchestrates the talk-breaks.
 *
 * Timeline for one song that is an "RJ slot":
 *
 *   songchange ──(prefetchDelayS)──▶ POST /segment ──▶ decode audio ──▶ READY
 *        ...song keeps playing...
 *   ~triggerMs before the end ──▶ pause Spotify ──▶ play RJ clip ──▶ next() + play()
 *
 * Everything is generated *while the song plays*, so the break starts with
 * no waiting. A 250 ms tick evaluates `decideTick()` (pure, in decide.ts),
 * which also handles queue changes (refetch) and skips (discard).
 *
 * User interaction always wins: pressing play or skipping while the RJ
 * speaks stops the RJ immediately.
 */

import { ClipPlayer, speakWithBrowser } from "./audio";
import { decideTick, isRJSlot, type Phase } from "./decide";
import { log } from "./log";
import { buildPayload, currentTrack, nextTrackUri } from "./playerState";
import { RJClient, type SegmentResponse } from "./rjClient";
import type { RJSettings } from "./settings";

const TICK_MS = 250;
const REFETCH_MIN_MS = 25_000;
/** Don't nag: at most one "server unreachable" notification per this period. */
const ERROR_NOTIFY_EVERY_MS = 5 * 60_000;

interface Segment {
  /** Track the segment plays after. */
  forUri: string;
  /** Track the segment introduces (null = end of queue). */
  nextUri: string | null;
  response?: SegmentResponse;
  buffer?: AudioBuffer | null;
}

const MOOD_EMOJI: Record<string, string> = {
  energetic: "⚡", cheerful: "☀️", warm: "🧡", chill: "🌙", dramatic: "🎭", nostalgic: "📼", playful: "😏", hushed: "🤫",
};

function moodEmoji(mood: string | undefined): string {
  return (mood && MOOD_EMOJI[mood]) || "";
}

export class RJController {
  phase: Phase = "idle";
  segment: Segment | null = null;
  /** Songs since the RJ last spoke (starts "full" so the first song qualifies). */
  private songsSinceRJ: number;
  /** "Talk after this song" was requested from the menu. */
  private forceNext = false;
  /** Incremented on every (re)fetch; stale async results compare against it. */
  private generation = 0;
  private prefetchTimer: number | undefined;
  private holdTimer: number | undefined;
  private tickTimer: number | undefined;
  /** True while *we* are skipping to the next track, so our own songchange isn't treated as a user skip. */
  private transitioning = false;
  private lastErrorNotice = 0;
  readonly player = new ClipPlayer();
  readonly client: RJClient;

  constructor(private getSettings: () => RJSettings) {
    this.client = new RJClient(() => this.getSettings().serverUrl);
    this.songsSinceRJ = getSettings().everyNSongs;
  }

  // ---------------------------------------------------------------- lifecycle

  start(): void {
    Spicetify.Player.addEventListener("songchange", () => this.onSongChange());
    Spicetify.Player.addEventListener("onplaypause", () => this.onPlayPause());
    this.tickTimer = window.setInterval(() => this.tick(), TICK_MS);
    // Extension loaded mid-song: treat the current song as freshly started.
    if (currentTrack()) this.schedulePrefetch(2);
    log.info("RJ controller started");
  }

  stop(): void {
    window.clearInterval(this.tickTimer);
    this.reset("stopped");
  }

  /** Called when settings change (e.g. disabled from the menu). */
  settingsChanged(): void {
    if (!this.getSettings().enabled) {
      this.reset("disabled");
    } else if (this.phase === "idle" && currentTrack()) {
      this.schedulePrefetch(1);
    }
  }

  /** Menu action: make sure the RJ talks after the current song. */
  talkAfterThisSong(): void {
    this.forceNext = true;
    if (this.phase === "idle") this.schedulePrefetch(0);
    Spicetify.showNotification("RJ will talk after this song");
  }

  // ---------------------------------------------------------------- events

  private onSongChange(): void {
    if (this.transitioning) {
      // Our own next(): the RJ finished, counter was already reset.
      this.transitioning = false;
    } else if (this.phase === "speaking" || this.phase === "holding") {
      log.info("Song changed during RJ break (user skipped) - stopping RJ");
      this.player.stop();
    }
    this.songsSinceRJ++;
    this.reset("songchange");
    this.schedulePrefetch(this.getSettings().prefetchDelayS);
  }

  private onPlayPause(): void {
    // The user pressed play while the RJ was talking: the music wins.
    if (this.phase === "speaking" && Spicetify.Player.isPlaying() && !this.transitioning) {
      log.info("Playback resumed by user - cutting the RJ short");
      this.player.stop();
      this.phase = "idle";
    }
  }

  // ---------------------------------------------------------------- prefetch

  private schedulePrefetch(delayS: number): void {
    window.clearTimeout(this.prefetchTimer);
    const s = this.getSettings();
    if (!s.enabled || !isRJSlot(this.songsSinceRJ, s.everyNSongs, this.forceNext)) return;
    this.prefetchTimer = window.setTimeout(() => void this.prefetch(), Math.max(0, delayS) * 1000);
  }

  private async prefetch(): Promise<void> {
    const s = this.getSettings();
    const generation = ++this.generation;
    const payload = await buildPayload(s.upcomingCount);
    if (!payload || generation !== this.generation) return;

    const remaining = Spicetify.Player.getDuration() - Spicetify.Player.getProgress();
    if (remaining < 5_000 && !this.forceNext) {
      log.info("Too little of the song left to prepare an RJ break - skipping this one");
      return;
    }

    this.segment = { forUri: payload.current.uri, nextUri: payload.upcoming[0]?.uri ?? null };
    this.phase = "prefetching";
    log.info("Requesting RJ segment", payload);

    try {
      const response = await this.client.segment({ ...payload, voice: s.voice || undefined, expressive: s.expressive });
      if (generation !== this.generation) return; // superseded by a skip / refetch
      let buffer: AudioBuffer | null = null;
      if (response.audio_url) {
        try {
          buffer = await this.player.load(response.audio_url);
        } catch (err) {
          log.warn("Could not load RJ audio, will use browser voice if enabled", err);
        }
      }
      if (generation !== this.generation) return;
      this.segment.response = response;
      this.segment.buffer = buffer;
      log.info(`Segment ready [${response.style} | ${response.mood} | voice ${response.voice}] via ${response.llm_provider} / ${response.tts_provider ?? "browser voice"}`,
        response.timings_ms, `"${response.tts_text}"`, response.tts_params);

      // (Re-read through a method: TS would otherwise keep the pre-await narrowing of this.phase.)
      if (this.currentPhase() === "holding") {
        window.clearTimeout(this.holdTimer);
        void this.speak();
      } else {
        this.phase = "ready";
      }
    } catch (err) {
      if (generation !== this.generation) return;
      log.error("Segment request failed", err);
      this.notifyError((err as Error).message);
      const wasHolding = this.currentPhase() === "holding";
      this.reset("error");
      if (wasHolding) this.resumeMusic(true);
    }
  }

  // ---------------------------------------------------------------- tick

  private tick(): void {
    if (!this.getSettings().enabled) return;
    const action = decideTick({
      phase: this.phase,
      isPlaying: Spicetify.Player.isPlaying(),
      progressMs: Spicetify.Player.getProgress(),
      durationMs: Spicetify.Player.getDuration(),
      currentUri: currentTrack()?.uri ?? null,
      nextUri: nextTrackUri(),
      segment: this.segment,
      triggerMs: this.getSettings().triggerMs,
      refetchMinMs: REFETCH_MIN_MS,
    });
    switch (action) {
      case "speak":
        void this.speak();
        break;
      case "hold":
        this.hold();
        break;
      case "refetch":
        log.info("Queue changed - regenerating the RJ segment");
        this.reset("queue changed");
        void this.prefetch();
        break;
      case "discard":
        log.info("Prepared segment no longer matches what's playing - discarding");
        this.reset("discard");
        break;
    }
  }

  /** The song is ending but the segment isn't ready: pause and wait a little. */
  private hold(): void {
    const maxHoldS = this.getSettings().maxHoldS;
    if (maxHoldS <= 0) {
      this.reset("not ready in time");
      return;
    }
    log.info(`Segment not ready yet - holding playback for up to ${maxHoldS}s`);
    this.phase = "holding";
    Spicetify.Player.pause();
    this.holdTimer = window.setTimeout(() => {
      if (this.phase !== "holding") return;
      log.warn("Segment still not ready - giving up and continuing the music");
      this.reset("hold timeout");
      this.resumeMusic(true);
    }, maxHoldS * 1000);
  }

  // ---------------------------------------------------------------- speaking

  private async speak(): Promise<void> {
    const seg = this.segment;
    const s = this.getSettings();
    if (!seg?.response) return;
    this.phase = "speaking";
    Spicetify.Player.pause();
    if (s.showScript) Spicetify.showNotification(`🎙 ${moodEmoji(seg.response.mood)} ${seg.response.script}`, false, 8000);

    try {
      if (seg.buffer) {
        await this.player.play(seg.buffer, s.volume);
      } else if (s.browserVoiceFallback) {
        await speakWithBrowser(seg.response.script, s.volume);
      }
    } catch (err) {
      log.error("RJ playback failed", err);
    }

    // Interrupted by the user (they pressed play or skipped)? Then don't touch playback.
    if (this.currentPhase() !== "speaking" || this.segment !== seg) return;
    this.songsSinceRJ = 0;
    this.forceNext = false;
    this.reset("done");
    this.resumeMusic(seg.nextUri !== null);
  }

  /** Continue the music: skip the last ~second of the ended song and play the next one. */
  private resumeMusic(skipToNext: boolean): void {
    if (skipToNext) {
      this.transitioning = true;
      Spicetify.Player.next();
      // Safety: clear the flag even if no songchange event arrives.
      window.setTimeout(() => (this.transitioning = false), 3000);
    }
    // next() keeps the paused state on some client versions - make sure music plays.
    window.setTimeout(() => {
      if (!Spicetify.Player.isPlaying()) Spicetify.Player.play();
    }, 400);
  }

  // ---------------------------------------------------------------- helpers

  /** Current phase (a method call defeats stale TS narrowing across awaits). */
  currentPhase(): Phase {
    return this.phase;
  }

  private reset(reason: string): void {
    if (this.phase !== "idle") log.info(`reset (${reason}) from phase ${this.phase}`);
    this.generation++;
    window.clearTimeout(this.prefetchTimer);
    window.clearTimeout(this.holdTimer);
    if (this.phase === "speaking" || this.phase === "holding") this.player.stop();
    this.phase = "idle";
    this.segment = null;
  }

  private notifyError(message: string): void {
    const now = Date.now();
    if (now - this.lastErrorNotice < ERROR_NOTIFY_EVERY_MS) return;
    this.lastErrorNotice = now;
    Spicetify.showNotification(`RJ unavailable: ${message}`, true, 6000);
  }
}
