import tempfile
import unittest

from fastapi.testclient import TestClient

from ai_content_engine.webapp import app


class WebAppTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = TestClient(app)

    def test_health(self) -> None:
        response = self.client.get("/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok"})

    def test_api_generate(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            payload = {
                "transcript": "One long-form asset can be repurposed across platforms.",
                "provider": "heuristic",
                "model": "gpt-4o-mini",
                "days": 7,
                "brand": "Demo",
                "audience": "Founders",
                "tone": "direct",
                "lead_offer": "Checklist",
                "output_dir": temp_dir,
                "publish_buffer": False,
                "publish_telegram": False,
                "publish_live": False,
            }
            response = self.client.post("/api/generate", json=payload)

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertIn("summary", data)
        self.assertIn("output_paths", data)
        self.assertIn("content_plan.json", data["output_paths"]["json"])
        self.assertIn("active_assets_count", data)
        self.assertIn("quick_wins", data)


if __name__ == "__main__":
    unittest.main()
