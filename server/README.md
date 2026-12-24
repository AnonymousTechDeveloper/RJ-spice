# SpotifyRJ companion server

FastAPI service that grounds, writes and voices the RJ's talk-breaks.

```powershell
copy .env.example .env      # add GEMINI_API_KEY
uv sync --extra tts
uv run python -m rj
```

- Setup guide: [../docs/setup-server.md](../docs/setup-server.md)
- API: [../docs/api.md](../docs/api.md)
- Tests: `uv run pytest`
