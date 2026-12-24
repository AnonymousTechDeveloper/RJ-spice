/**
 * Talk-over timeline planner (pure, unit-tested).
 *
 * All times are milliseconds relative to t=0, the moment the sequence starts
 * (Spotify is still playing the ending song A at that point):
 *
 *   0          duck: fade Spotify's volume down over fadeMs
 *   part1At    RJ part 1 ("outro") starts, over A's ending - timed so it ends at pauseAt
 *   pauseAt    pause A just before its natural end (so Spotify doesn't auto-advance)
 *   ...        silence: part 1 may run on here if it was longer than the outro window
 *   nextAt     start song B (ducked) - timed so that part 2 ends exactly when B's vocals begin
 *   part2At    RJ part 2 ("intro") starts, over B's instrumental intro
 *   unduckAt   part 2 ends = B's vocals come in → fade the volume back up
 *   endAt      sequence finished
 *
 *  A ───────────────╮ ducked     ║ (gap) ║  B intro (ducked)  ║ vocals ────▶
 *  RJ               ╰─ part 1 ───╨───────╨──── part 2 ────────╯
 */

export interface PlanInput {
  /** How much of song A is left at t=0. */
  remainingMs: number;
  /** Talk-over windows the server sized the script for. */
  outroWindowMs: number;
  introWindowMs: number;
  /** Real durations of the voiced parts. */
  part1Ms: number;
  part2Ms: number | null;
  fadeMs: number;
  /** Minimum breath between part 1 and part 2 / silence before B. */
  gapMs: number;
  /** Pause A this long before its natural end. */
  endMarginMs: number;
}

export interface TalkOverPlan {
  part1At: number;
  pauseAt: number;
  nextAt: number;
  part2At: number | null;
  unduckAt: number;
  endAt: number;
}

/**
 * How long before A's end the sequence must start: the fade, the part of part 1
 * that fits over the outro window, and the end margin.
 */
export function leadTimeMs(i: Pick<PlanInput, "outroWindowMs" | "part1Ms" | "fadeMs" | "endMarginMs">): number {
  return i.fadeMs + Math.min(i.part1Ms, i.outroWindowMs) + i.endMarginMs;
}

export function planTalkover(i: PlanInput): TalkOverPlan {
  // Pause A shortly before it would end on its own.
  const pauseAt = Math.max(0, i.remainingMs - i.endMarginMs);

  // Part 1 ends at pauseAt if it fits in the outro window; a longer part 1
  // starts at the window's beginning and runs on into the silent gap.
  const overA = Math.min(i.part1Ms, i.outroWindowMs);
  const part1At = Math.max(Math.min(i.fadeMs, pauseAt), pauseAt - overA);
  const part1End = part1At + i.part1Ms;

  if (i.part2Ms == null || i.part2Ms <= 0) {
    // Outro only (e.g. nothing queued): continue once part 1 is done.
    const nextAt = Math.max(pauseAt, part1End) + i.gapMs;
    return { part1At, pauseAt, nextAt, part2At: null, unduckAt: nextAt, endAt: nextAt + i.fadeMs };
  }

  // Part 2 should end exactly when B's vocals begin: part2End = nextAt + introWindow.
  // Constraints: B starts after A is paused (+ a moment of silence), and part 2
  // can't start before part 1 is done (+ a breath). If part 2 is longer than
  // B's intro, B simply starts later (the RJ talks a bit longer in the gap).
  const nextAt = Math.max(pauseAt + i.gapMs, part1End + i.gapMs + i.part2Ms - i.introWindowMs);
  const part2At = nextAt + i.introWindowMs - i.part2Ms;
  const part2End = part2At + i.part2Ms;
  return { part1At, pauseAt, nextAt, part2At, unduckAt: part2End, endAt: part2End + i.fadeMs };
}
