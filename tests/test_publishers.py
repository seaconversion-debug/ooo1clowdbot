import os
import unittest
from unittest.mock import patch

from ai_content_engine.models import ContentAsset
from ai_content_engine.publishers import build_publisher_from_env


class PublisherFactoryTests(unittest.TestCase):
    def test_missing_env_returns_warning(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            publisher, warnings = build_publisher_from_env(
                use_buffer=True,
                use_telegram=True,
                dry_run=True,
            )
        self.assertIsNone(publisher)
        self.assertGreaterEqual(len(warnings), 2)

    def test_dry_run_publish_generates_events(self) -> None:
        env = {
            "BUFFER_API_TOKEN": "token",
            "BUFFER_PROFILE_IDS": "profile_1",
            "TELEGRAM_BOT_TOKEN": "bot",
            "TELEGRAM_CHAT_ID": "chat",
        }
        assets = [
            ContentAsset(
                id="instagram-reel-1",
                platform="instagram",
                format="reel",
                hook="Hook A",
                body="Body A",
                cta="CTA A",
                source_message="Message A",
            ),
            ContentAsset(
                id="telegram-broadcast-1",
                platform="telegram",
                format="broadcast",
                hook="Hook B",
                body="Body B",
                cta="CTA B",
                source_message="Message B",
            ),
        ]

        with patch.dict(os.environ, env, clear=True):
            publisher, warnings = build_publisher_from_env(
                use_buffer=True,
                use_telegram=True,
                dry_run=True,
            )
        self.assertIsNotNone(publisher)
        self.assertEqual(warnings, [])

        report = publisher.publish_assets(assets)  # type: ignore[union-attr]
        self.assertTrue(report.dry_run)
        self.assertEqual(len(report.events), 3)
        self.assertTrue(all(event.ok for event in report.events))


if __name__ == "__main__":
    unittest.main()
