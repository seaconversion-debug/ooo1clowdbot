import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from ai_content_engine.client_portal import ClientPortalStore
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

    def _register(self, client: TestClient, email: str) -> None:
        response = client.post(
            "/app/register",
            data={
                "email": email,
                "password": "strong-pass-123",
                "confirm_password": "strong-pass-123",
            },
            follow_redirects=False,
        )
        self.assertEqual(response.status_code, 303)
        self.assertEqual(response.headers.get("location"), "/app/dashboard")

    def _project_id_for_email(self, email: str) -> int:
        store = ClientPortalStore(self.db_path)
        user = store.get_user_by_email(email=email)
        self.assertIsNotNone(user)
        projects = store.list_accessible_projects(user_id=int(user["id"]), limit=10)
        self.assertGreaterEqual(len(projects), 1)
        return int(projects[0]["id"])

    def _user_id_for_email(self, email: str) -> int:
        store = ClientPortalStore(self.db_path)
        user = store.get_user_by_email(email=email)
        self.assertIsNotNone(user)
        return int(user["id"])

    def test_dashboard_requires_login(self) -> None:
        response = self.client.get("/app/dashboard", follow_redirects=False)
        self.assertEqual(response.status_code, 303)
        self.assertEqual(response.headers.get("location"), "/app/login")

    def test_register_and_create_project(self) -> None:
        self._register(self.client, "Owner@Example.com")

        dashboard = self.client.get("/app/dashboard")
        self.assertEqual(dashboard.status_code, 200)
        self.assertIn("owner@example.com", dashboard.text)
        self.assertIn("Portfolio sales dashboard", dashboard.text)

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
        self.assertIn("owner", created.text)

    def test_projects_are_isolated_by_user(self) -> None:
        user_a = TestClient(app)
        self._register(user_a, "a@example.com")
        user_a.post(
            "/app/projects",
            data={"name": "Alpha Project", "niche": "b2b", "lead_offer": "audit"},
        )

        user_b = TestClient(app)
        self._register(user_b, "b@example.com")
        dashboard_b = user_b.get("/app/dashboard")
        self.assertEqual(dashboard_b.status_code, 200)
        self.assertNotIn("Alpha Project", dashboard_b.text)
        self.assertIn("No projects yet.", dashboard_b.text)

    def test_roles_enforce_write_permissions(self) -> None:
        owner = TestClient(app)
        self._register(owner, "owner@example.com")
        owner.post(
            "/app/projects",
            data={"name": "Revenue Engine", "niche": "consulting", "lead_offer": "audit call"},
        )
        project_id = self._project_id_for_email("owner@example.com")

        readonly_user = TestClient(app)
        self._register(readonly_user, "readonly@example.com")

        response = owner.post(
            f"/app/projects/{project_id}/members",
            data={"member_email": "readonly@example.com", "role": "read_only"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("read_only", response.text)

        denied = readonly_user.post(
            f"/app/projects/{project_id}/sales",
            data={
                "period_date": "2026-01-01",
                "impressions": 1000,
                "clicks": 50,
                "leads": 10,
                "sales": 2,
                "revenue": 300.0,
                "ad_cost": 100.0,
            },
        )
        self.assertEqual(denied.status_code, 403)
        self.assertIn("Only owner/manager can add sales metrics.", denied.text)

        promote = owner.post(
            f"/app/projects/{project_id}/members",
            data={"member_email": "readonly@example.com", "role": "manager"},
        )
        self.assertEqual(promote.status_code, 200)
        self.assertIn("manager", promote.text)

        allowed = readonly_user.post(
            f"/app/projects/{project_id}/sales",
            data={
                "period_date": "2026-01-02",
                "impressions": 2000,
                "clicks": 80,
                "leads": 20,
                "sales": 4,
                "revenue": 600.0,
                "ad_cost": 180.0,
                "notes": "manager update",
            },
        )
        self.assertEqual(allowed.status_code, 200)
        self.assertIn("Sales metric saved.", allowed.text)

    def test_project_workspace_generation(self) -> None:
        owner = TestClient(app)
        self._register(owner, "gen-owner@example.com")
        owner.post(
            "/app/projects",
            data={"name": "Generation Project", "niche": "coaches", "lead_offer": "mini-audit"},
        )
        project_id = self._project_id_for_email("gen-owner@example.com")

        with tempfile.TemporaryDirectory() as temp_dir:
            response = owner.post(
                f"/app/projects/{project_id}/generate",
                data={
                    "transcript": "One podcast can be repurposed into multiple assets.",
                    "provider": "heuristic",
                    "model": "gpt-4o-mini",
                    "days": 7,
                    "output_dir": str(Path(temp_dir) / "generated"),
                    "queue_platforms": "",
                },
            )
        self.assertEqual(response.status_code, 200)
        self.assertIn("Generation done:", response.text)
        self.assertIn("content_plan.json", response.text)

    def test_sales_dashboard_metrics_visible(self) -> None:
        owner = TestClient(app)
        self._register(owner, "sales-owner@example.com")
        owner.post(
            "/app/projects",
            data={"name": "Sales Project", "niche": "info products", "lead_offer": "webinar"},
        )
        project_id = self._project_id_for_email("sales-owner@example.com")

        owner.post(
            f"/app/projects/{project_id}/sales",
            data={
                "period_date": "2026-01-03",
                "impressions": 3000,
                "clicks": 120,
                "leads": 30,
                "sales": 6,
                "revenue": 1200.0,
                "ad_cost": 400.0,
                "notes": "first batch",
            },
        )
        workspace = owner.get(f"/app/projects/{project_id}")
        self.assertEqual(workspace.status_code, 200)
        self.assertIn("Sales dashboard", workspace.text)
        self.assertIn("roi=", workspace.text)
        self.assertIn("first batch", workspace.text)

    def test_onboarding_progress_flow(self) -> None:
        user = TestClient(app)
        self._register(user, "onboarding@example.com")

        start = user.get("/app/onboarding")
        self.assertEqual(start.status_code, 200)
        self.assertIn("0% complete", start.text)

        step1 = user.post(
            "/app/onboarding/create-starter",
            data={
                "name": "Starter",
                "niche": "consulting",
                "lead_offer": "audit",
            },
        )
        self.assertEqual(step1.status_code, 200)
        self.assertIn("33% complete", step1.text)

        project_id = self._project_id_for_email("onboarding@example.com")
        with tempfile.TemporaryDirectory() as temp_dir:
            user.post(
                f"/app/projects/{project_id}/generate",
                data={
                    "transcript": "Podcast transcript for onboarding generation.",
                    "provider": "heuristic",
                    "output_dir": str(Path(temp_dir) / "generated"),
                },
            )
        step2 = user.get("/app/onboarding")
        self.assertEqual(step2.status_code, 200)
        self.assertIn("67% complete", step2.text)

        user.post(
            f"/app/projects/{project_id}/sales",
            data={
                "period_date": "2026-01-05",
                "impressions": 1200,
                "clicks": 70,
                "leads": 14,
                "sales": 3,
                "revenue": 500.0,
                "ad_cost": 150.0,
            },
        )
        completed = user.get("/app/onboarding")
        self.assertEqual(completed.status_code, 200)
        self.assertIn("100% complete", completed.text)
        self.assertIn("Onboarding completed.", completed.text)

    def test_starter_plan_project_limit_and_upgrade(self) -> None:
        user = TestClient(app)
        self._register(user, "plan-owner@example.com")
        for idx in range(3):
            response = user.post(
                "/app/projects",
                data={"name": f"Project {idx+1}", "niche": "retail", "lead_offer": "sample"},
            )
            self.assertEqual(response.status_code, 200)

        blocked = user.post(
            "/app/projects",
            data={"name": "Project 4", "niche": "retail", "lead_offer": "sample"},
        )
        self.assertEqual(blocked.status_code, 400)
        self.assertIn("Project limit reached", blocked.text)

        upgraded = user.post("/app/billing/update", data={"plan": "pro"})
        self.assertEqual(upgraded.status_code, 200)
        self.assertIn("Plan updated to &#x27;pro&#x27;.", upgraded.text)

        after_upgrade = user.post(
            "/app/projects",
            data={"name": "Project 4", "niche": "retail", "lead_offer": "sample"},
        )
        self.assertEqual(after_upgrade.status_code, 200)
        self.assertIn("Project 4", after_upgrade.text)

    def test_generation_limit_enforced_for_starter_plan(self) -> None:
        user = TestClient(app)
        self._register(user, "quota-owner@example.com")
        user.post(
            "/app/projects",
            data={"name": "Quota Project", "niche": "wellness", "lead_offer": "audit"},
        )
        project_id = self._project_id_for_email("quota-owner@example.com")
        user_id = self._user_id_for_email("quota-owner@example.com")

        store = ClientPortalStore(self.db_path)
        for _ in range(30):
            store.record_project_run(
                project_id=project_id,
                user_id=user_id,
                output_json_path="output/demo/content_plan.json",
                assets_count=10,
                active_assets_count=8,
            )

        blocked = user.post(
            f"/app/projects/{project_id}/generate",
            data={
                "transcript": "Transcript for blocked generation.",
                "provider": "heuristic",
            },
        )
        self.assertEqual(blocked.status_code, 403)
        self.assertIn("Monthly generation limit reached", blocked.text)


if __name__ == "__main__":
    unittest.main()
