from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any

SUPPORTED_SOCIAL_PLATFORMS = ("instagram", "tiktok", "linkedin", "x")
SUPPORTED_ORCHESTRATION_PROVIDERS = ("auto", "n8n", "make", "generic")
PLATFORM_ALIASES = {"twitter": "x"}


def normalize_platform(platform: str) -> str:
    value = platform.strip().lower()
    value = PLATFORM_ALIASES.get(value, value)
    if value not in SUPPORTED_SOCIAL_PLATFORMS:
        supported = ", ".join(SUPPORTED_SOCIAL_PLATFORMS)
        raise ValueError(f"Unsupported platform '{platform}'. Supported: {supported}")
    return value


def parse_platforms(value: str) -> list[str]:
    if not value.strip():
        return []
    normalized: list[str] = []
    for item in value.split(","):
        if not item.strip():
            continue
        platform = normalize_platform(item)
        if platform not in normalized:
            normalized.append(platform)
    return normalized


def _extract_external_id(payload: dict[str, Any]) -> str | None:
    for key in ("external_id", "id", "job_id", "task_id", "update_id"):
        value = payload.get(key)
        if value not in (None, ""):
            return str(value)

    data = payload.get("data")
    if isinstance(data, dict):
        for key in ("id", "external_id", "job_id"):
            value = data.get(key)
            if value not in (None, ""):
                return str(value)
    return None


def _post_json(url: str, payload: dict[str, Any], headers: dict[str, str], timeout: int) -> dict[str, Any]:
    request = urllib.request.Request(
        url=url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", **headers},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = response.read().decode("utf-8", errors="ignore")
            if not body:
                return {}
            return json.loads(body)
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="ignore")
        raise RuntimeError(f"{exc.code} {detail}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(str(exc.reason)) from exc


@dataclass(slots=True)
class OrchestrationWebhookConnector:
    platform: str
    webhook_url: str
    provider: str
    bearer_token: str = ""
    timeout_seconds: int = 30
    static_header_name: str = ""
    static_header_value: str = ""

    def publish(self, payload: dict[str, Any], dry_run: bool = True) -> dict[str, Any]:
        if dry_run:
            return {
                "external_id": None,
                "message": f"[dry-run] prepared {self.platform} webhook payload",
            }

        headers: dict[str, str] = {}
        if self.bearer_token:
            headers["Authorization"] = f"Bearer {self.bearer_token}"
        if self.static_header_name and self.static_header_value:
            headers[self.static_header_name] = self.static_header_value

        response = _post_json(
            url=self.webhook_url,
            payload=payload,
            headers=headers,
            timeout=self.timeout_seconds,
        )
        return {
            "external_id": _extract_external_id(response),
            "response": response,
        }


def _platform_env_key(platform: str) -> str:
    return platform.upper()


def _webhook_keys(platform: str, provider: str) -> list[str]:
    key = _platform_env_key(platform)
    if provider == "generic":
        return [f"{key}_WEBHOOK_URL"]
    if provider == "n8n":
        return [f"N8N_{key}_WEBHOOK_URL"]
    if provider == "make":
        return [f"MAKE_{key}_WEBHOOK_URL"]
    if provider == "auto":
        return [f"{key}_WEBHOOK_URL", f"N8N_{key}_WEBHOOK_URL", f"MAKE_{key}_WEBHOOK_URL"]
    raise ValueError(f"Unsupported orchestration provider: {provider}")


def _resolve_webhook(platform: str, provider: str) -> tuple[str | None, str | None]:
    for env_key in _webhook_keys(platform, provider):
        value = os.getenv(env_key, "").strip()
        if value:
            return value, env_key
    return None, None


def build_social_connectors_from_env(
    platforms: list[str],
    provider: str = "auto",
) -> tuple[dict[str, OrchestrationWebhookConnector], list[str]]:
    if provider not in SUPPORTED_ORCHESTRATION_PROVIDERS:
        supported = ", ".join(SUPPORTED_ORCHESTRATION_PROVIDERS)
        raise ValueError(f"Unsupported provider '{provider}'. Supported: {supported}")

    connectors: dict[str, OrchestrationWebhookConnector] = {}
    warnings: list[str] = []
    try:
        timeout_seconds = int(os.getenv("SOCIAL_WEBHOOK_TIMEOUT_SECONDS", "30"))
    except ValueError:
        timeout_seconds = 30
    common_bearer = os.getenv("SOCIAL_WEBHOOK_BEARER_TOKEN", "").strip()
    static_header_name = os.getenv("SOCIAL_WEBHOOK_HEADER_NAME", "").strip()
    static_header_value = os.getenv("SOCIAL_WEBHOOK_HEADER_VALUE", "").strip()

    for platform in platforms:
        normalized = normalize_platform(platform)
        webhook_url, source_env = _resolve_webhook(normalized, provider)
        if not webhook_url:
            warnings.append(
                f"No webhook configured for {normalized}. "
                f"Set one of: {', '.join(_webhook_keys(normalized, provider))}"
            )
            continue

        key = _platform_env_key(normalized)
        platform_bearer = os.getenv(f"{key}_WEBHOOK_BEARER_TOKEN", "").strip()
        connector = OrchestrationWebhookConnector(
            platform=normalized,
            webhook_url=webhook_url,
            provider=provider if provider != "auto" else (source_env or "auto"),
            bearer_token=platform_bearer or common_bearer,
            timeout_seconds=timeout_seconds,
            static_header_name=static_header_name,
            static_header_value=static_header_value,
        )
        connectors[normalized] = connector
    return connectors, warnings
