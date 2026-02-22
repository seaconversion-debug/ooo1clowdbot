import os
import unittest
from unittest.mock import patch

from ai_content_engine.social_orchestration import (
    build_social_connectors_from_env,
    parse_platforms,
)


class SocialOrchestrationTests(unittest.TestCase):
    def test_parse_platforms_normalizes_aliases(self) -> None:
        platforms = parse_platforms("instagram, twitter,linkedin")
        self.assertEqual(platforms, ["instagram", "x", "linkedin"])

    def test_build_connectors_from_env(self) -> None:
        env = {
            "N8N_INSTAGRAM_WEBHOOK_URL": "https://example.com/ig",
            "N8N_X_WEBHOOK_URL": "https://example.com/x",
        }
        with patch.dict(os.environ, env, clear=True):
            connectors, warnings = build_social_connectors_from_env(
                ["instagram", "x", "linkedin"],
                provider="n8n",
            )
        self.assertIn("instagram", connectors)
        self.assertIn("x", connectors)
        self.assertNotIn("linkedin", connectors)
        self.assertEqual(len(warnings), 1)

    def test_dry_run_publish(self) -> None:
        env = {"INSTAGRAM_WEBHOOK_URL": "https://example.com/instagram"}
        with patch.dict(os.environ, env, clear=True):
            connectors, warnings = build_social_connectors_from_env(["instagram"], provider="auto")
        self.assertEqual(warnings, [])
        response = connectors["instagram"].publish({"asset_id": "asset-1"}, dry_run=True)
        self.assertIn("dry-run", response["message"])


if __name__ == "__main__":
    unittest.main()
