from __future__ import annotations

import argparse
import os
from pathlib import Path

from .engine import HeuristicContentEngine, OpenAIContentEngine
from .io import write_outputs
from .models import CreatorContext


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ai-content-engine",
        description="Repurpose one long-form transcript into a multi-platform content system.",
    )
    parser.add_argument("--input", required=True, help="Path to long-form transcript (.txt/.md).")
    parser.add_argument("--output-dir", default="output", help="Where generated files will be saved.")
    parser.add_argument("--provider", choices=("heuristic", "openai"), default="heuristic")
    parser.add_argument("--model", default="gpt-4o-mini", help="Model name for OpenAI provider.")
    parser.add_argument("--days", type=int, default=14, help="Publishing window in days.")
    parser.add_argument("--brand", default="Your Brand")
    parser.add_argument("--audience", default="SMBs and creators")
    parser.add_argument("--tone", default="direct and strategic")
    parser.add_argument(
        "--lead-offer",
        default="AI Content Engine checklist",
        help="Lead magnet or offer used in CTA blocks.",
    )
    return parser


def _build_engine(provider: str, model: str):
    if provider == "openai":
        api_key = os.getenv("OPENAI_API_KEY", "").strip()
        if not api_key:
            raise SystemExit("OPENAI_API_KEY is required when --provider openai.")
        base_url = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1/chat/completions")
        return OpenAIContentEngine(api_key=api_key, model=model, base_url=base_url)
    return HeuristicContentEngine()


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()

    input_path = Path(args.input)
    transcript = input_path.read_text(encoding="utf-8")
    context = CreatorContext(
        brand=args.brand,
        audience=args.audience,
        tone=args.tone,
        lead_offer=args.lead_offer,
    )

    engine = _build_engine(args.provider, args.model)
    result = engine.generate(transcript=transcript, context=context, days=args.days)
    paths = write_outputs(result=result, output_dir=Path(args.output_dir))

    print(f"Provider: {args.provider}")
    print(f"Summary: {result.summary}")
    for name, path in paths.items():
        print(f"{name}: {path}")


if __name__ == "__main__":
    main()
