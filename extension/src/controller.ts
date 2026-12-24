/**
 * The RJ controller: watches playback and orchestrates the talk-breaks.
 *
 * Two modes (setting `mode`):
 *
 * **pause** - the original behaviour:
 *   ~triggerMs before the end ──▶ pause Spotify ──▶ play RJ clip ──▶ next() + play()
 *
 * **talkover** - radio style (docs/talk-over.md):
 *   duck Spotify ──▶ RJ part 1 over the ending song ──▶ pause just before its end
 *   ──▶ (short gap) ──▶ start next song ducked ──▶ RJ part 2 over its intro, ending
 *   when the vocals come in ──▶ fade the volume back up.
 *   Vocal timings come from Spotify's synced lyrics / audio analysis (timingSources.ts),
 *   the timeline from planTalkover() (talkover.ts).
 *
 * In both modes the break is generated *while the song plays* (prefetch), and
 * decideTick() (decide.ts) handles skips, queue changes and late segments.
 *
 * Background-proofing: page timers are throttled when Spotify is minimized, so
 * the trigger and the whole talk-over timeline run on the Web Audio clock
 * (clock.ts) - the 250 ms tick is only a backup.
 *
 * User interaction always wins: pressing play/pause or skipping during a break
 * stops the RJ immediately and restores the volume.
 */

import { ClipPlayer, speakWithBrowser } from "./audio";
import { AudioClock, type Cancel, VolumeDucker } from "./clock";
import { decideTick, isRJSlot, type Phase } from "./decide";
import { log } from "./log";
import { buildPayload, currentTrack, nextTrackUri } from "./playerState";
import { RJClient, type SegmentResponse } from "./rjClient";
import type { RJSettings } from "./settings";
import { leadTimeMs, planTalkover } from "./talkover";
import { type TalkOverWindows, talkoverWindows, type WindowConfig } from "./timing";
import { trackTiming } from "./timingSources";

const TICK_MS = 250;
const REFETCH_MIN_MS = 25_000;
/** Don't nag: at most one "server unreachable" notification per this period. */
const ERROR_NOTIFY_EVERY_MS = 5 * 60_000;
/** Talk-over: pause the ending song this long before its natural end (stops Spotify auto-advancing). */
const END_MARGIN_MS = 700;
/** Ignore pause events this long after we start the next song (next() can briefly report "paused"). */
const NEXT_SETTLE_MS = 2000;

interface Part {
  buffer: AudioBuffer;
  ms: number;
}

interface Segment {
  /** Track the segment plays after. */
  forUri: string;
  /** Track the segment introduces (null = end of queue). */
  nextUri: string | null;
  kind: "pause" | "talkover";
  response?: SegmentResponse;
  /** Pause mode: the single clip (null = browser voice). */
  buffer?: AudioBuffer | null;
  /** Talk-over mode. */
  windows?: TalkOverWindows;
  parts?: { outro: Part; intro: Part | null };
  /** Talk-over: start this long before the song ends. */
  leadMs?: number;
}

/** A running talk-over sequence (outlives `segment` once the next song starts). */
interface TalkSequence {
  seg: Segment;
  cancels: Cancel[];
  /** We paused the ending song ourselves. */
  expectPause: boolean;
  /** We started the next song (Date.now()), 0 = not yet. */
  nextStartedAt: number;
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
  /** The talk-over sequence in progress, if any. */
  talk: TalkSequence | null = null;
  /** Songs since the RJ last spoke (starts "full" so the first song qualifies). */
  private songsSinceRJ: number;
  /** "Talk after this song" was requested from the menu. */
  private forceNext = false;
  /** Incremented on every (re)fetch; stale async results compare against it. */
  private generation = 0;
  private prefetchTimer: number | undefined;
  private holdTimer: number | undefined;
  private tickTimer: number | undefined;
  private triggerAlarm: Cancel | null = null;
  /** True while *we* are skipping to the next track, so our own songchange isn't treated as a user skip. */
  private transitioning = false;
  private lastErrorNotice = 0;
  readonly player = new ClipPlayer();
  readonly clock = new AudioClock(() => this.player.context());
  readonly ducker = new VolumeDucker(this.clock);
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
    this.abortTalk("stopped");
    this.reset("stopped");
  }

  /** Called when settings change (e.g. disabled from the menu). */
  settingsChanged(): void {
    if (!this.getSettings().enabled) {
      this.abortTalk("disabled");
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
      // Our own next(). In talk-over mode part 2 keeps playing over the new song.
      this.transitioning = false;
    } else if (this.talk) {
      this.abortTalk("user skipped");
    } else if (this.phase === "speaking" || this.phase === "holding") {
      log.info("Song changed during RJ break (user skipped) - stopping RJ");
      this.player.stop();
    }
    this.songsSinceRJ++;
    this.reset("songchange");
    this.schedulePrefetch(this.getSettings().prefetchDelayS);
  }

  private onPlayPause(): void {
    const playing = Spicetify.Player.isPlaying();
    const talk = this.talk;
    if (talk) {
      if (talk.nextStartedAt) {
        // Next song running under part 2: a user pause cuts the RJ.
        if (!playing && !this.transitioning && Date.now() - talk.nextStartedAt > NEXT_SETTLE_MS) {
          this.abortTalk("user paused");
        }
      } else if (playing && talk.expectPause) {
        this.abortTalk("user pressed play during the break");
      } else if (!playing && !talk.expectPause) {
        this.abortTalk("user paused");
      }
      return;
    }
    // Pause mode: the user pressed play while the RJ was talking - the music wins.
    if (this.phase === "speaking" && playing && !this.transitioning) {
      log.info("Playback resumed by user - cutting the RJ short");
      this.player.stop();
      this.phase = "idle";
    }
    this.armTrigger();
  }

  // ---------------------------------------------------------------- prefetch

  private schedulePrefetch(delayS: number): void {
    window.clearTimeout(this.prefetchTimer);
    const s = this.getSettings();
    if (!s.enabled || !isRJSlot(this.songsSinceRJ, s.everyNSongs, this.forceNext)) return;
    this.prefetchTimer = window.setTimeout(() => void this.prefetch(), Math.max(0, delayS) * 1000);
  }

  private windowConfig(s: RJSettings): WindowConfig {
    return {
      defaultOutroMs: s.defaultOutroS * 1000,
      minOutroMs: 3000,
      maxOutroMs: s.maxOutroS * 1000,
      defaultIntroMs: s.defaultIntroS * 1000,
      maxIntroMs: s.maxIntroS * 1000,
      postMarginMs: 300,
    };
  }

  private async prefetch(): Promise<void> {
    const s = this.getSettings();
    const generation = ++this.generation;
    const payload = await buildPayload(s.upcomingCount);
    if (!payload || generation !== this.generation) return;

    const durationMs = Spicetify.Player.getDuration();
    const remaining = durationMs - Spicetify.Player.getProgress();
    if (remaining < 5_000 && !this.forceNext) {
      log.info("Too little of the song left to prepare an RJ break - skipping this one");
      return;
    }

    const next = payload.upcoming[0] ?? null;
    this.segment = { forUri: payload.current.uri, nextUri: next?.uri ?? null, kind: "pause" };
    this.phase = "prefetching";
    const seg = this.segment;

    let windows: TalkOverWindows | undefined;
    if (s.mode === "talkover") {
      const [timingA, timingB] = await Promise.all([
        trackTiming(payload.current.uri, durationMs),
        next ? trackTiming(next.uri, next.duration_ms ?? 0) : Promise.resolve(null),
      ]);
      if (generation !== this.generation) return;
      windows = talkoverWindows({ durationMs, timing: timingA }, timingB ? { timing: timingB } : null, this.windowConfig(s));
      log.info("Talk-over windows", windows, { current: timingA, next: timingB });
    }
    log.info("Requesting RJ segment", payload);

    try {
      void this.player.ensureRunning();
      const response = await this.client.segment({
        ...payload, voice: s.voice || undefined, expressive: s.expressive, talkover: windows,
      });
      if (generation !== this.generation) return; // superseded by a skip / refetch
      seg.response = response;

      const parts = response.parts;
      if (windows && parts?.length && parts.every((p) => p.audio_url && p.duration_ms)) {
        try {
          const [outro, intro] = await Promise.all(parts.map((p) => this.player.load(p.audio_url!)));
          if (generation !== this.generation) return;
          seg.kind = "talkover";
          seg.windows = windows;
          seg.parts = {
            outro: { buffer: outro, ms: outro.duration * 1000 },
            intro: intro ? { buffer: intro, ms: intro.duration * 1000 } : null,
          };
          seg.leadMs = leadTimeMs({ outroWindowMs: windows.outro_ms, part1Ms: seg.parts.outro.ms, fadeMs: s.fadeMs, endMarginMs: END_MARGIN_MS });
        } catch (err) {
          log.warn("Could not load talk-over audio - falling back to a pause break", err);
        }
      }
      if (seg.kind === "pause") {
        seg.buffer = null;
        const single = response.audio_url ?? (parts?.length === 1 ? parts[0].audio_url : null);
        if (single) {
          try {
            seg.buffer = await this.player.load(single);
          } catch (err) {
            log.warn("Could not load RJ audio, will use browser voice if enabled", err);
          }
        }
        if (generation !== this.generation) return;
      }

      log.info(`Segment ready [${seg.kind} | ${response.style} | ${response.mood} | voice ${response.voice}] via ${response.llm_provider} / ${response.tts_provider ?? "browser voice"}`,
        response.timings_ms, parts ?? `"${response.tts_text}"`, response.tts_params);

      // (Re-read through a method: TS would otherwise keep the pre-await narrowing of this.phase.)
      if (this.currentPhase() === "holding") {
        window.clearTimeout(this.holdTimer);
        this.startBreak();
      } else {
        this.phase = "ready";
        this.armTrigger();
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

  // ---------------------------------------------------------------- trigger

  /** When the current segment should start, relative to the end of the song. */
  private triggerMs(): number {
    return this.segment?.kind === "talkover" && this.segment.leadMs ? this.segment.leadMs : this.getSettings().triggerMs;
  }

  /**
   * Schedule a tick for the exact trigger moment on the audio clock, so the
   * break starts on time even when Spotify is in the background (where the
   * regular 250 ms tick may be throttled to once a second or less).
   */
  private armTrigger(): void {
    this.triggerAlarm?.();
    this.triggerAlarm = null;
    if (this.phase !== "ready" || !Spicetify.Player.isPlaying()) return;
    const remaining = Spicetify.Player.getDuration() - Spicetify.Player.getProgress();
    this.triggerAlarm = this.clock.at(Math.max(0, remaining - this.triggerMs()), () => this.tick());
  }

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
      triggerMs: this.triggerMs(),
      refetchMinMs: REFETCH_MIN_MS,
    });
    switch (action) {
      case "speak":
        this.startBreak();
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

  private startBreak(): void {
    this.triggerAlarm?.();
    this.triggerAlarm = null;
    if (this.segment?.kind === "talkover") this.startTalkover();
    else void this.speak();
  }

  // ---------------------------------------------------------------- pause mode

  private async speak(): Promise<void> {
    const seg = this.segment;
    const s = this.getSettings();
    if (!seg?.response) return;
    this.phase = "speaking";
    Spicetify.Player.pause();
    this.showScript(seg);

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

  // ---------------------------------------------------------------- talk-over mode

  private startTalkover(): void {
    const seg = this.segment;
    const s = this.getSettings();
    if (!seg?.response || !seg.parts || !seg.windows) return;

    const remainingMs = Spicetify.Player.getDuration() - Spicetify.Player.getProgress();
    const plan = planTalkover({
      remainingMs,
      outroWindowMs: seg.windows.outro_ms,
      introWindowMs: seg.windows.intro_ms,
      part1Ms: seg.parts.outro.ms,
      part2Ms: seg.parts.intro?.ms ?? null,
      fadeMs: s.fadeMs,
      gapMs: s.gapMs,
      endMarginMs: END_MARGIN_MS,
    });
    log.info("Talk-over starting", { remainingMs, ...plan });

    this.phase = "speaking";
    const talk: TalkSequence = { seg, cancels: [], expectPause: !Spicetify.Player.isPlaying(), nextStartedAt: 0 };
    this.talk = talk;
    this.showScript(seg);

    // Every step runs on the audio clock and is ignored if the sequence was aborted.
    const at = (ms: number, fn: () => void) =>
      talk.cancels.push(this.clock.at(ms, () => this.talk === talk && fn()));

    this.ducker.duck(s.duckLevel, s.fadeMs);
    void this.player.playAt(seg.parts.outro.buffer, plan.part1At, s.volume);
    if (seg.parts.intro && plan.part2At != null) void this.player.playAt(seg.parts.intro.buffer, plan.part2At, s.volume);

    at(plan.pauseAt, () => {
      if (Spicetify.Player.isPlaying()) {
        talk.expectPause = true;
        Spicetify.Player.pause();
      }
    });
    at(plan.nextAt, () => {
      talk.nextStartedAt = Date.now();
      this.songsSinceRJ = 0;
      this.forceNext = false;
      this.resumeMusic(seg.nextUri !== null);
    });
    at(plan.unduckAt, () => this.ducker.restore(s.fadeMs));
    at(plan.endAt, () => this.finishTalk(talk));
  }

  private finishTalk(talk: TalkSequence): void {
    talk.cancels.forEach((c) => c());
    this.talk = null;
    if (this.ducker.active) this.ducker.restore(this.getSettings().fadeMs);
    // Outro-only breaks (end of queue) never see our songchange - clean up here.
    if (this.segment === talk.seg) this.reset("talk-over done");
    log.info("Talk-over finished");
  }

  /** Stop a running talk-over immediately and give the user their volume back. */
  private abortTalk(reason: string): void {
    const talk = this.talk;
    if (!talk) return;
    log.info(`Talk-over aborted (${reason})`);
    talk.cancels.forEach((c) => c());
    this.talk = null;
    this.player.stop();
    this.ducker.restoreNow();
    if (this.phase === "speaking") this.phase = "idle";
  }

  // ---------------------------------------------------------------- helpers

  private showScript(seg: Segment): void {
    if (this.getSettings().showScript && seg.response) {
      Spicetify.showNotification(`🎙 ${moodEmoji(seg.response.mood)} ${seg.response.script}`, false, 8000);
    }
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

  /** Current phase (a method call defeats stale TS narrowing across awaits). */
  currentPhase(): Phase {
    return this.phase;
  }

  private reset(reason: string): void {
    if (this.phase !== "idle") log.info(`reset (${reason}) from phase ${this.phase}`);
    this.generation++;
    window.clearTimeout(this.prefetchTimer);
    window.clearTimeout(this.holdTimer);
    this.triggerAlarm?.();
    this.triggerAlarm = null;
    // A talk-over that already started the next song keeps running on its own.
    if ((this.phase === "speaking" || this.phase === "holding") && !this.talk) this.player.stop();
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
