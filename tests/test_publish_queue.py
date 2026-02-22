import tempfile
import unittest
from pathlib import Path

from ai_content_engine.models import ContentAsset
from ai_content_engine.publish_queue import PublishQueue, process_queue_once


class FakeConnector:
    def __init__(self, fail_times: int = 0) -> None:
        self.fail_times = fail_times
        self.calls = 0

    def publish(self, payload, dry_run: bool = True):  # noqa: ANN001
        self.calls += 1
        if self.calls <= self.fail_times:
            raise RuntimeError("temporary_failure")
        return {"external_id": f"ext-{payload['asset_id']}"}


class PublishQueueTests(unittest.TestCase):
    def _asset(self, platform: str = "instagram") -> ContentAsset:
        return ContentAsset(
            id=f"{platform}-1",
            platform=platform,
            format="post",
            hook="Hook",
            body="Body",
            cta="CTA",
            source_message="Message",
        )

    def test_enqueue_assets(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            queue = PublishQueue(Path(temp_dir) / "queue.db")
            count = queue.enqueue_assets(
                assets=[self._asset("instagram"), self._asset("linkedin")],
                target_platforms=["instagram"],
                max_attempts=3,
            )
            self.assertEqual(count, 1)
            stats = queue.stats()
            self.assertEqual(stats["queued"], 1)

    def test_retry_then_success(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            queue = PublishQueue(Path(temp_dir) / "queue.db")
            queue.enqueue_assets(
                assets=[self._asset("instagram")],
                target_platforms=["instagram"],
                max_attempts=2,
            )
            connector = FakeConnector(fail_times=1)

            first = process_queue_once(
                queue=queue,
                connectors={"instagram": connector},
                dry_run=False,
                retry_base_seconds=0,
                retry_max_seconds=0,
            )
            self.assertEqual(first["retry"], 1)

            second = process_queue_once(
                queue=queue,
                connectors={"instagram": connector},
                dry_run=False,
                retry_base_seconds=0,
                retry_max_seconds=0,
            )
            self.assertEqual(second["success"], 1)
            stats = queue.stats()
            self.assertEqual(stats["success"], 1)
            self.assertEqual(stats["failed"], 0)

    def test_missing_connector_fails_when_attempts_exhausted(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            queue = PublishQueue(Path(temp_dir) / "queue.db")
            queue.enqueue_assets(
                assets=[self._asset("instagram")],
                target_platforms=["instagram"],
                max_attempts=1,
            )
            summary = process_queue_once(
                queue=queue,
                connectors={},
                dry_run=False,
                retry_base_seconds=0,
                retry_max_seconds=0,
            )
            self.assertEqual(summary["failed"], 1)
            stats = queue.stats()
            self.assertEqual(stats["failed"], 1)


if __name__ == "__main__":
    unittest.main()
