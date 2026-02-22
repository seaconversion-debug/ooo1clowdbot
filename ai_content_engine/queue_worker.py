from __future__ import annotations

import argparse
import os
from pathlib import Path

from .publish_queue import PublishQueue, configure_queue_logger, process_queue_once
from .social_orchestration import build_social_connectors_from_env, parse_platforms


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, str(default)))
    except ValueError:
        return default


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ai-content-engine-queue-worker",
        description="Process queued social publishing jobs via orchestration webhooks.",
    )
    parser.add_argument("--queue-db", default="output/publish_queue.db")
    parser.add_argument("--queue-log", default="output/publish_queue.log")
    parser.add_argument(
        "--platforms",
        default="instagram,tiktok,linkedin,x",
        help="Comma-separated platforms to process.",
    )
    parser.add_argument(
        "--provider",
        choices=("auto", "n8n", "make", "generic"),
        default="auto",
        help="Webhook provider mode.",
    )
    parser.add_argument("--limit", type=int, default=_env_int("QUEUE_LIMIT", 50))
    parser.add_argument("--batch-size", type=int, default=_env_int("QUEUE_BATCH_SIZE", 20))
    parser.add_argument(
        "--rate-limit-per-second",
        type=float,
        default=_env_float("QUEUE_RATE_LIMIT_PER_SECOND", 0.0),
        help="Global publish request rate limit for live mode (0 disables throttling).",
    )
    parser.add_argument("--retry-base-seconds", type=int, default=_env_int("QUEUE_RETRY_BASE_SECONDS", 5))
    parser.add_argument("--retry-max-seconds", type=int, default=_env_int("QUEUE_RETRY_MAX_SECONDS", 300))
    parser.add_argument(
        "--live",
        action="store_true",
        help="By default worker runs in dry-run mode; use --live for real webhook calls.",
    )
    return parser


def main() -> None:
    args = build_parser().parse_args()
    platforms = parse_platforms(args.platforms)
    queue = PublishQueue(Path(args.queue_db))
    connectors, warnings = build_social_connectors_from_env(platforms, provider=args.provider)

    for warning in warnings:
        print(f"warning: {warning}")

    logger = configure_queue_logger(Path(args.queue_log))
    summary = process_queue_once(
        queue=queue,
        connectors=connectors,
        dry_run=not args.live,
        limit=args.limit,
        batch_size=args.batch_size,
        rate_limit_per_second=args.rate_limit_per_second,
        retry_base_seconds=args.retry_base_seconds,
        retry_max_seconds=args.retry_max_seconds,
        logger=logger,
    )
    print(f"Queue processing summary: {summary}")
    print(f"Queue stats: {queue.stats()}")


if __name__ == "__main__":
    main()
