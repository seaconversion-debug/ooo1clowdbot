from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass(slots=True)
class CreatorContext:
    brand: str
    audience: str
    tone: str
    lead_offer: str


@dataclass(slots=True)
class ContentAsset:
    id: str
    platform: str
    format: str
    hook: str
    body: str
    cta: str
    source_message: str
    intent: str = "educate"
    cta_route: str = "lead_form"
    predicted_profit_score: float = 0.0


@dataclass(slots=True)
class CalendarItem:
    date: str
    platform: str
    asset_id: str
    objective: str


@dataclass(slots=True)
class LeadFunnelStep:
    stage: str
    channel: str
    copy: str


@dataclass(slots=True)
class ContentPackage:
    name: str
    objective: str
    lane: str
    asset_ids: list[str]
    notes: str
    details: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class LeadAttributionRule:
    source: str
    utm_campaign: str
    crm_stage: str
    email_stage: str


@dataclass(slots=True)
class LeadAttributionEvent:
    asset_id: str
    source: str
    utm_source: str
    utm_medium: str
    utm_campaign: str
    crm_stage: str
    email_stage: str


@dataclass(slots=True)
class ReviewTask:
    asset_id: str
    review_at: str
    objective: str
    evaluation_rule: str
    action_if_low: str


@dataclass(slots=True)
class ContentEngineResult:
    summary: str
    key_messages: list[str]
    assets: list[ContentAsset]
    calendar: list[CalendarItem]
    lead_funnel: list[LeadFunnelStep]
    content_packages: list[ContentPackage] = field(default_factory=list)
    lead_attribution_rules: list[LeadAttributionRule] = field(default_factory=list)
    lead_attribution_events: list[LeadAttributionEvent] = field(default_factory=list)
    review_tasks: list[ReviewTask] = field(default_factory=list)
    pipeline_profile: dict[str, Any] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "summary": self.summary,
            "key_messages": self.key_messages,
            "assets": [asdict(asset) for asset in self.assets],
            "calendar": [asdict(item) for item in self.calendar],
            "lead_funnel": [asdict(step) for step in self.lead_funnel],
            "content_packages": [asdict(package) for package in self.content_packages],
            "lead_attribution_rules": [asdict(rule) for rule in self.lead_attribution_rules],
            "lead_attribution_events": [asdict(event) for event in self.lead_attribution_events],
            "review_tasks": [asdict(task) for task in self.review_tasks],
            "pipeline_profile": self.pipeline_profile,
            "metadata": self.metadata,
        }
