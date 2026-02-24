import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from ai_content_engine.webapp import app


class ClientPortalTests(unittest.TestCase):
    def setUp(self) -> None:
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.db_path = Path(temp_dir.name) / "client_portal.db"

        self.env_patcher = patch.dict(
            os.environ,
            {"CLIENT_PORTAL_DB": str(self.db_path)},
            clear=False,
        )
        self.env_patcher.start()
        self.addCleanup(self.env_patcher.stop)
        self.client = TestClient(app)

    def test_dashboard_requires_login(self) -> None:
        response = self.client.get("/app/dashboard", follow_redirects=False)
        self.assertEqual(response.status_code, 303)
        self.assertEqual(response.headers.get("location"), "/app/login")

    def test_register_and_create_project(self) -> None:
        response = self.client.post(
            "/app/register",
            data={
                "email": "Owner@Example.com",
                "password": "strong-pass-123",
                "confirm_password": "strong-pass-123",
            },
            follow_redirects=False,
        )
        self.assertEqual(response.status_code, 303)
        self.assertEqual(response.headers.get("location"), "/app/dashboard")

        dashboard = self.client.get("/app/dashboard")
        self.assertEqual(dashboard.status_code, 200)
        self.assertIn("owner@example.com", dashboard.text)

        created = self.client.post(
            "/app/projects",
            data={
                "name": "Dental Leads Pipeline",
                "niche": "dental clinics",
                "lead_offer": "free strategy call",
            },
        )
        self.assertEqual(created.status_code, 200)
        self.assertIn("Project created.", created.text)
        self.assertIn("Dental Leads Pipeline", created.text)

    def test_projects_are_isolated_by_user(self) -> None:
        user_a = TestClient(app)
        user_a.post(
            "/app/register",
            data={
                "email": "a@example.com",
                "password": "strong-pass-123",
                "confirm_password": "strong-pass-123",
            },
        )
        user_a.post(
            "/app/projects",
            data={"name": "Alpha Project", "niche": "b2b", "lead_offer": "audit"},
        )

        user_b = TestClient(app)
        user_b.post(
            "/app/register",
            data={
                "email": "b@example.com",
                "password": "strong-pass-123",
                "confirm_password": "strong-pass-123",
            },
        )
        dashboard_b = user_b.get("/app/dashboard")
        self.assertEqual(dashboard_b.status_code, 200)
        self.assertNotIn("Alpha Project", dashboard_b.text)
        self.assertIn("No projects yet.", dashboard_b.text)


if __name__ == "__main__":
    unittest.main()
