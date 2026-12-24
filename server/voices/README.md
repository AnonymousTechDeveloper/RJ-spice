# Voice reference clips

Every audio file in this folder (`.wav`, `.mp3`, `.flac`, `.ogg`, longer than 5 s) is a selectable
RJ voice; its id is the file name without extension. Pick it in Spotify (*Spotify RJ → Settings… →
Voice*), upload new ones from there, or make one the server default with `TTS_DEFAULT_VOICE=<id>`.
See [docs/voices-and-expression.md](../../docs/voices-and-expression.md).

Tips for a good reference:
- 7–15 seconds (Chatterbox Turbo needs more than 5 s) of one speaker, clean (no music or background noise), natural speaking pace.
- The clip's energy carries over: an upbeat radio-style read gives an upbeat RJ.
- Only use recordings of voices you have the right to use (your own voice, or one licensed for this).

`*.wav` files in this folder are git-ignored.
