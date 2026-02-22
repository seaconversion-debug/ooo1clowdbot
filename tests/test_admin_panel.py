import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from ai_content_engine.models import ContentAsset
from ai_content_engine.publish_queue import PublishQueue
from ai_content_engine.webapp import app


class AdminPanelTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = TestClient(app)

    def _seed_queue(self, db_path: Path) -> None:
        queue = PublishQueue(db_path)
        asset = ContentAsset(
            id="instagram-1",
            platform="instagram",
            format="reel",
            hook="Hook",
            body="Body",
            cta="CTA",
            source_message="Message",
        )
        queue.enqueue_assets(assets=[asset], target_platforms=["instagram"], max_attempts=2)

    def test_admin_page_renders(self) -> None:
        response = self.client.get("/admin")
        self.assertEqual(response.status_code, 200)
        self.assertIn("Admin Panel", response.text)

    def test_admin_api_state(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = Path(temp_dir) / "queue.db"
            self._seed_queue(db_path)
            response = self.client.get("/admin/api/state", params={"queue_db": str(db_path)})
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertIn("stats", body)
        self.assertEqual(body["stats"]["queued"], 1)
        self.assertEqual(len(body["jobs"]), 1)

    def test_admin_api_process_queue(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = Path(temp_dir) / "queue.db"
            log_path = Path(temp_dir) / "queue.log"
            self._seed_queue(db_path)
            payload = {
                "queue_db": str(db_path),
                "queue_log": str(log_path),
                "platforms": "instagram",
                "provider": "auto",
                "live": False,
                "limit": 10,
                "batch_size": 5,
                "rate_limit_per_second": 0,
                "retry_base_seconds": 0,
                "retry_max_seconds": 0,
            }
            response = self.client.post("/admin/api/process-queue", json=payload)
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertIn("summary", body)
        self.assertEqual(body["summary"]["claimed"], 1)


if __name__ == "__main__":
    unittest.main()
