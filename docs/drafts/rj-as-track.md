# Draft: the RJ as a real "track" (Local Files)

Status: **idea, not implemented.** Needs a feasibility test first (see below).

## Idea

Instead of pausing Spotify and playing the RJ clip through the extension, make each talk-break
a **real track** that Spotify itself plays, similar to how Spotify DJ's voice segments appear in
the queue.

1. While a song plays, the server writes the break as an **MP3 with ID3 tags** (title
   "RJ Nova · up next: Levitating", artist "RJ Radio", cover art) into a folder that Spotify
   watches as a *Local Files* source.
2. The extension queues that local file with `Spicetify.addToQueue([{ uri: "spotify:local:…" }])`,
   so Spotify plays song → RJ → next song **natively**.
3. Optional "own window": when the current track is an RJ clip, the extension shows a panel with
   the script (captions), mood and facts.

## Why

- Works with Spotify minimized or in the background (no reliance on throttled page timers; the
  break is queued minutes in advance).
- No pause/resume, nothing cut off at the end of a song. Spotify's crossfade blends the RJ in.
- Shows in Now Playing, can be skipped with the normal button, and follows Spotify's volume.
- Removes most of the end-of-song timing logic (trigger, hold, stale-segment handling).

## Unknowns to test first

1. **Indexing speed:** how quickly does Spotify notice a new file in a Local Files folder? This
   is the deciding test. If it takes minutes or a restart, the idea fails.
2. **Queueing local files from code:** does `addToQueue` accept a built `spotify:local:artist:album:title:seconds`
   URI (URL-encoded, `+` for spaces)?
3. **Queue position:** `addToQueue` appends to the end of the manual queue. With user-queued songs
   the RJ would play after them. Is there an internal "play next" (e.g. `Platform.PlayerAPI`)?
4. **Format:** Spotify local files don't play WAV. The server needs MP3 encoding (`lameenc` has wheels
   and needs no ffmpeg) plus ID3 tags (`mutagen`).
5. **Clutter:** RJ clips appear in Local Files and possibly listening history; old clips must be
   deleted automatically.
6. **Spotify Free** may restrict queueing.

## Feasibility test (≈10 minutes)

- Server: a debug endpoint that writes one tagged RJ MP3 into e.g. `server/data/local-tracks/`.
- User: add that folder in *Spotify Settings → Local Files*, then run a DevTools snippet that
  queues the file.
- Record: did it appear? After how long? Did it play next? Did crossfade apply?

If it works, it becomes the main playback mode, with the current pause → talk → resume mode as the
fallback.

## Related

- Talk-over / ducking: implemented on `feature/talk-over`, see [../talk-over.md](../talk-over.md). It could combine with this idea.
  Spotify crossfade would naturally overlap an RJ track with the end of one song and the start of the next.
