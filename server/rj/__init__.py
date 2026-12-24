"""SpotifyRJ companion server.

Receives the current Spotify playback state from the Spicetify extension, then:

1. **grounds** it with real facts (MusicBrainz, Wikipedia, optional Last.fm),
2. asks an **LLM** (Gemini free tier, Ollama fallback) to write a short radio-jockey link,
3. turns that link into speech with **Chatterbox** TTS,

and returns the script plus a URL to the generated WAV.

See ``docs/architecture.md`` at the repository root for the full picture.
"""

__version__ = "0.1.0"
