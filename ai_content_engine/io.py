from __future__ import annotations

import csv
import json
from pathlib import Path

from .models import ContentEngineResult


def _assets_markdown(result: ContentEngineResult) -> str:
    lines = ["# AI Content Engine Output", "", "## Strategy Summary", "", result.summary, ""]

    lines.extend(["## Key Messages", ""])
    for message in result.key_messages:
        lines.append(f"- {message}")
    lines.append("")

    lines.extend(["## Assets", ""])
    for asset in result.assets:
        lines.extend(
            [
                f"### {asset.id}",
                f"- Platform: {asset.platform}",
                f"- Format: {asset.format}",
                f"- Hook: {asset.hook}",
                f"- CTA: {asset.cta}",
                "",
                asset.body,
                "",
            ]
        )
    return "\n".join(lines)


def _lead_funnel_markdown(result: ContentEngineResult) -> str:
    lines = ["# Lead Funnel", ""]
    for step in result.lead_funnel:
        lines.extend(
            [
                f"## {step.stage.capitalize()}",
                f"- Channel: {step.channel}",
                f"- Copy: {step.copy}",
                "",
            ]
        )
    return "\n".join(lines)


def _packages_markdown(result: ContentEngineResult) -> str:
    lines = ["# Content Packages", ""]
    for package in result.content_packages:
        lines.extend(
            [
                f"## {package.name}",
                f"- Objective: {package.objective}",
                f"- Lane: {package.lane}",
                f"- Asset count: {len(package.asset_ids)}",
                f"- Notes: {package.notes}",
                "",
            ]
        )
        if package.asset_ids:
            lines.append("### Asset IDs")
            lines.extend([f"- {asset_id}" for asset_id in package.asset_ids])
            lines.append("")
        if package.details:
            lines.append("### Details")
            lines.append("```json")
            lines.append(json.dumps(package.details, ensure_ascii=False, indent=2))
            lines.append("```")
            lines.append("")
    return "\n".join(lines)


def write_outputs(result: ContentEngineResult, output_dir: Path) -> dict[str, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    paths = {
        "json": output_dir / "content_plan.json",
        "assets_markdown": output_dir / "assets.md",
        "packages_markdown": output_dir / "content_packages.md",
        "calendar_csv": output_dir / "calendar.csv",
        "lead_funnel_markdown": output_dir / "lead_funnel.md",
        "lead_attribution_csv": output_dir / "lead_attribution.csv",
    }

    paths["json"].write_text(
        json.dumps(result.to_dict(), indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    paths["assets_markdown"].write_text(_assets_markdown(result), encoding="utf-8")
    paths["packages_markdown"].write_text(_packages_markdown(result), encoding="utf-8")
    paths["lead_funnel_markdown"].write_text(_lead_funnel_markdown(result), encoding="utf-8")

    with paths["calendar_csv"].open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["date", "platform", "asset_id", "objective"])
        for item in result.calendar:
            writer.writerow([item.date, item.platform, item.asset_id, item.objective])

    with paths["lead_attribution_csv"].open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(
            [
                "asset_id",
                "source",
                "utm_source",
                "utm_medium",
                "utm_campaign",
                "crm_stage",
                "email_stage",
            ]
        )
        for event in result.lead_attribution_events:
            writer.writerow(
                [
                    event.asset_id,
                    event.source,
                    event.utm_source,
                    event.utm_medium,
                    event.utm_campaign,
                    event.crm_stage,
                    event.email_stage,
                ]
            )

    return paths
