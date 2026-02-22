from __future__ import annotations

import os

from .engine import HeuristicContentEngine, OpenAIContentEngine


def build_engine(provider: str, model: str):
    if provider == "openai":
        api_key = os.getenv("OPENAI_API_KEY", "").strip()
        if not api_key:
            raise RuntimeError("OPENAI_API_KEY is required when provider=openai.")
        base_url = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1/chat/completions")
        return OpenAIContentEngine(api_key=api_key, model=model, base_url=base_url)
    return HeuristicContentEngine()
