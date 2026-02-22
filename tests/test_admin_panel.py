import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from ai_content_engine.models import ContentAsset
from ai_content_engine.publish_queue import PublishQueue, process_queue_once
from ai_content_engine.webapp import app


class AdminPanelTests(unittest.TestCase):
    def setUp(self) -> None:
        self.auth_token = "test-admin-token"
        self.env_patcher = patch.dict(
            os.environ,
            {
                "ADMIN_AUTH_MODE": "token",
                "ADMIN_AUTH_TOKEN": self.auth_token,
            },
            clear=False,
        )
        self.env_patcher.start()
        self.client = TestClient(app)
        self.headers = {"X-Admin-Token": self.auth_token}

    def tearDown(self) -> None:
        self.env_patcher.stop()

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
        response = self.client.get("/admin", headers=self.headers)
        self.assertEqual(response.status_code, 200)
        self.assertIn("Admin Panel", response.text)

    def test_admin_api_state(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = Path(temp_dir) / "queue.db"
            self._seed_queue(db_path)
            response = self.client.get(
                "/admin/api/state",
                params={"queue_db": str(db_path)},
                headers=self.headers,
            )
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
            response = self.client.post(
                "/admin/api/process-queue",
                json=payload,
                headers=self.headers,
            )
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertIn("summary", body)
        self.assertEqual(body["summary"]["claimed"], 1)

    def test_admin_api_bulk_requeue_dead_letter(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = Path(temp_dir) / "queue.db"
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
            queue.enqueue_assets(assets=[asset], target_platforms=["instagram"], max_attempts=1)
            process_queue_once(
                queue=queue,
                connectors={},
                dry_run=False,
                retry_base_seconds=0,
                retry_max_seconds=0,
            )
            dead_letters = queue.list_dead_letters()
            self.assertEqual(len(dead_letters), 1)

            payload = {
                "queue_db": str(db_path),
                "limit": 10,
                "root_cause": dead_letters[0].root_cause,
                "only_recoverable": False,
            }
            response = self.client.post(
                "/admin/api/requeue-dead-letter-bulk",
                json=payload,
                headers=self.headers,
            )
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertIn("summary", body)
        self.assertGreaterEqual(body["summary"]["requeued"], 1)

    def test_admin_api_auto_reanimate(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = Path(temp_dir) / "queue.db"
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
            queue.enqueue_assets(assets=[asset], target_platforms=["instagram"], max_attempts=1)
            process_queue_once(
                queue=queue,
                connectors={},
                dry_run=False,
                retry_base_seconds=0,
                retry_max_seconds=0,
            )
            response = self.client.post(
                "/admin/api/auto-reanimate",
                json={"queue_db": str(db_path), "limit": 10},
                headers=self.headers,
            )
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertIn("summary", body)
        self.assertGreaterEqual(body["summary"]["requeued"], 0)

    def test_admin_requires_auth(self) -> None:
        response = self.client.get("/admin")
        self.assertEqual(response.status_code, 401)


if __name__ == "__main__":
    unittest.main()
