/**
 * Pure decision logic for the RJ state machine, evaluated on every tick
 * (~4x per second). Kept free of Spicetify globals so it can be unit-tested.
 *
 * Phases:
 *   idle        - nothing prepared for this song (not an RJ slot, or disabled)
 *   prefetching - waiting for the server to write + voice the segment
 *   ready       - audio is decoded and waiting for the end of the song
 *   holding     - song ended before the segment was ready; playback is paused
 *                 while we wait (up to `maxHoldMs`)
 *   speaking    - Spotify is paused and the RJ is talking
 */

export type Phase = "idle" | "prefetching" | "ready" | "holding" | "speaking";

export type TickAction =
  | "none"
  | "speak" //  pause Spotify and play the prepared segment now
  | "hold" //   pause Spotify and wait for the segment that is still being generated
  | "refetch" // the queue changed and there's time to regenerate the segment
  | "discard"; // the prepared segment no longer applies and there's no time to redo it

export interface TickInput {
  phase: Phase;
  isPlaying: boolean;
  progressMs: number;
  durationMs: number;
  currentUri: string | null;
  nextUri: string | null;
  /** Which transition the prepared/in-flight segment was generated for. */
  segment: { forUri: string; nextUri: string | null } | null;
  /** Start the RJ when this little of the song is left. */
  triggerMs: number;
  /** Only regenerate after a queue change if at least this much song is left. */
  refetchMinMs: number;
}

export function decideTick(i: TickInput): TickAction {
  if (!i.segment || (i.phase !== "ready" && i.phase !== "prefetching")) return "none";
  // The user skipped to another song: whatever we prepared is for the wrong song.
  if (i.currentUri !== i.segment.forUri) return "discard";

  const remaining = i.durationMs - i.progressMs;
  // The queue changed (user reordered/added/shuffled): the intro would be wrong.
  if (i.nextUri !== i.segment.nextUri) return remaining > i.refetchMinMs ? "refetch" : "discard";

  if (!i.isPlaying || i.durationMs <= 0) return "none";
  if (remaining > i.triggerMs) return "none";
  return i.phase === "ready" ? "speak" : "hold";
}

/** Whether the song that just started should end with an RJ break. */
export function isRJSlot(songsSinceLastRJ: number, everyNSongs: number, forced: boolean): boolean {
  return forced || songsSinceLastRJ >= Math.max(1, everyNSongs);
}
