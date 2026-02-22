import tempfile
import unittest
from pathlib import Path

from ai_content_engine.engine import HeuristicContentEngine
from ai_content_engine.models import CreatorContext
from ai_content_engine.pipeline_profile import load_pipeline_profile


class PipelineProfileTests(unittest.TestCase):
    def test_missing_profile_falls_back_to_default(self) -> None:
        profile, source = load_pipeline_profile("/tmp/non-existent-profile.yaml")
        self.assertEqual(source, "default")
        self.assertIn("distribution", profile)
        self.assertIn("platform_blueprint", profile["distribution"])

    def test_engine_uses_custom_profile(self) -> None:
        custom_profile = """
distribution:
  platform_blueprint:
    - platform: instagram
      format: reel
      variants: 1
      objective: reach
content_packages:
  shorts:
    objective: custom_reach
    lane: distribution
    match_formats: [reel]
    match_platforms: [instagram]
    notes: custom short track
lead_attribution:
  defaults:
    utm_source: organic
    utm_medium: social
    utm_campaign: custom_campaign
    crm_stage: new_lead
    email_stage: welcome_0
  sources:
    instagram:
      utm_campaign: custom_ig
      crm_stage: social_new
      email_stage: ig_welcome
"""
        with tempfile.TemporaryDirectory() as temp_dir:
            profile_path = Path(temp_dir) / "profile.yaml"
            profile_path.write_text(custom_profile, encoding="utf-8")
            engine = HeuristicContentEngine()
            context = CreatorContext(
                brand="Test Brand",
                audience="Founders",
                tone="direct",
                lead_offer="Checklist",
            )
            result = engine.generate(
                transcript="One source. Multiple channels.",
                context=context,
                days=7,
                pipeline_profile_path=str(profile_path),
            )

        self.assertEqual(result.pipeline_profile["source"], str(profile_path))
        self.assertEqual(len(result.assets), 1)
        self.assertEqual(result.assets[0].platform, "instagram")
        self.assertEqual(result.lead_attribution_events[0].utm_campaign, "custom_ig")


if __name__ == "__main__":
    unittest.main()
