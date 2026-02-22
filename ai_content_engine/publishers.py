from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any

from .models import ContentAsset


@dataclass(slots=True)
class PublishEvent:
    channel: str
    asset_id: str
    ok: bool
    message: str
    external_id: str | None = None


@dataclass(slots=True)
class PublishReport:
    dry_run: bool
    events: list[PublishEvent] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "dry_run": self.dry_run,
            "warnings": self.warnings,
            "events": [
                {
                    "channel": event.channel,
                    "asset_id": event.asset_id,
                    "ok": event.ok,
                    "message": event.message,
                    "external_id": event.external_id,
                }
                for event in self.events
            ],
            "success_count": sum(1 for event in self.events if event.ok),
            "error_count": sum(1 for event in self.events if not event.ok),
        }


def _post_json(url: str, payload: dict[str, Any], headers: dict[str, str], timeout: int = 30) -> dict[str, Any]:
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


class BufferPublisher:
    def __init__(self, api_token: str, profile_ids: list[str], dry_run: bool = True) -> None:
        self.api_token = api_token
        self.profile_ids = [profile.strip() for profile in profile_ids if profile.strip()]
        self.dry_run = dry_run
        self.url = "https://api.bufferapp.com/1/updates/create.json"

    def publish(self, asset: ContentAsset) -> PublishEvent:
        payload = {
            "text": f"{asset.hook}\n\n{asset.body}\n\n{asset.cta}",
            "profile_ids": self.profile_ids,
        }
        if self.dry_run:
            return PublishEvent(
                channel="buffer",
                asset_id=asset.id,
                ok=True,
                message=f"[dry-run] prepared Buffer payload for {asset.platform}",
            )

        response = _post_json(
            url=self.url,
            payload=payload,
            headers={"Authorization": f"Bearer {self.api_token}"},
        )
        update = response.get("updates", [{}])[0]
        external_id = str(update.get("id", ""))
        return PublishEvent(
            channel="buffer",
            asset_id=asset.id,
            ok=True,
            message="queued in Buffer",
            external_id=external_id or None,
        )


class TelegramPublisher:
    def __init__(self, bot_token: str, chat_id: str, dry_run: bool = True) -> None:
        self.bot_token = bot_token
        self.chat_id = chat_id
        self.dry_run = dry_run
        self.url = f"https://api.telegram.org/bot{bot_token}/sendMessage"

    def publish(self, asset: ContentAsset) -> PublishEvent:
        payload = {
            "chat_id": self.chat_id,
            "text": f"{asset.hook}\n\n{asset.body}\n\n{asset.cta}"[:4096],
            "disable_web_page_preview": True,
        }
        if self.dry_run:
            return PublishEvent(
                channel="telegram",
                asset_id=asset.id,
                ok=True,
                message="[dry-run] prepared Telegram message",
            )

        response = _post_json(url=self.url, payload=payload, headers={})
        external_id = str(response.get("result", {}).get("message_id", ""))
        return PublishEvent(
            channel="telegram",
            asset_id=asset.id,
            ok=True,
            message="sent to Telegram",
            external_id=external_id or None,
        )


class MultiChannelPublisher:
    def __init__(
        self,
        *,
        buffer_publisher: BufferPublisher | None = None,
        telegram_publisher: TelegramPublisher | None = None,
        telegram_only_native: bool = True,
    ) -> None:
        self.buffer_publisher = buffer_publisher
        self.telegram_publisher = telegram_publisher
        self.telegram_only_native = telegram_only_native

    @property
    def dry_run(self) -> bool:
        modes = []
        if self.buffer_publisher is not None:
            modes.append(self.buffer_publisher.dry_run)
        if self.telegram_publisher is not None:
            modes.append(self.telegram_publisher.dry_run)
        return all(modes) if modes else True

    def publish_assets(self, assets: list[ContentAsset]) -> PublishReport:
        report = PublishReport(dry_run=self.dry_run)
        for asset in assets:
            if self.buffer_publisher is not None:
                report.events.append(self._safe_publish(self.buffer_publisher.publish, asset))
            if self.telegram_publisher is not None and (
                not self.telegram_only_native or asset.platform == "telegram"
            ):
                report.events.append(self._safe_publish(self.telegram_publisher.publish, asset))
        return report

    @staticmethod
    def _safe_publish(publish_fn, asset: ContentAsset) -> PublishEvent:
        try:
            return publish_fn(asset)
        except Exception as exc:  # noqa: BLE001
            return PublishEvent(
                channel=publish_fn.__self__.__class__.__name__.replace("Publisher", "").lower(),
                asset_id=asset.id,
                ok=False,
                message=f"publish error: {exc}",
            )


def _parse_list_env(name: str) -> list[str]:
    value = os.getenv(name, "").strip()
    if not value:
        return []
    return [item.strip() for item in value.split(",") if item.strip()]


def build_publisher_from_env(
    *,
    use_buffer: bool,
    use_telegram: bool,
    dry_run: bool = True,
) -> tuple[MultiChannelPublisher | None, list[str]]:
    warnings: list[str] = []
    buffer_publisher = None
    telegram_publisher = None

    if use_buffer:
        token = os.getenv("BUFFER_API_TOKEN", "").strip()
        profiles = _parse_list_env("BUFFER_PROFILE_IDS")
        if not token or not profiles:
            warnings.append(
                "Buffer publish requested but BUFFER_API_TOKEN/BUFFER_PROFILE_IDS are missing."
            )
        else:
            buffer_publisher = BufferPublisher(api_token=token, profile_ids=profiles, dry_run=dry_run)

    if use_telegram:
        bot_token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
        chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
        if not bot_token or not chat_id:
            warnings.append(
                "Telegram publish requested but TELEGRAM_BOT_TOKEN/TELEGRAM_CHAT_ID are missing."
            )
        else:
            telegram_publisher = TelegramPublisher(
                bot_token=bot_token,
                chat_id=chat_id,
                dry_run=dry_run,
            )

    if buffer_publisher is None and telegram_publisher is None:
        return None, warnings

    return (
        MultiChannelPublisher(
            buffer_publisher=buffer_publisher,
            telegram_publisher=telegram_publisher,
        ),
        warnings,
    )
