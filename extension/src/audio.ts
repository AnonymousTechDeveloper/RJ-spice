/**
 * Plays the RJ's voice.
 *
 * Primary path: fetch the WAV, decode it with the Web Audio API and play it
 * through a GainNode (so the RJ volume is independent of Spotify's volume).
 * The clip is decoded *before* the song ends, so playback starts instantly.
 *
 * Fallback: the browser's built-in `speechSynthesis` (Windows voices), used
 * when the server returns text only (TTS_PROVIDER=none or TTS failure).
 */

import { log } from "./log";

export class ClipPlayer {
  private ctx: AudioContext | null = null;
  private source: AudioBufferSourceNode | null = null;
  private finish: (() => void) | null = null;
  /** Clips scheduled with playAt() (talk-over mode). */
  private scheduled = new Set<AudioBufferSourceNode>();

  /** The shared AudioContext (also drives the background-proof AudioClock). */
  context(): AudioContext {
    this.ctx ??= new AudioContext();
    return this.ctx;
  }

  /** Try to get the AudioContext running (it may start suspended until the page has had user interaction). */
  async ensureRunning(): Promise<boolean> {
    const ctx = this.context();
    if (ctx.state === "suspended") {
      try {
        await ctx.resume();
      } catch {
        /* ignore */
      }
    }
    return ctx.state === "running";
  }

  /**
   * Schedule a clip to start in `delayMs` on the audio clock (sample-accurate,
   * not affected by background timer throttling). Resolves when it has ended.
   */
  playAt(buffer: AudioBuffer, delayMs: number, volume: number): Promise<void> {
    const ctx = this.context();
    const source = ctx.createBufferSource();
    const gain = ctx.createGain();
    gain.gain.value = volume;
    source.buffer = buffer;
    source.connect(gain).connect(ctx.destination);
    this.scheduled.add(source);
    return new Promise<void>((resolve) => {
      source.onended = () => {
        this.scheduled.delete(source);
        resolve();
      };
      source.start(ctx.currentTime + Math.max(0, delayMs) / 1000);
    });
  }

  /** Download and decode a clip ahead of time. */
  async load(url: string): Promise<AudioBuffer> {
    const res = await fetch(url);
    if (!res.ok) throw new Error(`audio download failed: ${res.status}`);
    return await this.context().decodeAudioData(await res.arrayBuffer());
  }

  /** Play a decoded clip; resolves when it ends or is stopped. */
  async play(buffer: AudioBuffer, volume: number): Promise<void> {
    const ctx = this.context();
    if (ctx.state === "suspended") await ctx.resume();
    this.stop();
    const source = ctx.createBufferSource();
    const gain = ctx.createGain();
    gain.gain.value = volume;
    source.buffer = buffer;
    source.connect(gain).connect(ctx.destination);
    this.source = source;
    await new Promise<void>((resolve) => {
      this.finish = resolve;
      source.onended = () => resolve();
      source.start();
    });
    this.source = null;
    this.finish = null;
  }

  /** Stop whatever is playing or scheduled (clips or browser speech). */
  stop(): void {
    for (const s of this.scheduled) {
      try {
        s.stop();
      } catch {
        /* not started yet / already stopped */
      }
    }
    this.scheduled.clear();
    try {
      this.source?.stop();
    } catch {
      /* already stopped */
    }
    this.source = null;
    this.finish?.();
    this.finish = null;
    if (typeof speechSynthesis !== "undefined") speechSynthesis.cancel();
  }
}

/** Speak with the browser's built-in voice. Resolves when done (or after a safety timeout). */
export function speakWithBrowser(text: string, volume: number): Promise<void> {
  if (typeof speechSynthesis === "undefined") {
    log.warn("speechSynthesis is not available in this client");
    return Promise.resolve();
  }
  return new Promise((resolve) => {
    const utterance = new SpeechSynthesisUtterance(text);
    utterance.volume = Math.min(1, volume);
    utterance.rate = 1.02;
    // Prefer a natural-sounding English voice if Windows has one.
    const voices = speechSynthesis.getVoices();
    utterance.voice =
      voices.find((v) => /natural|neural/i.test(v.name) && v.lang.startsWith("en")) ??
      voices.find((v) => v.lang.startsWith("en")) ??
      null;
    // ~2.5 words per second, plus margin: never block playback forever.
    const safety = setTimeout(resolve, (text.split(/\s+/).length / 2.5 + 6) * 1000);
    utterance.onend = utterance.onerror = () => {
      clearTimeout(safety);
      resolve();
    };
    speechSynthesis.speak(utterance);
  });
}
