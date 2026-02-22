from __future__ import annotations

import copy
import os
from pathlib import Path
from typing import Any

import yaml

DEFAULT_PIPELINE_PROFILE: dict[str, Any] = {
    "meta": {
        "name": "SMM 2026 MVP Pipeline",
        "version": "1.0",
        "description": "Long-form to multi-platform repurposing with lead attribution.",
    },
    "distribution": {
        "platform_blueprint": [
            {"platform": "instagram", "format": "reel", "variants": 4, "objective": "reach"},
            {"platform": "instagram", "format": "carousel", "variants": 2, "objective": "authority"},
            {"platform": "tiktok", "format": "short_video", "variants": 4, "objective": "reach"},
            {"platform": "linkedin", "format": "thought_post", "variants": 3, "objective": "trust"},
            {"platform": "x", "format": "thread", "variants": 2, "objective": "distribution"},
            {"platform": "telegram", "format": "broadcast", "variants": 2, "objective": "conversion"},
        ]
    },
    "content_packages": {
        "shorts": {
            "objective": "top_of_funnel_reach",
            "lane": "distribution",
            "match_formats": ["reel", "short_video"],
            "match_platforms": ["instagram", "tiktok"],
            "notes": "High-frequency short-form clips for discovery.",
        },
        "posts": {
            "objective": "authority_and_education",
            "lane": "distribution",
            "match_formats": ["thought_post", "thread", "broadcast"],
            "match_platforms": ["linkedin", "x", "telegram"],
            "notes": "Authority posts that move audience to CTA.",
        },
        "carousels": {
            "objective": "framework_breakdown",
            "lane": "distribution",
            "match_formats": ["carousel"],
            "match_platforms": ["instagram"],
            "notes": "Step-by-step breakdown to improve saves and shares.",
        },
        "email": {
            "objective": "lead_nurture",
            "lane": "nurture",
            "sequence_steps": 3,
            "notes": "Nurture sequence after form/DM capture.",
        },
    },
    "lead_attribution": {
        "defaults": {
            "utm_source": "organic",
            "utm_medium": "social",
            "utm_campaign": "smm2026_general",
            "crm_stage": "new_lead",
            "email_stage": "welcome_0",
        },
        "sources": {
            "instagram": {
                "utm_campaign": "smm2026_ig",
                "crm_stage": "social_new",
                "email_stage": "ig_welcome",
            },
            "tiktok": {
                "utm_campaign": "smm2026_tt",
                "crm_stage": "social_new",
                "email_stage": "tt_welcome",
            },
            "linkedin": {
                "utm_campaign": "smm2026_li",
                "crm_stage": "mql",
                "email_stage": "li_nurture",
            },
            "x": {
                "utm_campaign": "smm2026_x",
                "crm_stage": "mql",
                "email_stage": "x_nurture",
            },
            "telegram": {
                "utm_campaign": "smm2026_tg",
                "crm_stage": "sql",
                "email_stage": "tg_offer",
            },
        },
    },
}


def _deep_merge(base: dict[str, Any], overrides: dict[str, Any]) -> dict[str, Any]:
    merged = copy.deepcopy(base)
    for key, value in overrides.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def resolve_profile_path(profile_path: str | Path | None) -> Path:
    if profile_path:
        return Path(profile_path)
    env_path = os.getenv("PIPELINE_PROFILE_PATH", "").strip()
    if env_path:
        return Path(env_path)
    return Path("pipeline_profile.yaml")


def load_pipeline_profile(profile_path: str | Path | None = None) -> tuple[dict[str, Any], str]:
    path = resolve_profile_path(profile_path)
    if not path.exists():
        return copy.deepcopy(DEFAULT_PIPELINE_PROFILE), "default"

    loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
    if loaded is None:
        return copy.deepcopy(DEFAULT_PIPELINE_PROFILE), str(path)
    if not isinstance(loaded, dict):
        raise ValueError(f"Pipeline profile at '{path}' must be a mapping object.")
    merged = _deep_merge(DEFAULT_PIPELINE_PROFILE, loaded)
    return merged, str(path)
