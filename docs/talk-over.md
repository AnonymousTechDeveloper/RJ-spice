# Talk-over mode (radio style)

> Branch `feature/talk-over`. **Status: implemented and unit-tested, not yet tried in a real
> Spotify client.** See "Things to verify" at the end.

Instead of stopping the music, the RJ talks **over** it, like a real radio host:

```
 Song A ─────────────╮ ducked ║      ║ Song B intro (ducked)   ║ vocals ──────▶
                     │        ║ gap  ║                         ║
 RJ                  ╰─ part 1 (outro) ─╨──── part 2 (intro) ──╯
                      "That was Loverboy…"      "…here's Levitating!"
```

1. **Duck.** Spotify's volume fades down to 25% (configurable).
2. **Part 1, "outro".** The RJ reacts to or back-announces the ending song over its last seconds, after the singing has stopped, and finishes just before the song ends.
3. **Gap.** A short silence. If part 1 was too long for the outro, it runs on here.
4. **Part 2, "intro".** The next song starts ducked, and the RJ introduces it over the instrumental intro, timed to **end exactly when the vocals start** ("hitting the post").
5. **Un-duck.** The volume fades back up as the singer comes in.

Choose it in *Spotify RJ → Settings… → Break style → "Talk over the music (radio style)"*. That's the default on this branch. "Pause the music" is the original mode.

## How the timing works

### 1. Finding the vocals: `timing.ts` and `timingSources.ts`

For the ending song (A) we need to know when the singing **ends**, and for the next song (B) when it **starts**. Sources, best first:

| Source | How | Notes |
|---|---|---|
| Synced lyrics | `CosmosAsync.get("https://spclient.wg.spotify.com/color-lyrics/v2/track/{id}…")`, the endpoint *lyrics-plus* uses | First sung line = vocals start; last line's end (or start + ~4 s) = vocals end. `♪`/empty lines are ignored. |
| Audio analysis | `Spicetify.getAudioData(uri)` → `sections` | Rough: end of the first section ≈ intro end, start of the last section ≈ outro start. Only used if plausible. |
| Nothing | defaults | *Outro if unknown* (8 s), *Intro if unknown* (5 s, deliberately short to avoid talking over the singer). |

Both are **internal Spotify APIs**, so every call is guarded, times out after 4 s, and falls back to the defaults. Results are cached per track.

### 2. Window sizes: `talkoverWindows()`

- **Outro window** = A's duration − A's vocal end, clamped to 3 s … *Max talk over song end* (12 s).
- **Intro window** = B's vocal start − 0.3 s, clamped to 0 … *Max talk over next intro* (15 s).

### 3. A script that fits: server side

The extension sends the windows as `talkover: {outro_ms, intro_ms}` with `POST /segment`. The server:
- turns them into **word budgets** at 2.3 words per second (`talkover_budgets()` in `rj/prompts.py`; at least 6 words for the outro, and 0 for the intro when nothing is queued);
- asks the LLM for `{"mood", "outro", "intro"}` with those budgets. The prompt says the outro must not name the next song and the intro must end with it;
- caps each part at budget × 1.3 (+2 words);
- voices each part **separately** and returns them as `parts` with their real `duration_ms`.

If the LLM doesn't return two parts, the response falls back to a single clip, and the extension plays it as a normal pause break.

### 4. The timeline: `planTalkover()`

Given the real clip lengths, the planner computes, relative to the moment the break starts:

| Moment | Rule |
|---|---|
| `pauseAt` | A's end − 0.7 s (pausing A just before its end stops Spotify from auto-advancing, so *we* start B) |
| `part1At` | so part 1 **ends at `pauseAt`**; if part 1 is longer than the outro window, it starts at the window's beginning and runs on into the gap |
| `nextAt` | so part 2 **ends at B's vocals**: `nextAt + introWindow = part2At + part2`; never before `pauseAt + gap`, and part 2 never starts before part 1 + gap |
| `part2At` | `nextAt + introWindow − part2` |
| `unduckAt` | end of part 2 (= B's vocals): fade back up |

The break starts **lead time** before A's end: fade + the part of part 1 that fits over A + 0.7 s.

Worked example: A has 10 s left, outro window 8 s, intro window 6 s, part 1 = 6 s, part 2 = 4 s, fade 1.5 s:
`part1At 3.3 s → pauseAt 9.3 s → nextAt 9.7 s → part2At 11.7 s → vocals at 15.7 s` (un-duck).

### 5. Running it in the background: `clock.ts`

Chromium throttles page timers when Spotify is minimized, which broke the original pause mode. In talk-over mode:
- the trigger (the lead time before the end) is scheduled on the **Web Audio clock** with a silent source node whose `onended` event fires on time. The pause-mode trigger uses this too now;
- both RJ parts are **scheduled on the audio clock** (`AudioBufferSourceNode.start(when)`), which is sample-accurate;
- the pause, next-song and volume-fade steps are audio-clock alarms as well;
- if the audio context isn't running, alarms fall back to `setTimeout`.

The 250 ms tick still runs as a backup and handles skips and queue changes.

## User actions during a break

| You… | The RJ… |
|---|---|
| skip (to any song) | stops; the volume is restored immediately |
| press pause while the RJ talks over A or B | stops; the volume is restored |
| press play during the silent gap | stops; the music continues |
| change the queue before the break starts | the break is regenerated (>25 s left) or dropped |

## Settings

| Setting | Default | Meaning |
|---|---|---|
| Break style | Talk over | Talk over the music, or pause it |
| Music volume while talking | 0.25 | Fraction of your volume the music ducks to |
| Fade length | 1500 ms | Duck / un-duck fade |
| Gap between songs | 400 ms | Minimum silence between A and B, and the breath between the parts |
| Max talk over song end | 12 s | Upper limit of the outro window |
| Outro if unknown | 8 s | When A has no lyrics or analysis |
| Max talk over next intro | 15 s | Upper limit of the intro window |
| Intro if unknown | 5 s | When B has no lyrics or analysis (short on purpose) |

**Turn Spotify's Crossfade/Automix off.** It changes the volume and track timing by itself.

## Debugging

Filter the DevTools console by `SpotifyRJ`:
- `Talk-over windows {outro_ms, intro_ms} {current: {vocalStartMs, vocalEndMs, source}, next: …}` shows which timing source was used (`lyrics`, `analysis` or `none`).
- `Segment ready [talkover | …]` lists both parts with their text and word budgets.
- `Talk-over starting {remainingMs, part1At, pauseAt, nextAt, part2At, unduckAt, endAt}` is the actual timeline.
- `Talk-over aborted (reason)` / `Talk-over finished`.

To check the timing sources for the current song by hand:

```js
const uri = Spicetify.Player.data.item.uri;
await Spicetify.CosmosAsync.get(`https://spclient.wg.spotify.com/color-lyrics/v2/track/${uri.split(":")[2]}?format=json&vocalRemoval=false&market=from_token`);
await Spicetify.getAudioData(uri);
```

## Things to verify in a real client

These couldn't be tested from the development environment:

1. **Does `Player.setVolume()` also turn down the RJ voice?** The RJ plays through the page's Web Audio output, which is probably separate from Spotify's player volume. If the RJ gets quieter when ducked, raise *RJ volume* (up to 1.5) or report it, and the extension can compensate.
2. **Do the lyrics endpoint and `getAudioData` respond** on your Spotify version (use the snippet above)?
3. **Does the AudioContext run** before you've clicked anything in Spotify? If not, alarms fall back to timers and the first break may be late; clicking once in Spotify fixes it.
4. **Latency of `next()`:** B should start within a few hundred ms. If the RJ consistently ends early or late relative to the vocals, the 0.3 s post margin (`postMarginMs` in `controller.ts`) can be tuned.
5. **Background:** minimize Spotify and check that breaks still happen on time.
