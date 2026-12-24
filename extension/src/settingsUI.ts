/**
 * The settings popup (profile menu → Spotify RJ → Settings…).
 * Plain DOM, styled with Spotify's own CSS variables so it matches any theme.
 *
 * Sections:
 *   Voice    - pick the RJ voice (from the server's GET /voices), preview it
 *              with any mood, upload a new reference clip, delete one, and
 *              toggle mood-based expression.
 *   Behaviour - break style (talk over / pause), timing, frequency, volume.
 *   Talk-over - ducking level, fades, gap and window limits.
 *   Actions  - Save, Test connection, Reset defaults.
 */

import type { RJController } from "./controller";
import type { VoicesResponse } from "./rjClient";
import { DEFAULT_SETTINGS, type RJSettings, saveSettings } from "./settings";

type Field =
  | { key: keyof RJSettings; label: string; help: string; type: "select"; options: [string, string][] }
  | { key: keyof RJSettings; label: string; help: string; type: "checkbox" }
  | { key: keyof RJSettings; label: string; help: string; type: "text" }
  | { key: keyof RJSettings; label: string; help: string; type: "number"; min: number; max: number; step: number };

const FIELDS: Field[] = [
  { key: "enabled", label: "Enabled", help: "Master switch for the RJ.", type: "checkbox" },
  { key: "serverUrl", label: "Server URL", help: "Where the companion server runs.", type: "text" },
  { key: "mode", label: "Break style", help: "Talk over: the RJ speaks over the end of the song and the next song's intro, like radio (music ducked). Pause: music stops while the RJ talks.", type: "select", options: [["talkover", "Talk over the music (radio style)"], ["pause", "Pause the music"]] },
  { key: "everyNSongs", label: "Talk every N songs", help: "1 = between every song.", type: "number", min: 1, max: 20, step: 1 },
  { key: "volume", label: "RJ volume", help: "Volume of the RJ voice only (0 - 1.5).", type: "number", min: 0, max: 1.5, step: 0.05 },
  { key: "triggerMs", label: "Start before end (ms)", help: "Pause the song this long before it ends. If you use Crossfade, set this above the crossfade length.", type: "number", min: 200, max: 15000, step: 100 },
  { key: "prefetchDelayS", label: "Prepare after (s)", help: "Seconds into a song before its talk-break is generated (saves quota on skipped songs).", type: "number", min: 0, max: 120, step: 1 },
  { key: "maxHoldS", label: "Max wait (s)", help: "If the break isn't ready when the song ends, pause up to this long. 0 = skip it instead.", type: "number", min: 0, max: 120, step: 1 },
  { key: "upcomingCount", label: "Upcoming songs sent", help: "How many queued songs the RJ knows about.", type: "number", min: 1, max: 5, step: 1 },
  { key: "browserVoiceFallback", label: "Browser voice fallback", help: "Use the built-in Windows voice when the server sends no audio.", type: "checkbox" },
  { key: "showScript", label: "Show what the RJ says", help: "Display the script as a notification while speaking.", type: "checkbox" },
];

/** Talk-over specific options (shown in their own section). */
const TALKOVER_FIELDS: Field[] = [
  { key: "duckLevel", label: "Music volume while talking", help: "Fraction of your volume the music drops to under the RJ (0.25 = 25%).", type: "number", min: 0, max: 1, step: 0.05 },
  { key: "fadeMs", label: "Fade length (ms)", help: "How long the music takes to fade down / back up.", type: "number", min: 0, max: 5000, step: 100 },
  { key: "gapMs", label: "Gap between songs (ms)", help: "Minimum silence between the two songs.", type: "number", min: 0, max: 5000, step: 50 },
  { key: "maxOutroS", label: "Max talk over song end (s)", help: "Talk over at most this much of the ending song (after its last vocals).", type: "number", min: 3, max: 30, step: 1 },
  { key: "defaultOutroS", label: "Outro if unknown (s)", help: "Used when the song has no synced lyrics / analysis.", type: "number", min: 3, max: 30, step: 1 },
  { key: "maxIntroS", label: "Max talk over next intro (s)", help: "Talk over at most this much of the next song's intro.", type: "number", min: 0, max: 30, step: 1 },
  { key: "defaultIntroS", label: "Intro if unknown (s)", help: "Used when the next song's vocal start is unknown - keep it short so the RJ doesn't talk over the singer.", type: "number", min: 0, max: 30, step: 1 },
];

/** Line used by the Preview button. The [chuckle] cue is dropped by the server for non-Turbo models. */
const PREVIEW_TEXT = "Hey there, you're tuned in to the RJ. [chuckle] I've got a great one lined up for you, so stay right there.";

const css = `
.srj{display:flex;flex-direction:column;gap:14px;font-size:14px}
.srj h3{margin:8px 0 0;font-size:16px}
.srj-row{display:grid;grid-template-columns:1fr 200px;gap:4px 16px;align-items:center}
.srj-row small,.srj-note{grid-column:1/-1;color:var(--spice-subtext);font-size:12px}
.srj input[type=text],.srj input[type=number],.srj select{width:100%;box-sizing:border-box;padding:6px 8px;border-radius:4px;border:1px solid var(--spice-button-disabled);background:var(--spice-main);color:var(--spice-text)}
.srj input[type=checkbox]{justify-self:end;width:18px;height:18px}
.srj-line{display:flex;gap:8px;align-items:center;flex-wrap:wrap}
.srj-line > select,.srj-line > input[type=text]{flex:1;min-width:140px;width:auto}
.srj-actions{display:flex;gap:8px;flex-wrap:wrap}
.srj button{padding:8px 16px;border-radius:500px;border:none;cursor:pointer;font-weight:700;background:var(--spice-button);color:var(--spice-main)}
.srj button.secondary{background:transparent;color:var(--spice-text);border:1px solid var(--spice-subtext)}
.srj button:disabled{opacity:.5;cursor:default}
.srj pre{white-space:pre-wrap;font-size:12px;margin:0;padding:8px;border-radius:4px;background:var(--spice-card);color:var(--spice-text);max-height:180px;overflow:auto}
`;

/** Tiny DOM helper: create an element, assign properties, append children. */
function el<K extends keyof HTMLElementTagNameMap>(tag: K, props: Record<string, unknown> = {}, ...children: (Node | string)[]): HTMLElementTagNameMap[K] {
  const node = document.createElement(tag);
  Object.assign(node, props);
  node.append(...children);
  return node;
}

function button(label: string, onClick: () => unknown, secondary = true): HTMLButtonElement {
  const b = el("button", { textContent: label, className: secondary ? "secondary" : "" });
  b.onclick = async (e) => {
    e.preventDefault();
    b.disabled = true;
    try {
      await onClick();
    } finally {
      b.disabled = false;
    }
  };
  return b;
}

export function openSettings(controller: RJController, current: RJSettings, onSave: (s: RJSettings) => void): void {
  const root = el("div", { className: "srj" });
  root.innerHTML = `<style>${css}</style>`;
  const output = el("pre", { textContent: "Tip: “Test connection” checks the server, LLM and TTS status." });
  const say = (text: string) => (output.textContent = text);

  // ------------------------------------------------------------------ Voice
  const voiceSelect = el("select");
  const moodSelect = el("select");
  const expressive = el("input", { type: "checkbox", checked: current.expressive });
  const fileInput = el("input", { type: "file", accept: ".wav,.mp3,.flac,.ogg,audio/*" });
  const nameInput = el("input", { type: "text", placeholder: "Name for the new voice" });
  const voiceNote = el("div", { className: "srj-note", textContent: "Loading voices…" });
  let selectedVoice = current.voice;

  const fillVoices = (data: VoicesResponse | null) => {
    voiceSelect.replaceChildren();
    if (!data) {
      voiceSelect.append(el("option", { value: selectedVoice, textContent: selectedVoice || "Server default" }));
      voiceNote.textContent = "Server unreachable - start it to see and manage voices.";
      return;
    }
    const defaultName = data.voices.find((v) => v.id === data.default)?.name ?? data.default;
    voiceSelect.append(el("option", { value: "", textContent: `Server default (${defaultName})` }));
    for (const v of data.voices) voiceSelect.append(el("option", { value: v.id, textContent: v.name }));
    if (selectedVoice && !data.voices.some((v) => v.id === selectedVoice)) selectedVoice = ""; // deleted meanwhile
    voiceSelect.value = selectedVoice;

    moodSelect.replaceChildren(el("option", { value: "", textContent: "Neutral" }));
    for (const m of data.moods) moodSelect.append(el("option", { value: m.name, textContent: m.name, title: m.hint }));

    const model = data.tts_model ? `Chatterbox ${data.tts_model}` : "TTS off (browser voice)";
    const how = data.tts_model === "turbo"
      ? "style tags such as [happy]/[dramatic]/[whispering] plus occasional sound cues ([chuckle], [sigh]…)"
      : data.tts_model === "standard"
        ? "emotion exaggeration and pacing"
        : "nothing (no server voice)";
    voiceNote.textContent = `Model: ${model}. Expression uses ${how}. Voices are reference clips in server/voices/ - upload a clean 7-15 s recording of one speaker (more than 5 s). Only use voices you have the right to use.`;
  };

  const refreshVoices = async () => {
    try {
      fillVoices(await controller.client.voices());
    } catch {
      fillVoices(null);
    }
  };
  voiceSelect.onchange = () => (selectedVoice = voiceSelect.value);

  const previewBtn = button("Preview", async () => {
    say("Generating preview…");
    try {
      const res = await controller.client.speak(PREVIEW_TEXT, voiceSelect.value, moodSelect.value);
      const buffer = await controller.player.load(res.audio_url);
      say(`Playing ${voiceSelect.selectedOptions[0]?.textContent ?? "voice"} - mood: ${moodSelect.value || "neutral"} (${(res.duration_ms / 1000).toFixed(1)}s)…`);
      await controller.player.play(buffer, read().volume);
      say("Done.");
    } catch (err) {
      say(`✗ ${(err as Error).message}`);
    }
  });

  const deleteBtn = button("Delete voice", async () => {
    const id = voiceSelect.value;
    if (!id || id === "builtin") return say("Pick an uploaded voice to delete (the built-in one can't be deleted).");
    if (!confirm(`Delete voice "${voiceSelect.selectedOptions[0]?.textContent}"? This removes the clip from server/voices/.`)) return;
    try {
      await controller.client.deleteVoice(id);
      selectedVoice = "";
      await refreshVoices();
      say(`Deleted ${id}.`);
    } catch (err) {
      say(`✗ ${(err as Error).message}`);
    }
  });

  const uploadBtn = button("Upload voice", async () => {
    const file = fileInput.files?.[0];
    if (!file) return say("Choose an audio file first (WAV recommended, 7-15 s, one speaker, no music).");
    say(`Uploading ${file.name} and preparing the voice…`);
    try {
      const voice = await controller.client.uploadVoice(file, nameInput.value.trim() || file.name.replace(/\.[^.]+$/, ""));
      selectedVoice = voice.id;
      await refreshVoices();
      fileInput.value = "";
      nameInput.value = "";
      say(`Added voice "${voice.name}" and selected it. Press Preview to hear it, then Save.`);
    } catch (err) {
      say(`✗ ${(err as Error).message}`);
    }
  });

  root.append(
    el("h3", { textContent: "Voice" }),
    el("label", { className: "srj-row" }, el("span", { textContent: "RJ voice" }), voiceSelect),
    el("label", { className: "srj-row" },
      el("span", { textContent: "Expressive voice (mood-based)" }), expressive,
      el("small", { textContent: "The RJ picks a mood for every break (energetic, chill, dramatic, hushed…) and the voice follows it." })),
    el("div", { className: "srj-line" }, el("span", { textContent: "Preview mood:" }), moodSelect, previewBtn, deleteBtn),
    el("div", { className: "srj-line" }, fileInput, nameInput, uploadBtn),
    voiceNote,
    el("h3", { textContent: "Behaviour" }),
  );

  // -------------------------------------------------- Behaviour + Talk-over
  const ALL_FIELDS = [...FIELDS, ...TALKOVER_FIELDS];
  const inputs = new Map<keyof RJSettings, HTMLInputElement | HTMLSelectElement>();
  const render = (field: Field) => {
    let input: HTMLInputElement | HTMLSelectElement;
    const value = current[field.key];
    if (field.type === "select") {
      input = el("select");
      for (const [v, label] of field.options) input.append(el("option", { value: v, textContent: label }));
      input.value = String(value);
    } else {
      input = el("input", { type: field.type });
      if (field.type === "checkbox") input.checked = Boolean(value);
      else input.value = String(value);
      if (field.type === "number") Object.assign(input, { min: String(field.min), max: String(field.max), step: String(field.step) });
    }
    inputs.set(field.key, input);
    root.append(el("label", { className: "srj-row" }, el("span", { textContent: field.label }), input,
      el("small", { textContent: field.help })));
  };
  FIELDS.forEach(render);
  root.append(el("h3", { textContent: "Talk-over" }),
    el("div", { className: "srj-note", textContent: "Used when Break style is \u201cTalk over the music\u201d. The RJ times itself to the songs' vocals using Spotify's synced lyrics (or audio analysis); when those are missing, the \u201cif unknown\u201d values are used. Turn Spotify's Crossfade off for best results." }));
  TALKOVER_FIELDS.forEach(render);

  const read = (): RJSettings => {
    const next: Record<string, unknown> = { ...current };
    for (const field of ALL_FIELDS) {
      const input = inputs.get(field.key)!;
      if (field.type === "checkbox") next[field.key] = (input as HTMLInputElement).checked;
      else if (field.type === "number") {
        const n = Number(input.value);
        next[field.key] = Number.isFinite(n) ? Math.min(field.max, Math.max(field.min, n)) : DEFAULT_SETTINGS[field.key];
      } else next[field.key] = input.value.trim() || DEFAULT_SETTINGS[field.key];
    }
    next.voice = voiceSelect.value;
    next.expressive = expressive.checked;
    return next as unknown as RJSettings;
  };

  // ---------------------------------------------------------------- Actions
  root.append(el("div", { className: "srj-actions" },
    button("Save", () => {
      const s = read();
      saveSettings(s);
      onSave(s);
      Spicetify.showNotification("RJ settings saved");
      Spicetify.PopupModal.hide();
    }, false),
    button("Test connection", async () => {
      say("Checking…");
      try {
        const h = await controller.client.health();
        const llm = (h.llm ?? []).map((p: any) =>
          p.provider === "gemini"
            ? `gemini: ${p.configured ? "key set" : "NO KEY"}${(p.models ?? []).map((m: any) => `\n   - ${m.model}${m.cooling_down_s ? ` (cooling down ${m.cooling_down_s}s)` : ""}`).join("")}`
            : `ollama ${p.model}: ${p.reachable ? (p.model_pulled ? "ready" : "model not pulled") : "not running"}`);
        say(`Server OK (v${h.version})\nLLM:\n ${llm.join("\n ")}\nTTS: ${h.tts.state}${h.tts.device ? ` on ${h.tts.device}` : ""}${h.tts.error ? `\n  ${h.tts.error}` : ""}\nGrounding: ${h.grounding.enabled ? "on" : "off"}${h.grounding.lastfm ? " (+Last.fm)" : ""}`);
        await refreshVoices();
      } catch (err) {
        say(`✗ ${(err as Error).message}\nIs the server running? See docs/setup-server.md`);
      }
    }),
    button("Reset defaults", () => {
      for (const field of ALL_FIELDS) {
        const input = inputs.get(field.key)!;
        if (field.type === "checkbox") (input as HTMLInputElement).checked = Boolean(DEFAULT_SETTINGS[field.key]);
        else input.value = String(DEFAULT_SETTINGS[field.key]);
      }
      expressive.checked = DEFAULT_SETTINGS.expressive;
      selectedVoice = DEFAULT_SETTINGS.voice;
      voiceSelect.value = selectedVoice;
    }),
  ), output);

  Spicetify.PopupModal.display({ title: "Spotify RJ", content: root, isLarge: true });
  void refreshVoices();
}
