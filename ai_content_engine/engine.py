from __future__ import annotations

import datetime as dt
import json
import re
import urllib.error
import urllib.request
from dataclasses import asdict
from itertools import cycle
from typing import Any

from .models import (
    CalendarItem,
    ContentPackage,
    ContentAsset,
    ContentEngineResult,
    CreatorContext,
    LeadAttributionEvent,
    LeadAttributionRule,
    LeadFunnelStep,
)
from .pipeline_profile import load_pipeline_profile

PLATFORM_BLUEPRINT: list[tuple[str, str, int, str]] = [
    ("instagram", "reel", 4, "reach"),
    ("instagram", "carousel", 2, "authority"),
    ("tiktok", "short_video", 4, "reach"),
    ("linkedin", "thought_post", 3, "trust"),
    ("x", "thread", 2, "distribution"),
    ("telegram", "broadcast", 2, "conversion"),
]

HOOK_TEMPLATES: list[str] = [
    "Most creators miss this: {message}",
    "If you only fix one thing this week, fix this: {message}",
    "What changed after we switched to AI workflows: {message}",
    "The non-obvious growth lever is simple: {message}",
    "Turn one long video into a full pipeline with this: {message}",
]

SCORE_KEYWORDS = {
    "ai",
    "automation",
    "content",
    "repurpose",
    "long-form",
    "longform",
    "workflow",
    "system",
    "lead",
    "scale",
    "platform",
}


def _profile_platform_blueprint(profile: dict[str, Any]) -> list[tuple[str, str, int, str]]:
    distribution = profile.get("distribution") or {}
    blueprint_raw = distribution.get("platform_blueprint") or []
    parsed: list[tuple[str, str, int, str]] = []
    for item in blueprint_raw:
        if not isinstance(item, dict):
            continue
        platform = str(item.get("platform", "")).strip().lower()
        asset_format = str(item.get("format", "")).strip().lower()
        if not platform or not asset_format:
            continue
        variants = int(item.get("variants", 1))
        objective = str(item.get("objective", "awareness"))
        parsed.append((platform, asset_format, max(1, variants), objective))
    return parsed or PLATFORM_BLUEPRINT


def _build_content_packages(
    assets: list[ContentAsset],
    key_messages: list[str],
    context: CreatorContext,
    profile: dict[str, Any],
) -> list[ContentPackage]:
    config = profile.get("content_packages") or {}
    packages: list[ContentPackage] = []
    for name, package_rule in config.items():
        if not isinstance(package_rule, dict):
            continue

        objective = str(package_rule.get("objective", "distribution"))
        lane = str(package_rule.get("lane", "distribution"))
        notes = str(package_rule.get("notes", ""))

        if name == "email":
            steps = max(1, int(package_rule.get("sequence_steps", 3)))
            sequence = []
            for index in range(steps):
                message = key_messages[index % len(key_messages)] if key_messages else "Core strategy update"
                sequence.append(
                    {
                        "step": index + 1,
                        "subject": f"[{context.brand}] Step {index + 1}: {message[:70]}",
                        "body": (
                            f"Audience: {context.audience}\n\n"
                            f"Message: {message}\n\n"
                            f"CTA: {context.lead_offer}"
                        ),
                        "delay_hours": 24 * index,
                    }
                )
            packages.append(
                ContentPackage(
                    name=name,
                    objective=objective,
                    lane=lane,
                    asset_ids=[f"email-step-{index + 1}" for index in range(steps)],
                    notes=notes,
                    details={"sequence": sequence},
                )
            )
            continue

        allowed_formats = {str(value).lower() for value in package_rule.get("match_formats", [])}
        allowed_platforms = {str(value).lower() for value in package_rule.get("match_platforms", [])}
        matched = [
            asset
            for asset in assets
            if (not allowed_formats or asset.format.lower() in allowed_formats)
            and (not allowed_platforms or asset.platform.lower() in allowed_platforms)
        ]
        packages.append(
            ContentPackage(
                name=name,
                objective=objective,
                lane=lane,
                asset_ids=[asset.id for asset in matched],
                notes=notes,
                details={
                    "asset_count": len(matched),
                    "platforms": sorted({asset.platform for asset in matched}),
                    "formats": sorted({asset.format for asset in matched}),
                },
            )
        )
    return packages


def _build_lead_attribution(
    assets: list[ContentAsset],
    profile: dict[str, Any],
) -> tuple[list[LeadAttributionRule], list[LeadAttributionEvent], dict[str, Any]]:
    settings = profile.get("lead_attribution") or {}
    defaults = settings.get("defaults") or {}
    source_rules = settings.get("sources") or {}

    rules: list[LeadAttributionRule] = []
    for source, rule in source_rules.items():
        if not isinstance(rule, dict):
            continue
        rules.append(
            LeadAttributionRule(
                source=str(source),
                utm_campaign=str(rule.get("utm_campaign", defaults.get("utm_campaign", "smm2026_general"))),
                crm_stage=str(rule.get("crm_stage", defaults.get("crm_stage", "new_lead"))),
                email_stage=str(rule.get("email_stage", defaults.get("email_stage", "welcome_0"))),
            )
        )

    events: list[LeadAttributionEvent] = []
    crm_counts: dict[str, int] = {}
    email_counts: dict[str, int] = {}
    for asset in assets:
        rule = source_rules.get(asset.platform, {})
        if not isinstance(rule, dict):
            rule = {}
        utm_source = str(rule.get("utm_source", asset.platform))
        utm_medium = str(rule.get("utm_medium", defaults.get("utm_medium", "social")))
        utm_campaign = str(rule.get("utm_campaign", defaults.get("utm_campaign", "smm2026_general")))
        crm_stage = str(rule.get("crm_stage", defaults.get("crm_stage", "new_lead")))
        email_stage = str(rule.get("email_stage", defaults.get("email_stage", "welcome_0")))
        events.append(
            LeadAttributionEvent(
                asset_id=asset.id,
                source=asset.platform,
                utm_source=utm_source,
                utm_medium=utm_medium,
                utm_campaign=utm_campaign,
                crm_stage=crm_stage,
                email_stage=email_stage,
            )
        )
        crm_counts[crm_stage] = crm_counts.get(crm_stage, 0) + 1
        email_counts[email_stage] = email_counts.get(email_stage, 0) + 1

    summary = {
        "crm_stage_counts": crm_counts,
        "email_stage_counts": email_counts,
        "tracking_fields": [
            "utm_source",
            "utm_medium",
            "utm_campaign",
            "asset_id",
            "crm_stage",
            "email_stage",
        ],
    }
    return rules, events, summary


def _normalize_whitespace(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _split_sentences(text: str) -> list[str]:
    normalized = _normalize_whitespace(text)
    if not normalized:
        return []
    parts = re.split(r"(?<=[.!?])\s+", normalized)
    return [part.strip() for part in parts if part.strip()]


def _score_sentence(sentence: str) -> int:
    lowered = sentence.lower()
    score = 0
    for keyword in SCORE_KEYWORDS:
        if keyword in lowered:
            score += 2
    score += min(len(sentence) // 80, 3)
    return score


def _extract_key_messages(text: str, limit: int = 8) -> list[str]:
    candidates = _split_sentences(text)
    if not candidates:
        return ["Use one long-form source and repurpose it for every channel."]

    ranked = sorted(candidates, key=_score_sentence, reverse=True)
    unique: list[str] = []
    seen: set[str] = set()
    for sentence in ranked:
        cleaned = sentence.strip()
        key = cleaned.lower()
        if key in seen:
            continue
        seen.add(key)
        unique.append(cleaned)
        if len(unique) >= limit:
            break

    if not unique:
        return [candidates[0]]
    return unique


def _build_summary(text: str, key_messages: list[str]) -> str:
    if not text.strip():
        return "Build a repeatable AI content engine from one long-form source."
    opening = " ".join(_split_sentences(text)[:2])
    opening = opening[:260].strip()
    if not opening:
        opening = key_messages[0]
    return f"{opening} Core strategy: {' | '.join(key_messages[:3])}"


def _build_body(
    context: CreatorContext,
    message: str,
    platform: str,
    asset_format: str,
    index: int,
) -> str:
    return (
        f"Audience: {context.audience}\n"
        f"Angle: {message}\n\n"
        "Framework:\n"
        f"1) Problem: explain what breaks when {context.audience} publish without a system.\n"
        "2) Shift: show how one long-form asset can be repackaged automatically.\n"
        f"3) Proof: give one concrete workflow example tailored for {platform}.\n"
        f"4) Next step: ask for a DM keyword to receive the implementation checklist.\n\n"
        f"Style: {context.tone}. Format: {asset_format}. Variant #{index + 1}."
    )


def _build_cta(context: CreatorContext, platform: str, index: int) -> str:
    options = [
        f"DM 'engine' to get the {context.lead_offer}.",
        f"Comment 'system' and I will send you the {context.lead_offer}.",
        f"Reply with your niche and I will map a {platform} content flow for you.",
    ]
    return options[index % len(options)]


def _build_assets(
    context: CreatorContext,
    key_messages: list[str],
    platform_blueprint: list[tuple[str, str, int, str]],
) -> list[ContentAsset]:
    assets: list[ContentAsset] = []
    message_iterator = cycle(key_messages)
    hook_iterator = cycle(HOOK_TEMPLATES)

    for platform, asset_format, count, _objective in platform_blueprint:
        for index in range(count):
            message = next(message_iterator)
            hook_template = next(hook_iterator)
            asset_id = f"{platform}-{asset_format}-{index + 1}"
            assets.append(
                ContentAsset(
                    id=asset_id,
                    platform=platform,
                    format=asset_format,
                    hook=hook_template.format(message=message),
                    body=_build_body(context, message, platform, asset_format, index),
                    cta=_build_cta(context, platform, index),
                    source_message=message,
                )
            )
    return assets


def _build_calendar(
    assets: list[ContentAsset],
    days: int,
    platform_blueprint: list[tuple[str, str, int, str]],
) -> list[CalendarItem]:
    if days < 1:
        raise ValueError("days must be at least 1")

    start_date = dt.date.today()
    objective_by_platform = {platform: objective for platform, _, _, objective in platform_blueprint}
    calendar: list[CalendarItem] = []

    for index, asset in enumerate(assets):
        publication_date = start_date + dt.timedelta(days=index % days)
        calendar.append(
            CalendarItem(
                date=publication_date.isoformat(),
                platform=asset.platform,
                asset_id=asset.id,
                objective=objective_by_platform.get(asset.platform, "awareness"),
            )
        )
    return calendar


def _build_lead_funnel(context: CreatorContext) -> list[LeadFunnelStep]:
    return [
        LeadFunnelStep(
            stage="attract",
            channel="short_video",
            copy="Publish hook-driven clips that point to one keyword-based CTA.",
        ),
        LeadFunnelStep(
            stage="capture",
            channel="dm_or_form",
            copy=f"Offer the lead magnet: {context.lead_offer}.",
        ),
        LeadFunnelStep(
            stage="nurture",
            channel="email_or_telegram",
            copy="Send a 3-part sequence: diagnosis, quick win, paid implementation.",
        ),
        LeadFunnelStep(
            stage="convert",
            channel="call",
            copy=f"Use a strategy call to map a custom engine for {context.brand}.",
        ),
    ]


class HeuristicContentEngine:
    provider_name = "heuristic"

    def generate(
        self,
        transcript: str,
        context: CreatorContext,
        days: int = 14,
        pipeline_profile_path: str | None = None,
    ) -> ContentEngineResult:
        profile, profile_source = load_pipeline_profile(pipeline_profile_path)
        platform_blueprint = _profile_platform_blueprint(profile)
        key_messages = _extract_key_messages(transcript)
        summary = _build_summary(transcript, key_messages)
        assets = _build_assets(context, key_messages, platform_blueprint)
        calendar = _build_calendar(assets, days=days, platform_blueprint=platform_blueprint)
        lead_funnel = _build_lead_funnel(context)
        content_packages = _build_content_packages(assets, key_messages, context, profile)
        attribution_rules, attribution_events, attribution_summary = _build_lead_attribution(
            assets,
            profile,
        )

        return ContentEngineResult(
            summary=summary,
            key_messages=key_messages,
            assets=assets,
            calendar=calendar,
            lead_funnel=lead_funnel,
            content_packages=content_packages,
            lead_attribution_rules=attribution_rules,
            lead_attribution_events=attribution_events,
            pipeline_profile={
                "source": profile_source,
                "meta": profile.get("meta", {}),
            },
            metadata={
                "provider": self.provider_name,
                "days": days,
                "content_package_count": len(content_packages),
                "lead_attribution_summary": attribution_summary,
            },
        )


class OpenAIContentEngine(HeuristicContentEngine):
    provider_name = "openai"

    def __init__(
        self,
        api_key: str,
        model: str = "gpt-4o-mini",
        base_url: str = "https://api.openai.com/v1/chat/completions",
        temperature: float = 0.4,
    ) -> None:
        self.api_key = api_key
        self.model = model
        self.base_url = base_url
        self.temperature = temperature

    def _request_generation(self, transcript: str, context: CreatorContext) -> dict[str, Any]:
        system_prompt = (
            "You are an AI content strategist. Return ONLY valid JSON with keys: "
            "summary (string), key_messages (array of strings), assets (array), lead_funnel (array). "
            "Asset object keys: platform, format, hook, body, cta, source_message. "
            "Lead funnel object keys: stage, channel, copy."
        )
        user_prompt = (
            f"Brand: {context.brand}\n"
            f"Audience: {context.audience}\n"
            f"Tone: {context.tone}\n"
            f"Lead offer: {context.lead_offer}\n\n"
            "Create a multi-platform repurposing engine from this long-form transcript:\n"
            f"{transcript}\n\n"
            "Target platforms: instagram, tiktok, linkedin, x, telegram."
        )

        payload = {
            "model": self.model,
            "temperature": self.temperature,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        body = json.dumps(payload).encode("utf-8")
        request = urllib.request.Request(
            self.base_url,
            data=body,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.api_key}",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=90) as response:
                raw = response.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="ignore")
            raise RuntimeError(f"OpenAI API request failed: {exc.code} {detail}") from exc
        except urllib.error.URLError as exc:
            raise RuntimeError(f"OpenAI API request failed: {exc.reason}") from exc

        parsed = json.loads(raw)
        content = parsed["choices"][0]["message"]["content"]
        return json.loads(content)

    def generate(
        self,
        transcript: str,
        context: CreatorContext,
        days: int = 14,
        pipeline_profile_path: str | None = None,
    ) -> ContentEngineResult:
        profile, profile_source = load_pipeline_profile(pipeline_profile_path)
        platform_blueprint = _profile_platform_blueprint(profile)
        generated = self._request_generation(transcript, context)

        key_messages = generated.get("key_messages") or _extract_key_messages(transcript)
        summary = generated.get("summary") or _build_summary(transcript, key_messages)

        assets_raw = generated.get("assets") or []
        assets: list[ContentAsset] = []
        for index, item in enumerate(assets_raw, start=1):
            asset_id = item.get("id") or f"{item.get('platform', 'platform')}-{index}"
            assets.append(
                ContentAsset(
                    id=asset_id,
                    platform=item.get("platform", "instagram"),
                    format=item.get("format", "post"),
                    hook=item.get("hook", ""),
                    body=item.get("body", ""),
                    cta=item.get("cta", ""),
                    source_message=item.get("source_message", key_messages[0] if key_messages else ""),
                )
            )

        if not assets:
            assets = _build_assets(context, key_messages, platform_blueprint)

        lead_funnel_raw = generated.get("lead_funnel") or []
        lead_funnel = [
            LeadFunnelStep(
                stage=item.get("stage", "attract"),
                channel=item.get("channel", "social"),
                copy=item.get("copy", ""),
            )
            for item in lead_funnel_raw
        ]
        if not lead_funnel:
            lead_funnel = _build_lead_funnel(context)

        calendar = _build_calendar(assets, days=days, platform_blueprint=platform_blueprint)
        content_packages = _build_content_packages(assets, key_messages, context, profile)
        attribution_rules, attribution_events, attribution_summary = _build_lead_attribution(
            assets,
            profile,
        )
        return ContentEngineResult(
            summary=summary,
            key_messages=key_messages,
            assets=assets,
            calendar=calendar,
            lead_funnel=lead_funnel,
            content_packages=content_packages,
            lead_attribution_rules=attribution_rules,
            lead_attribution_events=attribution_events,
            pipeline_profile={
                "source": profile_source,
                "meta": profile.get("meta", {}),
            },
            metadata={
                "provider": self.provider_name,
                "model": self.model,
                "days": days,
                "asset_count": len(assets),
                "content_package_count": len(content_packages),
                "lead_attribution_summary": attribution_summary,
                "prompt_tokens_estimate": len(json.dumps(asdict(context))) + len(transcript),
            },
        )
