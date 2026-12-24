/** HTTP client for the companion server (see docs/api.md). */

import type { SegmentPayload } from "./playerState";
import type { TalkOverWindows } from "./timing";

export interface SegmentResponse {
  id: string;
  /** Display text (no voice tags). */
  script: string;
  /** Exact text the TTS spoke, may include cues like [chuckle]. */
  tts_text: string;
  style: string;
  mood: string;
  voice: string;
  tts_params: Record<string, unknown>;
  audio_url: string | null;
  llm_provider: string;
  tts_provider: string | null;
  facts_used: string[];
  timings_ms: Record<string, number>;
  /** Talk-over mode: separately voiced parts ("outro", "intro"). */
  parts?: SegmentPart[] | null;
}

export interface SegmentPart {
  name: "outro" | "intro" | string;
  script: string;
  tts_text: string;
  word_budget: number;
  audio_url: string | null;
  duration_ms: number | null;
}

export interface VoiceInfo {
  id: string;
  name: string;
  builtin: boolean;
}

export interface VoicesResponse {
  default: string;
  voices: VoiceInfo[];
  moods: { name: string; hint: string }[];
  tts_model: string | null;
  expressive_default: boolean;
  sound_tags: string[];
}

export class ServerError extends Error {
  constructor(message: string, readonly status?: number) {
    super(message);
  }
}

async function request<T>(url: string, init: RequestInit = {}, timeoutMs = 90_000): Promise<T> {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), timeoutMs);
  try {
    const res = await fetch(url, { ...init, signal: ctrl.signal });
    if (!res.ok) {
      let detail = res.statusText;
      try {
        detail = (await res.json()).detail ?? detail;
      } catch {
        /* not JSON */
      }
      throw new ServerError(`${res.status}: ${detail}`, res.status);
    }
    return (await res.json()) as T;
  } catch (err) {
    if (err instanceof ServerError) throw err;
    throw new ServerError(`Cannot reach the RJ server at ${url} (${(err as Error).message})`);
  } finally {
    clearTimeout(timer);
  }
}

export class RJClient {
  constructor(private baseUrl: () => string) {}

  private url(path: string): string {
    return this.baseUrl().replace(/\/+$/, "") + path;
  }

  /** Ask the server to write and voice one talk-break. */
  segment(payload: SegmentPayload & { style?: string; voice?: string; expressive?: boolean; talkover?: TalkOverWindows }): Promise<SegmentResponse> {
    return request(this.url("/segment"), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
  }

  /** Voice arbitrary text with a voice and optional mood preset (the "Preview" button). */
  speak(text: string, voice?: string, mood?: string): Promise<{ id: string; audio_url: string; duration_ms: number }> {
    return request(this.url("/tts"), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text, voice: voice || undefined, mood: mood || undefined }),
    });
  }

  /** Available voices, moods and the server's TTS model. */
  voices(): Promise<VoicesResponse> {
    return request(this.url("/voices"), {}, 5_000);
  }

  /** Upload a reference clip as a new voice (validated by the server's TTS model). */
  uploadVoice(file: File, name: string): Promise<VoiceInfo> {
    const form = new FormData();
    form.append("file", file);
    form.append("name", name);
    return request(this.url("/voices"), { method: "POST", body: form }, 120_000);
  }

  deleteVoice(id: string): Promise<{ deleted: string }> {
    return request(this.url(`/voices/${encodeURIComponent(id)}`), { method: "DELETE" });
  }

  health(): Promise<any> {
    return request(this.url("/health"), {}, 5_000);
  }
}
