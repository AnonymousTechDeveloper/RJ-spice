/**
 * Background-proof timing and volume ducking.
 *
 * Chromium throttles page timers when Spotify is minimized or covered
 * (setTimeout/setInterval can fire seconds - or, after a while, a minute -
 * late). The Web Audio clock isn't throttled: audio keeps rendering, and a
 * source node's `onended` event fires on time. AudioClock uses a silent
 * ConstantSourceNode that "ends" at the requested moment as an alarm, and
 * falls back to setTimeout if the AudioContext isn't running.
 */

export type Cancel = () => void;

export class AudioClock {
  constructor(private getContext: () => AudioContext) {}

  /** Call `cb` after `delayMs`. Returns a cancel function. */
  at(delayMs: number, cb: () => void): Cancel {
    const ctx = this.getContext();
    let cancelled = false;
    const fire = () => {
      if (!cancelled) {
        cancelled = true;
        cb();
      }
    };
    if (ctx.state !== "running") {
      const t = window.setTimeout(fire, Math.max(0, delayMs));
      return () => {
        cancelled = true;
        window.clearTimeout(t);
      };
    }
    const src = ctx.createConstantSource();
    const mute = ctx.createGain();
    mute.gain.value = 0; // silent, but connected so the graph actually renders it
    src.connect(mute).connect(ctx.destination);
    src.onended = () => {
      src.disconnect();
      mute.disconnect();
      fire();
    };
    src.start();
    src.stop(ctx.currentTime + Math.max(0, delayMs) / 1000);
    return () => {
      cancelled = true;
      try {
        src.stop();
      } catch {
        /* already stopped */
      }
    };
  }
}

/**
 * Fades Spotify's own volume down ("ducking") and back up.
 * Always call `restore()` (or `restoreNow()`) - the original volume is kept.
 */
export class VolumeDucker {
  private original: number | null = null;
  private cancels: Cancel[] = [];

  constructor(private clock: AudioClock) {}

  get active(): boolean {
    return this.original !== null;
  }

  /** Fade to `level` × the current volume over `fadeMs`. */
  duck(level: number, fadeMs: number): void {
    if (this.original === null) this.original = Spicetify.Player.getVolume();
    this.ramp(this.original, this.original * level, fadeMs);
  }

  /** Fade back to the original volume over `fadeMs`. */
  restore(fadeMs: number): void {
    if (this.original === null) return;
    const original = this.original;
    this.ramp(Spicetify.Player.getVolume(), original, fadeMs, () => (this.original = null));
  }

  /** Jump back to the original volume (used when a break is aborted). */
  restoreNow(): void {
    this.cancelRamp();
    if (this.original !== null) Spicetify.Player.setVolume(this.original);
    this.original = null;
  }

  private cancelRamp(): void {
    this.cancels.forEach((c) => c());
    this.cancels = [];
  }

  private ramp(from: number, to: number, fadeMs: number, done?: () => void): void {
    this.cancelRamp();
    const steps = Math.max(1, Math.round(fadeMs / 60));
    for (let i = 1; i <= steps; i++) {
      // Ease-in-out so the fade sounds natural rather than linear.
      const t = i / steps;
      const eased = t < 0.5 ? 2 * t * t : 1 - (-2 * t + 2) ** 2 / 2;
      this.cancels.push(this.clock.at((fadeMs * i) / steps, () => {
        Spicetify.Player.setVolume(from + (to - from) * eased);
        if (i === steps) done?.();
      }));
    }
  }
}
