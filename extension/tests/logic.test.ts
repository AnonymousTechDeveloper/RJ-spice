// Unit tests for the pure logic (run: npm test). Uses Node's built-in test
// runner with native TypeScript type-stripping (Node >= 22.18).
import assert from "node:assert/strict";
import { test } from "node:test";

import { decideTick, isRJSlot, type TickInput } from "../src/decide.ts";
import { contextTypeFromUri, stripHtml, toRJTrack, upcomingTracks } from "../src/tracks.ts";

const base: TickInput = {
  phase: "ready", isPlaying: true, progressMs: 100_000, durationMs: 200_000,
  currentUri: "spotify:track:a", nextUri: "spotify:track:b",
  segment: { forUri: "spotify:track:a", nextUri: "spotify:track:b" },
  triggerMs: 1200, refetchMinMs: 25_000,
};

test("waits until the end of the song", () => {
  assert.equal(decideTick(base), "none");
  assert.equal(decideTick({ ...base, progressMs: 198_900 }), "speak");
});

test("holds when the segment is still generating at the end", () => {
  assert.equal(decideTick({ ...base, phase: "prefetching", progressMs: 199_500 }), "hold");
});

test("does nothing while paused by the user", () => {
  assert.equal(decideTick({ ...base, isPlaying: false, progressMs: 199_500 }), "none");
});

test("discards after a skip", () => {
  assert.equal(decideTick({ ...base, currentUri: "spotify:track:z" }), "discard");
});

test("refetches when the queue changed and there's time, else discards", () => {
  assert.equal(decideTick({ ...base, nextUri: "spotify:track:c" }), "refetch");
  assert.equal(decideTick({ ...base, nextUri: "spotify:track:c", progressMs: 190_000 }), "discard");
});

test("idle / speaking phases never trigger", () => {
  assert.equal(decideTick({ ...base, phase: "idle", progressMs: 199_500 }), "none");
  assert.equal(decideTick({ ...base, phase: "speaking", progressMs: 199_500 }), "none");
});

test("RJ slot counting", () => {
  assert.equal(isRJSlot(1, 1, false), true);
  assert.equal(isRJSlot(1, 2, false), false);
  assert.equal(isRJSlot(2, 2, false), true);
  assert.equal(isRJSlot(0, 3, true), true);
});

test("toRJTrack handles both object shapes", () => {
  assert.deepEqual(
    toRJTrack({ uri: "spotify:track:1", name: "Song", artists: [{ name: "A" }, { name: "B" }], album: { name: "Alb" }, duration: { milliseconds: 1000 } }),
    { uri: "spotify:track:1", name: "Song", artists: ["A", "B"], album: "Alb", duration_ms: 1000 },
  );
  assert.deepEqual(
    toRJTrack({ uri: "spotify:track:2", metadata: { title: "T", artist_name: "X", "artist_name:1": "Y", album_title: "AL", duration: "2000" } }),
    { uri: "spotify:track:2", name: "T", artists: ["X", "Y"], album: "AL", duration_ms: 2000 },
  );
  assert.equal(toRJTrack({ uri: "spotify:episode:9", name: "Podcast" }), null);
  assert.equal(toRJTrack({ uri: "spotify:delimiter" }), null);
});

test("upcomingTracks skips delimiters and unwraps queue items", () => {
  const items = [
    { contextTrack: { uri: "spotify:delimiter" } },
    { contextTrack: { uri: "spotify:track:1", metadata: { title: "One", artist_name: "A" } } },
    { uri: "spotify:track:2", name: "Two", artists: [{ name: "B" }] },
    { uri: "spotify:track:3", name: "Three", artists: [{ name: "C" }] },
  ];
  assert.deepEqual(upcomingTracks(items, 2).map((t) => t.name), ["One", "Two"]);
});

test("context types and html stripping", () => {
  assert.equal(contextTypeFromUri("spotify:playlist:37i9dQZF1DX"), "playlist");
  assert.equal(contextTypeFromUri("spotify:user:abc:collection"), "collection");
  assert.equal(contextTypeFromUri("spotify:album:xyz"), "album");
  assert.equal(stripHtml('Chill <a href="x">beats</a> &amp; more'), "Chill beats & more");
});
