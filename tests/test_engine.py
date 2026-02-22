import tempfile
import unittest
from pathlib import Path

from ai_content_engine.engine import HeuristicContentEngine
from ai_content_engine.io import write_outputs
from ai_content_engine.models import CreatorContext


SAMPLE_TEXT = """
One long-form video should feed your full weekly distribution.
Use AI to extract messages, build hooks, and draft platform-specific versions.
Automation helps publish consistently and convert attention into qualified leads.
"""


class HeuristicContentEngineTests(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = HeuristicContentEngine()
        self.context = CreatorContext(
            brand="Test Brand",
            audience="Founders",
            tone="concise and practical",
            lead_offer="Content engine checklist",
        )

    def test_generates_assets_for_multiple_platforms(self) -> None:
        result = self.engine.generate(SAMPLE_TEXT, context=self.context, days=10)
        self.assertGreaterEqual(len(result.assets), 10)
        self.assertGreaterEqual(len({asset.platform for asset in result.assets}), 5)
        self.assertTrue(result.summary)
        self.assertGreaterEqual(len(result.key_messages), 1)
        self.assertGreaterEqual(len(result.content_packages), 3)
        self.assertEqual(len(result.lead_attribution_events), len(result.assets))
        self.assertEqual(len(result.review_tasks), len(result.assets))
        self.assertTrue(all(asset.predicted_profit_score > 0 for asset in result.assets))
        self.assertIn("source", result.pipeline_profile)

    def test_calendar_fits_window(self) -> None:
        result = self.engine.generate(SAMPLE_TEXT, context=self.context, days=7)
        distinct_dates = {item.date for item in result.calendar}
        self.assertLessEqual(len(distinct_dates), 7)
        self.assertEqual(len(result.calendar), len(result.assets))

    def test_export_files_are_written(self) -> None:
        result = self.engine.generate(SAMPLE_TEXT, context=self.context, days=7)
        with tempfile.TemporaryDirectory() as temp_dir:
            paths = write_outputs(result, Path(temp_dir))
            for path in paths.values():
                self.assertTrue(path.exists(), f"Missing exported file: {path}")


if __name__ == "__main__":
    unittest.main()
