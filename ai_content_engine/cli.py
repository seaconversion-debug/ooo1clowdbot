from __future__ import annotations

import argparse
from pathlib import Path

from .io import write_outputs
from .models import CreatorContext
from .publish_queue import PublishQueue, configure_queue_logger, process_queue_once
from .providers import build_engine
from .publishers import build_publisher_from_env
from .social_orchestration import build_social_connectors_from_env, parse_platforms


def _select_assets_for_activation(
    assets,
    *,
    top_k_assets: int,
    score_threshold: float,
):
    filtered = [asset for asset in assets if asset.predicted_profit_score >= score_threshold]
    ranked = sorted(filtered, key=lambda asset: asset.predicted_profit_score, reverse=True)
    if top_k_assets > 0:
        ranked = ranked[:top_k_assets]
    return ranked


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ai-content-engine",
        description="Repurpose one long-form transcript into a multi-platform content system.",
    )
    parser.add_argument("--input", required=True, help="Path to long-form transcript (.txt/.md).")
    parser.add_argument("--output-dir", default="output", help="Where generated files will be saved.")
    parser.add_argument(
        "--pipeline-profile",
        default="pipeline_profile.yaml",
        help="Path to pipeline profile YAML (nodes, packages, attribution).",
    )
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
    parser.add_argument(
        "--publish-buffer",
        action="store_true",
        help="Send generated assets to Buffer (requires env vars).",
    )
    parser.add_argument(
        "--publish-telegram",
        action="store_true",
        help="Send generated assets to Telegram (requires env vars).",
    )
    parser.add_argument(
        "--publish-live",
        action="store_true",
        help="By default publishing works in dry-run mode. Use this flag for real API calls.",
    )
    parser.add_argument(
        "--top-k-assets",
        type=int,
        default=0,
        help="Quick win: only activate top-K scored assets for publish/queue (0 = all).",
    )
    parser.add_argument(
        "--score-threshold",
        type=float,
        default=0.0,
        help="Quick win: activate only assets with predicted score >= threshold.",
    )
    parser.add_argument(
        "--queue-platforms",
        default="",
        help="Queue social jobs for these platforms (comma separated: instagram,tiktok,linkedin,x).",
    )
    parser.add_argument("--queue-db", default="output/publish_queue.db")
    parser.add_argument("--queue-log", default="output/publish_queue.log")
    parser.add_argument("--queue-max-attempts", type=int, default=5)
    parser.add_argument("--queue-limit", type=int, default=50)
    parser.add_argument("--queue-batch-size", type=int, default=20)
    parser.add_argument("--queue-rate-limit-per-second", type=float, default=0.0)
    parser.add_argument("--queue-retry-base-seconds", type=int, default=5)
    parser.add_argument("--queue-retry-max-seconds", type=int, default=300)
    parser.add_argument(
        "--orchestration-provider",
        choices=("auto", "n8n", "make", "generic"),
        default="auto",
    )
    parser.add_argument(
        "--queue-process-once",
        action="store_true",
        help="Immediately process due queue jobs once after enqueue.",
    )
    return parser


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

    try:
        engine = build_engine(args.provider, args.model)
    except RuntimeError as exc:
        raise SystemExit(str(exc)) from exc

    result = engine.generate(
        transcript=transcript,
        context=context,
        days=args.days,
        pipeline_profile_path=args.pipeline_profile,
    )
    paths = write_outputs(result=result, output_dir=Path(args.output_dir))

    print(f"Provider: {args.provider}")
    print(f"Pipeline profile source: {result.pipeline_profile.get('source', 'unknown')}")
    print(f"Summary: {result.summary}")
    quick_wins = result.metadata.get("quick_wins", {})
    top_assets = quick_wins.get("top_scored_assets", [])
    if top_assets:
        print("Top scored assets:")
        for item in top_assets:
            print(
                f"- {item['asset_id']} ({item['platform']}/{item['format']}) "
                f"intent={item['intent']} score={item['predicted_profit_score']}"
            )
    for name, path in paths.items():
        print(f"{name}: {path}")

    active_assets = _select_assets_for_activation(
        result.assets,
        top_k_assets=args.top_k_assets,
        score_threshold=args.score_threshold,
    )
    print(
        "Activation asset subset: "
        f"{len(active_assets)}/{len(result.assets)} "
        f"(top_k={args.top_k_assets}, score_threshold={args.score_threshold})"
    )

    if args.publish_buffer or args.publish_telegram:
        publisher, warnings = build_publisher_from_env(
            use_buffer=args.publish_buffer,
            use_telegram=args.publish_telegram,
            dry_run=not args.publish_live,
        )
        for warning in warnings:
            print(f"warning: {warning}")

        if publisher is None:
            print("Publishing skipped: no configured publisher available.")
            return

        report = publisher.publish_assets(active_assets)
        report.warnings.extend(warnings)
        print(f"Publish dry-run: {report.dry_run}")
        for event in report.events:
            status = "ok" if event.ok else "error"
            print(f"publish[{status}] {event.channel} {event.asset_id}: {event.message}")

    if args.queue_platforms.strip():
        try:
            queue_platforms = parse_platforms(args.queue_platforms)
        except ValueError as exc:
            raise SystemExit(str(exc)) from exc

        queue = PublishQueue(Path(args.queue_db))
        enqueue_report = queue.enqueue_assets_report(
            assets=active_assets,
            target_platforms=queue_platforms,
            max_attempts=args.queue_max_attempts,
        )
        print(
            "Queued social jobs: "
            f"created={enqueue_report.created} duplicate={enqueue_report.duplicate} total={enqueue_report.total}"
        )
        print(f"Queue stats: {queue.stats()}")

        if args.queue_process_once:
            connectors, warnings = build_social_connectors_from_env(
                queue_platforms,
                provider=args.orchestration_provider,
            )
            for warning in warnings:
                print(f"warning: {warning}")

            logger = configure_queue_logger(Path(args.queue_log))
            summary = process_queue_once(
                queue=queue,
                connectors=connectors,
                dry_run=not args.publish_live,
                limit=args.queue_limit,
                batch_size=args.queue_batch_size,
                rate_limit_per_second=args.queue_rate_limit_per_second,
                retry_base_seconds=args.queue_retry_base_seconds,
                retry_max_seconds=args.queue_retry_max_seconds,
                logger=logger,
            )
            print(f"Queue processing summary: {summary}")
            print(f"Queue stats after processing: {queue.stats()}")


if __name__ == "__main__":
    main()
