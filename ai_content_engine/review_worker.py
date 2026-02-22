from __future__ import annotations

import argparse
import json
from pathlib import Path

from .review_bot import enqueue_variant_assets, evaluate_review_cycle


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ai-content-engine-review-worker",
        description="Run 24h review bot and auto-create Variant B assets.",
    )
    parser.add_argument("--content-plan", required=True, help="Path to generated content_plan.json")
    parser.add_argument(
        "--metrics",
        required=True,
        help="Path to asset metrics (.csv/.json/.jsonl) with fields: asset_id, impressions, clicks, saves, shares, leads",
    )
    parser.add_argument("--output-dir", default="output/review_bot")
    parser.add_argument("--as-of", default="", help="ISO datetime for due checks (default now UTC)")
    parser.add_argument("--baseline-engagement-rate", type=float, default=0.03)
    parser.add_argument("--baseline-ctr", type=float, default=0.01)
    parser.add_argument("--min-leads-keep", type=float, default=1.0)
    parser.add_argument("--lead-offer-fallback", default="AI Content Engine checklist")
    parser.add_argument(
        "--auto-enqueue-variant-b",
        action="store_true",
        help="Automatically enqueue generated Variant B assets into publish queue.",
    )
    parser.add_argument("--queue-db", default="output/publish_queue.db")
    parser.add_argument("--queue-max-attempts", type=int, default=5)
    parser.add_argument(
        "--queue-platforms",
        default="",
        help="Optional platforms filter for variant enqueue (comma-separated). Default: infer from variants.",
    )
    return parser


def main() -> None:
    args = build_parser().parse_args()
    result = evaluate_review_cycle(
        content_plan_path=Path(args.content_plan),
        metrics_path=Path(args.metrics),
        output_dir=Path(args.output_dir),
        as_of=args.as_of or None,
        baseline_engagement_rate=args.baseline_engagement_rate,
        baseline_ctr=args.baseline_ctr,
        min_leads_keep=args.min_leads_keep,
        lead_offer_fallback=args.lead_offer_fallback,
    )

    report = result["report"]
    print(f"Review summary: {report['summary']}")
    print(f"review_report: {result['report_path']}")
    print(f"variant_assets_json: {result['variants_path']}")
    print(f"variant_assets_csv: {result['variants_csv_path']}")
    print(f"content_plan_with_variants: {result['updated_plan_path']}")

    variants = report.get("variant_assets", [])
    if args.auto_enqueue_variant_b and variants:
        enqueue = enqueue_variant_assets(
            variants=variants,
            queue_db=Path(args.queue_db),
            max_attempts=args.queue_max_attempts,
            queue_platforms=args.queue_platforms,
        )
        print("Variant enqueue summary:")
        print(json.dumps(enqueue, ensure_ascii=False, indent=2))
    elif args.auto_enqueue_variant_b:
        print("No Variant B assets generated; enqueue skipped.")


if __name__ == "__main__":
    main()
