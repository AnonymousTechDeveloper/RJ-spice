# Extension setup

The extension is a single JavaScript file (`extension/dist/rj-spice.js`) that Spicetify
injects into the Spotify desktop client.

## Prerequisites

- Spotify desktop from spotify.com (not the Microsoft Store version).
- Spicetify installed and applied at least once (`spicetify backup apply`). Check with `spicetify -v`.
- Node.js ≥ 22.18 (`node -v`).

## Build and install

From PowerShell (or WSL; the deploy script handles both):

```powershell
cd D:\dev\RJ-spice\extension
npm install
npm run install-extension
```

`install-extension` runs three steps:

1. `npm run build` bundles `src/` with esbuild into `dist/rj-spice.js`.
2. It copies the file into `%APPDATA%\spicetify\Extensions\`.
3. It runs `spicetify config extensions rj-spice.js` and `spicetify apply`, which restarts Spotify.

Doing the same by hand:

```powershell
npm run build
copy dist\rj-spice.js $env:APPDATA\spicetify\Extensions\
spicetify config extensions rj-spice.js
spicetify apply
```

### Updating after code changes

```powershell
npm run deploy      # build + copy (no restart)
spicetify apply     # or, with DevTools enabled, reload Spotify with Ctrl+Shift+R
```

`npm run watch` rebuilds on every save, but you still need to copy and reload.

### Upgrading from SpotifyRJ (before the rename)

The project used to be called SpotifyRJ and the extension file `spotify-rj.js`. `npm run install-extension`
deletes the old file from the Extensions folder and unregisters it, so the old and new builds don't both
run. Doing it by hand:

```powershell
spicetify config extensions spotify-rj.js-
del $env:APPDATA\spicetify\Extensions\spotify-rj.js
spicetify apply
```

Saved settings carry over: the extension falls back to the old `spotify-rj:settings` key until you save again.

### Uninstall

```powershell
spicetify config extensions rj-spice.js-
spicetify apply
```

## Using it

Click your **avatar (top right) → RJ-spice**:

| Item | Action |
|---|---|
| **Enabled** | Toggle the RJ on or off (the tick shows the state). |
| **Talk after this song** | Force a break at the end of the current song, regardless of the frequency setting. Useful for testing. |
| **Settings…** | Open the settings popup. |

### Settings

**Voice** (details in [voices-and-expression.md](voices-and-expression.md)):

| Control | What it does |
|---|---|
| RJ voice | Which voice speaks: *Server default*, *Built-in*, or any clip in `server/voices/`. |
| Expressive voice (mood-based) | On by default. The RJ picks a mood per break (energetic, chill, dramatic, hushed…) and the voice follows it. |
| Preview mood + **Preview** | Speak a sample line with the selected voice and mood. |
| **Delete voice** | Remove the selected uploaded voice from the server. |
| File + name + **Upload voice** | Add a reference clip (7–15 s, one speaker, more than 5 s) as a new voice. The server validates it and selects it. |

**Behaviour:**

| Setting | Default | Meaning |
|---|---|---|
| Server URL | `http://127.0.0.1:8765` | Where the companion server runs. |
| Break style | Talk over | *Talk over the music*: the RJ speaks over the outro and the next intro (ducked, see [talk-over.md](talk-over.md)). *Pause the music*: stop, talk, play. |
| Talk every N songs | `1` | 1 = between every song. Higher values save LLM quota. |
| RJ volume | `1.0` | Volume of the RJ voice only (0–1.5). |
| Start before end (ms) | `1200` | The RJ starts this long before the song ends (that bit of the song is skipped). **With Crossfade on, set this above the crossfade length.** |
| Prepare after (s) | `8` | How far into a song before its break is generated. Songs skipped earlier cost nothing. |
| Max wait (s) | `20` | If the break isn't ready when the song ends, Spotify stays paused up to this long. 0 = skip the break instead. |
| Upcoming songs sent | `3` | How many queued songs the RJ knows about (it may tease them). |
| Browser voice fallback | on | When the server sends text only, read it with the Windows voice. |
| Show what the RJ says | on | Show the script as a notification while speaking. |

**Talk-over** (used when Break style is *Talk over*): music volume while talking (0.25), fade length (1500 ms), gap between songs (400 ms), max/unknown outro (12 s / 8 s), max/unknown intro (15 s / 5 s). Details in [talk-over.md](talk-over.md#settings).

Buttons:

- **Test connection** calls `/health`, shows the LLM, TTS and grounding status, and refreshes the voice list.
- **Reset defaults** restores the default values in the form. Nothing is saved until you press **Save**.

Settings are stored in Spotify's local storage (`rj-spice:settings`) and survive restarts and re-applies.

## Debugging with DevTools

```powershell
spicetify enable-devtools
spicetify apply
```

Then right-click an empty area of Spotify and pick **Inspect Element** (or press Ctrl+Shift+I). In the **Console**:

- Filter by `RJ-spice` to see the extension's log: each segment request payload, `Segment ready [style] via …` with timings and the script, resets (skip, queue change), and errors.
- `RJSpice.phase` shows the current state (`idle`, `prefetching`, `ready`, `holding`, `speaking`).
- `RJSpice.segment` shows the prepared segment (script, facts, audio).
- `RJSpice.talkAfterThisSong()` is the same as the menu item.
- `Spicetify.Player.data` is the raw player state the extension reads.

## Running the extension's tests

```powershell
npm run typecheck   # TypeScript checks
npm test            # unit tests for decide.ts + tracks.ts (Node's built-in test runner)
```
