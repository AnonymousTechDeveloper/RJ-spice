// Unit tests for talk-over: vocal timing extraction, window sizing and the timeline planner.
import assert from "node:assert/strict";
import { test } from "node:test";

import { leadTimeMs, planTalkover, type PlanInput } from "../src/talkover.ts";
import { talkoverWindows, timingFromLyrics, timingFromSections, UNKNOWN_TIMING, type WindowConfig } from "../src/timing.ts";

const cfg: WindowConfig = { defaultOutroMs: 8000, minOutroMs: 3000, maxOutroMs: 12000, defaultIntroMs: 5000, maxIntroMs: 15000, postMarginMs: 300 };

test("lyrics: first/last sung line, ignoring ♪ and empty lines", () => {
  const t = timingFromLyrics([
    { startMs: 0, words: "♪" },
    { startMs: 14_200, words: "Load up on guns" },
    { startMs: 200_000, endMs: 205_000, words: "A denial" },
    { startMs: 290_000, words: "" },
  ], 301_000);
  assert.deepEqual(t, { vocalStartMs: 14_200, vocalEndMs: 205_000, source: "lyrics" });
  // No end time on the last line: assume ~4 s.
  assert.equal(timingFromLyrics([{ startMs: 10_000, words: "la" }, { startMs: 180_000, words: "end" }], 200_000)?.vocalEndMs, 184_000);
  assert.equal(timingFromLyrics([{ startMs: 0, words: "♪" }], 1000), null);
});

test("analysis sections: plausible intro/outro only", () => {
  const secs = [{ startMs: 0, durationMs: 12_000 }, { startMs: 12_000, durationMs: 150_000 }, { startMs: 162_000, durationMs: 38_000 }];
  assert.deepEqual(timingFromSections(secs, 200_000), { vocalStartMs: 12_000, vocalEndMs: 162_000, source: "analysis" });
  assert.equal(timingFromSections(secs.slice(0, 2), 200_000), null);
});

test("windows: from timings, clamped, defaults when unknown", () => {
  const a = { durationMs: 200_000, timing: { vocalStartMs: 5000, vocalEndMs: 190_000, source: "lyrics" as const } };
  const b = { timing: { vocalStartMs: 9000, vocalEndMs: null, source: "lyrics" as const } };
  assert.deepEqual(talkoverWindows(a, b, cfg), { outro_ms: 10_000, intro_ms: 8700 });
  // Long instrumental outro / intro are capped; unknown timings use defaults; no next song = no intro.
  const longA = { durationMs: 300_000, timing: { vocalStartMs: 1000, vocalEndMs: 200_000, source: "lyrics" as const } };
  assert.deepEqual(talkoverWindows(longA, { timing: { ...b.timing, vocalStartMs: 40_000 } }, cfg), { outro_ms: 12_000, intro_ms: 15_000 });
  assert.deepEqual(talkoverWindows({ durationMs: 200_000, timing: UNKNOWN_TIMING }, { timing: UNKNOWN_TIMING }, cfg), { outro_ms: 8000, intro_ms: 5000 });
  assert.deepEqual(talkoverWindows(a, null, cfg).intro_ms, 0);
  // Song ends right after the vocals: still talk over a minimum outro.
  assert.equal(talkoverWindows({ durationMs: 200_000, timing: { ...a.timing, vocalEndMs: 199_500 } }, b, cfg).outro_ms, 3000);
});

const base: PlanInput = { remainingMs: 10_000, outroWindowMs: 8000, introWindowMs: 6000, part1Ms: 6000, part2Ms: 4000, fadeMs: 1500, gapMs: 400, endMarginMs: 700 };

test("plan: everything fits - part 1 ends at the pause, part 2 ends at the vocals", () => {
  const p = planTalkover(base);
  assert.deepEqual(p, { part1At: 3300, pauseAt: 9300, nextAt: 9700, part2At: 11_700, unduckAt: 15_700, endAt: 17_200 });
  assert.equal(p.part1At + base.part1Ms, p.pauseAt);
  assert.equal(p.part2At! + base.part2Ms!, p.nextAt + base.introWindowMs); // hits the post
});

test("plan: long part 1 spills into the gap", () => {
  const p = planTalkover({ ...base, remainingMs: 10_200, part1Ms: 12_000 });
  assert.equal(p.part1At, 1500);
  assert.equal(p.pauseAt, 9500);
  assert.ok(p.part2At! >= p.part1At + 12_000 + base.gapMs); // no overlapping speech
  assert.equal(p.part2At! + 4000, p.nextAt + base.introWindowMs);
});

test("plan: part 2 longer than the intro - next song starts later, RJ talks in the silence", () => {
  const p = planTalkover({ ...base, remainingMs: 7200, part1Ms: 5000, part2Ms: 8000, introWindowMs: 3000 });
  assert.equal(p.part2At, 6900); // right after part 1 + gap, while nothing plays
  assert.equal(p.nextAt, 11_900); // B starts 5 s into part 2
  assert.equal(p.unduckAt, 14_900); // = B's vocals
});

test("plan: outro only (nothing queued)", () => {
  const p = planTalkover({ ...base, part2Ms: null });
  assert.equal(p.part2At, null);
  assert.equal(p.nextAt, p.pauseAt + base.gapMs);
});

test("plan: started late still produces a sane order", () => {
  const p = planTalkover({ ...base, remainingMs: 2000 });
  assert.ok(p.part1At <= p.pauseAt && p.pauseAt <= p.nextAt && p.nextAt <= p.unduckAt && p.unduckAt <= p.endAt);
});

test("lead time", () => {
  assert.equal(leadTimeMs({ outroWindowMs: 8000, part1Ms: 6000, fadeMs: 1500, endMarginMs: 700 }), 8200);
  assert.equal(leadTimeMs({ outroWindowMs: 8000, part1Ms: 12_000, fadeMs: 1500, endMarginMs: 700 }), 10_200);
});
