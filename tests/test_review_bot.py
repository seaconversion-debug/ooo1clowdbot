import csv
import json
import tempfile
import unittest
from pathlib import Path

from ai_content_engine.review_bot import enqueue_variant_assets, evaluate_review_cycle


class ReviewBotTests(unittest.TestCase):
    def _content_plan(self, path: Path) -> None:
        data = {
            "assets": [
                {
                    "id": "instagram-reel-1",
                    "platform": "instagram",
                    "format": "reel",
                    "hook": "Hook A",
                    "body": "Body A",
                    "cta": "CTA A",
                    "source_message": "Message A",
                    "intent": "system_design",
                    "cta_route": "lead_form",
                    "predicted_profit_score": 1.2,
                }
            ],
            "review_tasks": [
                {
                    "asset_id": "instagram-reel-1",
                    "review_at": "2020-01-01T12:00:00Z",
                    "objective": "reach",
                    "evaluation_rule": "rule",
                    "action_if_low": "iterate",
                }
            ],
            "metadata": {"lead_offer": "Checklist"},
        }
        path.write_text(json.dumps(data), encoding="utf-8")

    def _metrics_csv(self, path: Path, leads: float = 0.0, impressions: float = 100.0) -> None:
        with path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            writer.writerow(["asset_id", "impressions", "clicks", "saves", "shares", "leads"])
            writer.writerow(["instagram-reel-1", impressions, 1, 0, 0, leads])

    def test_review_cycle_generates_variant_when_underperforming(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            base = Path(temp_dir)
            content_plan = base / "content_plan.json"
            metrics = base / "metrics.csv"
            out = base / "out"
            self._content_plan(content_plan)
            self._metrics_csv(metrics, leads=0.0, impressions=100.0)

            result = evaluate_review_cycle(
                content_plan_path=content_plan,
                metrics_path=metrics,
                output_dir=out,
                as_of="2024-01-01T00:00:00Z",
                baseline_engagement_rate=0.05,
                baseline_ctr=0.05,
                min_leads_keep=1.0,
            )
            summary = result["report"]["summary"]
            self.assertEqual(summary["iterated"], 1)
            self.assertEqual(summary["kept"], 0)
            self.assertTrue(Path(result["variants_csv_path"]).exists())

    def test_review_cycle_keeps_asset_when_leads_present(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            base = Path(temp_dir)
            content_plan = base / "content_plan.json"
            metrics = base / "metrics.csv"
            out = base / "out"
            self._content_plan(content_plan)
            self._metrics_csv(metrics, leads=2.0, impressions=100.0)

            result = evaluate_review_cycle(
                content_plan_path=content_plan,
                metrics_path=metrics,
                output_dir=out,
                as_of="2024-01-01T00:00:00Z",
                baseline_engagement_rate=0.05,
                baseline_ctr=0.05,
                min_leads_keep=1.0,
            )
            summary = result["report"]["summary"]
            self.assertEqual(summary["iterated"], 0)
            self.assertEqual(summary["kept"], 1)

    def test_enqueue_variant_assets(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            base = Path(temp_dir)
            queue_db = base / "queue.db"
            variants = [
                {
                    "id": "instagram-reel-1-variant-b",
                    "platform": "instagram",
                    "format": "reel",
                    "hook": "Hook",
                    "body": "Body",
                    "cta": "CTA",
                    "source_message": "Message",
                    "intent": "offer",
                    "cta_route": "dm_keyword",
                    "predicted_profit_score": 1.4,
                }
            ]
            summary = enqueue_variant_assets(
                variants=variants,
                queue_db=queue_db,
                max_attempts=2,
                queue_platforms="instagram",
            )
            self.assertEqual(summary["created"], 1)
            self.assertEqual(summary["duplicate"], 0)

    def test_enqueue_variant_assets_skips_unsupported_inferred_platforms(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            base = Path(temp_dir)
            queue_db = base / "queue.db"
            variants = [
                {
                    "id": "telegram-broadcast-1-variant-b",
                    "platform": "telegram",
                    "format": "broadcast",
                    "hook": "Hook",
                    "body": "Body",
                    "cta": "CTA",
                    "source_message": "Message",
                    "intent": "offer",
                    "cta_route": "telegram_dm",
                    "predicted_profit_score": 1.1,
                }
            ]
            summary = enqueue_variant_assets(
                variants=variants,
                queue_db=queue_db,
                max_attempts=2,
                queue_platforms="",
            )
            self.assertEqual(summary["created"], 0)
            self.assertIn("telegram", summary["skipped_platforms"])


if __name__ == "__main__":
    unittest.main()
