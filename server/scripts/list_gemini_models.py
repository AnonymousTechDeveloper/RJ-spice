"""List the Gemini text models your GEMINI_API_KEY can call, and probe them.

Usage (from the server folder):
    uv run python scripts/list_gemini_models.py           # list only
    uv run python scripts/list_gemini_models.py --probe   # also send one tiny request to each *flash* model

Listing is free. Each probe is one small request against that model's free-tier quota.
Use the output to choose GEMINI_MODELS in .env.
"""

from __future__ import annotations

import asyncio
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from google import genai  # noqa: E402

from rj.config import get_settings  # noqa: E402
from rj.llm.gemini import GeminiProvider  # noqa: E402

SKIP = ("tts", "image", "embedding", "audio", "live", "banana", "omni")


async def probe(models: list[str]) -> None:
    base = get_settings()
    for model in models:
        provider = GeminiProvider(base.model_copy(update={"gemini_models": model}))
        start = time.perf_counter()
        try:
            text, _ = await provider.generate("You are a terse assistant.", "Greet a radio listener in under 8 words.")
            print(f"  OK    {model:28s} {time.perf_counter() - start:4.1f}s  {text!r}")
        except Exception as exc:  # noqa: BLE001
            print(f"  FAIL  {model:28s} {str(exc)[:140]}")


def main() -> None:
    key = get_settings().gemini_api_key
    if not key:
        sys.exit("GEMINI_API_KEY is not set in server/.env")
    client = genai.Client(api_key=key)
    models = [
        m.name.removeprefix("models/") for m in client.models.list()
        if "generateContent" in (m.supported_actions or []) and "gemini" in m.name
        and not any(s in m.name for s in SKIP)
    ]
    print("Text models available to this key:")
    for name in models:
        print("  ", name)
    if "--probe" in sys.argv:
        print("\nProbing flash models (one small request each):")
        asyncio.run(probe([m for m in models if "flash" in m]))


if __name__ == "__main__":
    main()
