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
    ContentAsset,
    ContentEngineResult,
    CreatorContext,
    LeadFunnelStep,
)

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


def _build_assets(context: CreatorContext, key_messages: list[str]) -> list[ContentAsset]:
    assets: list[ContentAsset] = []
    message_iterator = cycle(key_messages)
    hook_iterator = cycle(HOOK_TEMPLATES)

    for platform, asset_format, count, _objective in PLATFORM_BLUEPRINT:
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


def _build_calendar(assets: list[ContentAsset], days: int) -> list[CalendarItem]:
    if days < 1:
        raise ValueError("days must be at least 1")

    start_date = dt.date.today()
    objective_by_platform = {platform: objective for platform, _, _, objective in PLATFORM_BLUEPRINT}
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
    ) -> ContentEngineResult:
        key_messages = _extract_key_messages(transcript)
        summary = _build_summary(transcript, key_messages)
        assets = _build_assets(context, key_messages)
        calendar = _build_calendar(assets, days=days)
        lead_funnel = _build_lead_funnel(context)
        return ContentEngineResult(
            summary=summary,
            key_messages=key_messages,
            assets=assets,
            calendar=calendar,
            lead_funnel=lead_funnel,
            metadata={"provider": self.provider_name, "days": days},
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
    ) -> ContentEngineResult:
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
            assets = _build_assets(context, key_messages)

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

        calendar = _build_calendar(assets, days=days)
        return ContentEngineResult(
            summary=summary,
            key_messages=key_messages,
            assets=assets,
            calendar=calendar,
            lead_funnel=lead_funnel,
            metadata={
                "provider": self.provider_name,
                "model": self.model,
                "days": days,
                "asset_count": len(assets),
                "prompt_tokens_estimate": len(json.dumps(asdict(context))) + len(transcript),
            },
        )
