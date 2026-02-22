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
class ContentEngineResult:
    summary: str
    key_messages: list[str]
    assets: list[ContentAsset]
    calendar: list[CalendarItem]
    lead_funnel: list[LeadFunnelStep]
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "summary": self.summary,
            "key_messages": self.key_messages,
            "assets": [asdict(asset) for asset in self.assets],
            "calendar": [asdict(item) for item in self.calendar],
            "lead_funnel": [asdict(step) for step in self.lead_funnel],
            "metadata": self.metadata,
        }
