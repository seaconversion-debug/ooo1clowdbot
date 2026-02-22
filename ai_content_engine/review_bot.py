from __future__ import annotations

import csv
import datetime as dt
import json
from pathlib import Path
from typing import Any

from .models import ContentAsset
from .publish_queue import PublishQueue
from .social_orchestration import SUPPORTED_SOCIAL_PLATFORMS, parse_platforms


def _parse_as_of(as_of: str | None) -> dt.datetime:
    if not as_of:
        return dt.datetime.now(dt.UTC)
    try:
        value = dt.datetime.fromisoformat(as_of.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"Invalid as_of datetime: {as_of}") from exc
    if value.tzinfo is None:
        value = value.replace(tzinfo=dt.UTC)
    return value.astimezone(dt.UTC)


def _parse_review_at(value: str) -> dt.datetime:
    parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt.UTC)
    return parsed.astimezone(dt.UTC)


def _to_float(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _load_metrics(metrics_path: Path) -> dict[str, dict[str, float]]:
    if not metrics_path.exists():
        return {}

    suffix = metrics_path.suffix.lower()
    metrics: dict[str, dict[str, float]] = {}
    if suffix in {".csv", ".tsv"}:
        delimiter = "\t" if suffix == ".tsv" else ","
        with metrics_path.open("r", encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle, delimiter=delimiter)
            for row in reader:
                asset_id = str(row.get("asset_id", "")).strip()
                if not asset_id:
                    continue
                metrics[asset_id] = {
                    "impressions": _to_float(row.get("impressions")),
                    "clicks": _to_float(row.get("clicks")),
                    "saves": _to_float(row.get("saves")),
                    "shares": _to_float(row.get("shares")),
                    "leads": _to_float(row.get("leads")),
                }
        return metrics

    if suffix in {".json", ".jsonl"}:
        text = metrics_path.read_text(encoding="utf-8").strip()
        if not text:
            return {}
        if suffix == ".jsonl":
            rows = [json.loads(line) for line in text.splitlines() if line.strip()]
        else:
            parsed = json.loads(text)
            rows = parsed if isinstance(parsed, list) else parsed.get("metrics", [])
        for row in rows:
            if not isinstance(row, dict):
                continue
            asset_id = str(row.get("asset_id", "")).strip()
            if not asset_id:
                continue
            metrics[asset_id] = {
                "impressions": _to_float(row.get("impressions")),
                "clicks": _to_float(row.get("clicks")),
                "saves": _to_float(row.get("saves")),
                "shares": _to_float(row.get("shares")),
                "leads": _to_float(row.get("leads")),
            }
        return metrics

    raise ValueError(f"Unsupported metrics file format: {metrics_path}")


def _next_variant_id(parent_asset_id: str, existing_ids: set[str]) -> str:
    base = f"{parent_asset_id}-variant-b"
    if base not in existing_ids:
        return base
    i = 2
    while True:
        candidate = f"{parent_asset_id}-variant-b{i}"
        if candidate not in existing_ids:
            return candidate
        i += 1


def _next_cta_route(previous_route: str, platform: str) -> str:
    if platform == "telegram":
        return "telegram_dm"
    transitions = {
        "lead_form": "dm_keyword",
        "dm_keyword": "case_study",
        "case_study": "strategy_call",
        "strategy_call": "dm_keyword",
        "telegram_dm": "telegram_dm",
    }
    return transitions.get(previous_route, "dm_keyword")


def _build_cta_by_route(route: str, lead_offer: str, platform: str) -> str:
    mapping = {
        "lead_form": f"Get the {lead_offer} via lead form (link in profile).",
        "dm_keyword": f"DM 'engine' to get the {lead_offer}.",
        "case_study": "Reply 'case' and I will send a relevant implementation case study.",
        "strategy_call": f"Book a strategy call to map your {platform} growth system.",
        "telegram_dm": f"Message me on Telegram to receive the {lead_offer}.",
    }
    return mapping.get(route, mapping["dm_keyword"])


def _build_variant_b(
    *,
    asset: dict[str, Any],
    existing_ids: set[str],
    lead_offer: str,
    reason: str,
) -> dict[str, Any]:
    parent_id = str(asset.get("id", "asset"))
    variant_id = _next_variant_id(parent_id, existing_ids)
    existing_ids.add(variant_id)

    previous_hook = str(asset.get("hook", "")).strip()
    previous_route = str(asset.get("cta_route", "lead_form"))
    platform = str(asset.get("platform", "instagram"))
    new_route = _next_cta_route(previous_route, platform)
    body = str(asset.get("body", ""))
    variant_hook = f"Variant B test: {previous_hook}"[:280]
    variant_cta = _build_cta_by_route(new_route, lead_offer=lead_offer, platform=platform)
    score = _to_float(asset.get("predicted_profit_score", 0)) * 1.05

    variant = dict(asset)
    variant.update(
        {
            "id": variant_id,
            "hook": variant_hook,
            "cta": variant_cta,
            "cta_route": new_route,
            "predicted_profit_score": round(score, 3),
            "parent_asset_id": parent_id,
            "variant_reason": reason,
            "body": body + "\n\n[Variant B optimization: adjusted hook+cta based on 24h review.]",
        }
    )
    return variant


def _asset_lookup(assets: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {str(asset.get("id", "")): asset for asset in assets if asset.get("id")}


def evaluate_review_cycle(
    *,
    content_plan_path: Path,
    metrics_path: Path,
    output_dir: Path,
    as_of: str | None = None,
    baseline_engagement_rate: float = 0.03,
    baseline_ctr: float = 0.01,
    min_leads_keep: float = 1.0,
    lead_offer_fallback: str = "AI Content Engine checklist",
) -> dict[str, Any]:
    plan = json.loads(content_plan_path.read_text(encoding="utf-8"))
    assets = plan.get("assets") or []
    review_tasks = plan.get("review_tasks") or []
    if not isinstance(assets, list) or not isinstance(review_tasks, list):
        raise ValueError("Invalid content plan structure: expected assets/review_tasks lists.")

    metrics = _load_metrics(metrics_path)
    asset_by_id = _asset_lookup(assets)
    now = _parse_as_of(as_of)
    existing_ids = {str(asset.get("id")) for asset in assets if asset.get("id")}
    decisions: list[dict[str, Any]] = []
    variants: list[dict[str, Any]] = []

    lead_offer = (
        str(plan.get("metadata", {}).get("lead_offer", "")).strip()
        or lead_offer_fallback
    )

    for task in review_tasks:
        asset_id = str(task.get("asset_id", "")).strip()
        if not asset_id:
            continue
        asset = asset_by_id.get(asset_id)
        if asset is None:
            continue

        review_at = _parse_review_at(str(task.get("review_at")))
        if review_at > now:
            decisions.append(
                {
                    "asset_id": asset_id,
                    "status": "pending",
                    "decision": "wait",
                    "review_at": review_at.isoformat(),
                    "reason": "not_due",
                }
            )
            continue

        metric = metrics.get(
            asset_id,
            {"impressions": 0.0, "clicks": 0.0, "saves": 0.0, "shares": 0.0, "leads": 0.0},
        )
        impressions = max(metric["impressions"], 0.0)
        clicks = max(metric["clicks"], 0.0)
        saves = max(metric["saves"], 0.0)
        shares = max(metric["shares"], 0.0)
        leads = max(metric["leads"], 0.0)
        engagement_rate = ((saves + shares) / impressions) if impressions > 0 else 0.0
        ctr = (clicks / impressions) if impressions > 0 else 0.0

        keep = (
            leads >= min_leads_keep
            or engagement_rate >= baseline_engagement_rate
            or ctr >= baseline_ctr
        )
        if keep:
            decisions.append(
                {
                    "asset_id": asset_id,
                    "status": "done",
                    "decision": "keep",
                    "review_at": review_at.isoformat(),
                    "metrics": metric,
                    "engagement_rate": round(engagement_rate, 4),
                    "ctr": round(ctr, 4),
                    "reason": "meets_threshold",
                }
            )
            continue

        reason = (
            f"below_threshold leads={leads}, engagement_rate={engagement_rate:.4f}, ctr={ctr:.4f}"
        )
        variant = _build_variant_b(
            asset=asset,
            existing_ids=existing_ids,
            lead_offer=lead_offer,
            reason=reason,
        )
        variants.append(variant)
        decisions.append(
            {
                "asset_id": asset_id,
                "status": "done",
                "decision": "iterate_variant_b",
                "review_at": review_at.isoformat(),
                "metrics": metric,
                "engagement_rate": round(engagement_rate, 4),
                "ctr": round(ctr, 4),
                "reason": reason,
                "variant_asset_id": variant["id"],
            }
        )

    updated_plan = dict(plan)
    updated_assets = list(assets) + variants
    updated_plan["assets"] = updated_assets
    quick_wins = updated_plan.setdefault("metadata", {}).setdefault("quick_wins", {})
    quick_wins["review_cycle"] = {
        "as_of": now.isoformat(),
        "decisions_count": len(decisions),
        "variant_count": len(variants),
    }
    updated_plan["review_cycle"] = {
        "as_of": now.isoformat(),
        "metrics_source": str(metrics_path),
        "decisions": decisions,
    }

    output_dir.mkdir(parents=True, exist_ok=True)
    report_path = output_dir / "review_report.json"
    variants_path = output_dir / "variant_assets.json"
    variants_csv_path = output_dir / "variant_assets.csv"
    updated_plan_path = output_dir / "content_plan_with_variants.json"

    report = {
        "as_of": now.isoformat(),
        "metrics_source": str(metrics_path),
        "baseline_engagement_rate": baseline_engagement_rate,
        "baseline_ctr": baseline_ctr,
        "min_leads_keep": min_leads_keep,
        "decisions": decisions,
        "variant_assets": variants,
        "summary": {
            "tasks_total": len(review_tasks),
            "decisions_made": len([d for d in decisions if d["status"] == "done"]),
            "pending": len([d for d in decisions if d["status"] == "pending"]),
            "kept": len([d for d in decisions if d.get("decision") == "keep"]),
            "iterated": len([d for d in decisions if d.get("decision") == "iterate_variant_b"]),
        },
    }

    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    variants_path.write_text(json.dumps(variants, ensure_ascii=False, indent=2), encoding="utf-8")
    updated_plan_path.write_text(json.dumps(updated_plan, ensure_ascii=False, indent=2), encoding="utf-8")

    with variants_csv_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(
            [
                "id",
                "parent_asset_id",
                "platform",
                "format",
                "intent",
                "cta_route",
                "predicted_profit_score",
                "variant_reason",
            ]
        )
        for variant in variants:
            writer.writerow(
                [
                    variant.get("id", ""),
                    variant.get("parent_asset_id", ""),
                    variant.get("platform", ""),
                    variant.get("format", ""),
                    variant.get("intent", ""),
                    variant.get("cta_route", ""),
                    variant.get("predicted_profit_score", 0),
                    variant.get("variant_reason", ""),
                ]
            )

    return {
        "report": report,
        "report_path": str(report_path),
        "variants_path": str(variants_path),
        "variants_csv_path": str(variants_csv_path),
        "updated_plan_path": str(updated_plan_path),
    }


def enqueue_variant_assets(
    *,
    variants: list[dict[str, Any]],
    queue_db: Path,
    max_attempts: int = 5,
    queue_platforms: str = "",
) -> dict[str, Any]:
    if max_attempts < 1:
        raise ValueError("max_attempts must be at least 1")
    assets = []
    for item in variants:
        assets.append(
            ContentAsset(
                id=str(item.get("id", "")),
                platform=str(item.get("platform", "")),
                format=str(item.get("format", "post")),
                hook=str(item.get("hook", "")),
                body=str(item.get("body", "")),
                cta=str(item.get("cta", "")),
                source_message=str(item.get("source_message", "")),
                intent=str(item.get("intent", "system_design")),
                cta_route=str(item.get("cta_route", "dm_keyword")),
                predicted_profit_score=float(item.get("predicted_profit_score", 0.0)),
            )
        )
    if queue_platforms.strip():
        platforms = parse_platforms(queue_platforms)
        skipped_platforms: list[str] = []
    else:
        inferred = sorted({asset.platform for asset in assets if asset.platform})
        allowed = set(SUPPORTED_SOCIAL_PLATFORMS)
        platforms = [platform for platform in inferred if platform in allowed]
        skipped_platforms = [platform for platform in inferred if platform not in allowed]
    queue = PublishQueue(Path(queue_db))
    enqueue_report = queue.enqueue_assets_report(
        assets=assets,
        target_platforms=platforms,
        max_attempts=max_attempts,
    )
    return {
        "platforms": platforms,
        "skipped_platforms": skipped_platforms,
        "created": enqueue_report.created,
        "duplicate": enqueue_report.duplicate,
        "total": enqueue_report.total,
        "stats": queue.stats(),
    }
