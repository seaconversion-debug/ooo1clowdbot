from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import secrets
import sqlite3
from pathlib import Path
from typing import Any

DEFAULT_CLIENT_PORTAL_DB = "output/client_portal.db"
PASSWORD_HASH_SCHEME = "pbkdf2_sha256"
PASSWORD_HASH_ITERATIONS = 200_000
PROJECT_ROLES = ("owner", "manager", "read_only")
PROJECT_WRITE_ROLES = {"owner", "manager"}
PLAN_CATALOG: dict[str, dict[str, int]] = {
    "starter": {"project_limit": 3, "monthly_generation_limit": 30},
    "pro": {"project_limit": 15, "monthly_generation_limit": 250},
    "agency": {"project_limit": 100, "monthly_generation_limit": 2_000},
}


def _utc_now() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


def _iso(value: dt.datetime) -> str:
    return value.isoformat(timespec="seconds")


def _normalize_email(email: str) -> str:
    return email.strip().lower()


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt,
        PASSWORD_HASH_ITERATIONS,
    )
    return (
        f"{PASSWORD_HASH_SCHEME}${PASSWORD_HASH_ITERATIONS}$"
        f"{salt.hex()}${digest.hex()}"
    )


def verify_password(password: str, stored_hash: str) -> bool:
    parts = stored_hash.split("$")
    if len(parts) != 4:
        return False
    scheme, iterations_raw, salt_hex, digest_hex = parts
    if scheme != PASSWORD_HASH_SCHEME:
        return False
    try:
        iterations = int(iterations_raw)
        salt = bytes.fromhex(salt_hex)
        expected_digest = bytes.fromhex(digest_hex)
    except ValueError:
        return False

    actual_digest = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt,
        iterations,
    )
    return hmac.compare_digest(actual_digest, expected_digest)


def resolve_client_portal_db_path(raw_path: str) -> Path:
    value = raw_path.strip() if raw_path.strip() else DEFAULT_CLIENT_PORTAL_DB
    return Path(value)


def normalize_project_role(raw_role: str) -> str:
    value = raw_role.strip().lower().replace("-", "_")
    if value == "readonly":
        value = "read_only"
    if value not in PROJECT_ROLES:
        supported = ", ".join(PROJECT_ROLES)
        raise ValueError(f"Unsupported role '{raw_role}'. Supported: {supported}")
    return value


def can_write_project(role: str) -> bool:
    return role in PROJECT_WRITE_ROLES


class ClientPortalStore:
    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        schema = """
        CREATE TABLE IF NOT EXISTS client_users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            email TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS client_sessions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            session_token TEXT NOT NULL UNIQUE,
            created_at TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            last_seen_at TEXT NOT NULL,
            FOREIGN KEY(user_id) REFERENCES client_users(id)
        );

        CREATE TABLE IF NOT EXISTS client_projects (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            name TEXT NOT NULL,
            niche TEXT NOT NULL DEFAULT '',
            lead_offer TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            FOREIGN KEY(user_id) REFERENCES client_users(id)
        );

        CREATE INDEX IF NOT EXISTS idx_client_sessions_token
        ON client_sessions(session_token);

        CREATE INDEX IF NOT EXISTS idx_client_projects_user
        ON client_projects(user_id, id DESC);

        CREATE TABLE IF NOT EXISTS client_project_members (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            project_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            role TEXT NOT NULL CHECK (role IN ('owner', 'manager', 'read_only')),
            created_at TEXT NOT NULL,
            UNIQUE(project_id, user_id),
            FOREIGN KEY(project_id) REFERENCES client_projects(id),
            FOREIGN KEY(user_id) REFERENCES client_users(id)
        );

        CREATE INDEX IF NOT EXISTS idx_client_project_members_project
        ON client_project_members(project_id, role);

        CREATE INDEX IF NOT EXISTS idx_client_project_members_user
        ON client_project_members(user_id, project_id);

        CREATE TABLE IF NOT EXISTS client_project_sales_metrics (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            project_id INTEGER NOT NULL,
            period_date TEXT NOT NULL,
            impressions INTEGER NOT NULL DEFAULT 0,
            clicks INTEGER NOT NULL DEFAULT 0,
            leads INTEGER NOT NULL DEFAULT 0,
            sales INTEGER NOT NULL DEFAULT 0,
            revenue REAL NOT NULL DEFAULT 0,
            ad_cost REAL NOT NULL DEFAULT 0,
            notes TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            FOREIGN KEY(project_id) REFERENCES client_projects(id)
        );

        CREATE INDEX IF NOT EXISTS idx_client_project_sales_project_date
        ON client_project_sales_metrics(project_id, period_date DESC, id DESC);

        CREATE TABLE IF NOT EXISTS client_project_runs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            project_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            output_json_path TEXT NOT NULL DEFAULT '',
            assets_count INTEGER NOT NULL DEFAULT 0,
            active_assets_count INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            FOREIGN KEY(project_id) REFERENCES client_projects(id),
            FOREIGN KEY(user_id) REFERENCES client_users(id)
        );

        CREATE INDEX IF NOT EXISTS idx_client_project_runs_project
        ON client_project_runs(project_id, id DESC);

        CREATE INDEX IF NOT EXISTS idx_client_project_runs_user
        ON client_project_runs(user_id, id DESC);

        CREATE TABLE IF NOT EXISTS client_subscriptions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL UNIQUE,
            plan TEXT NOT NULL CHECK (plan IN ('starter', 'pro', 'agency')),
            status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'paused', 'cancelled')),
            project_limit INTEGER NOT NULL,
            monthly_generation_limit INTEGER NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            FOREIGN KEY(user_id) REFERENCES client_users(id)
        );

        CREATE INDEX IF NOT EXISTS idx_client_subscriptions_plan_status
        ON client_subscriptions(plan, status);
        """
        with self._connect() as conn:
            conn.executescript(schema)
            self._migrate_schema(conn)

    @staticmethod
    def _column_exists(conn: sqlite3.Connection, table: str, column: str) -> bool:
        rows = conn.execute(f"PRAGMA table_info({table})").fetchall()
        return any(str(row["name"]) == column for row in rows)

    def _migrate_schema(self, conn: sqlite3.Connection) -> None:
        if not self._column_exists(conn, "client_projects", "user_id"):
            conn.execute("ALTER TABLE client_projects ADD COLUMN user_id INTEGER NOT NULL DEFAULT 0")
        # Backfill owner role memberships for legacy projects.
        conn.execute(
            """
            INSERT OR IGNORE INTO client_project_members (project_id, user_id, role, created_at)
            SELECT id, user_id, 'owner', created_at
            FROM client_projects
            """
        )

    def create_user(self, *, email: str, password: str) -> tuple[bool, str, int | None]:
        normalized_email = _normalize_email(email)
        if "@" not in normalized_email or "." not in normalized_email:
            return False, "Provide a valid email address.", None
        if len(password) < 8:
            return False, "Password must be at least 8 characters.", None

        now = _iso(_utc_now())
        password_hash = hash_password(password)
        try:
            with self._connect() as conn:
                cursor = conn.execute(
                    """
                    INSERT INTO client_users (email, password_hash, created_at, updated_at)
                    VALUES (?, ?, ?, ?)
                    """,
                    (normalized_email, password_hash, now, now),
                )
                user_id = int(cursor.lastrowid)
                starter = PLAN_CATALOG["starter"]
                conn.execute(
                    """
                    INSERT OR IGNORE INTO client_subscriptions (
                        user_id, plan, status, project_limit, monthly_generation_limit, created_at, updated_at
                    ) VALUES (?, 'starter', 'active', ?, ?, ?, ?)
                    """,
                    (
                        user_id,
                        int(starter["project_limit"]),
                        int(starter["monthly_generation_limit"]),
                        now,
                        now,
                    ),
                )
            return True, "Account created.", user_id
        except sqlite3.IntegrityError:
            return False, "This email is already registered.", None

    def authenticate_user(self, *, email: str, password: str) -> dict[str, Any] | None:
        normalized_email = _normalize_email(email)
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM client_users WHERE email=?",
                (normalized_email,),
            ).fetchone()
        if row is None:
            return None
        if not verify_password(password, str(row["password_hash"])):
            return None
        return {
            "id": int(row["id"]),
            "email": str(row["email"]),
            "created_at": str(row["created_at"]),
            "updated_at": str(row["updated_at"]),
        }

    def create_session(self, *, user_id: int, ttl_days: int = 30) -> str:
        now = _utc_now()
        expires_at = now + dt.timedelta(days=max(1, ttl_days))
        token = secrets.token_urlsafe(32)
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO client_sessions (user_id, session_token, created_at, expires_at, last_seen_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (user_id, token, _iso(now), _iso(expires_at), _iso(now)),
            )
        return token

    def invalidate_session(self, session_token: str) -> None:
        if not session_token:
            return
        with self._connect() as conn:
            conn.execute(
                "DELETE FROM client_sessions WHERE session_token=?",
                (session_token,),
            )

    def get_user_by_session(self, session_token: str) -> dict[str, Any] | None:
        if not session_token:
            return None
        now = _iso(_utc_now())
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT u.id AS user_id, u.email
                FROM client_sessions s
                JOIN client_users u ON u.id = s.user_id
                WHERE s.session_token=? AND s.expires_at > ?
                """,
                (session_token, now),
            ).fetchone()
            if row is None:
                return None
            conn.execute(
                "UPDATE client_sessions SET last_seen_at=? WHERE session_token=?",
                (now, session_token),
            )
        return {"id": int(row["user_id"]), "email": str(row["email"])}

    def create_project(
        self,
        *,
        user_id: int,
        name: str,
        niche: str,
        lead_offer: str,
    ) -> tuple[bool, str, int | None]:
        clean_name = name.strip()
        if len(clean_name) < 2:
            return False, "Project name must be at least 2 characters.", None
        allowed, reason, _subscription = self.can_create_project(user_id=user_id)
        if not allowed:
            return False, reason or "Project limit reached.", None

        now = _iso(_utc_now())
        with self._connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO client_projects (user_id, name, niche, lead_offer, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (user_id, clean_name, niche.strip(), lead_offer.strip(), now, now),
            )
            project_id = int(cursor.lastrowid)
            conn.execute(
                """
                INSERT OR IGNORE INTO client_project_members (project_id, user_id, role, created_at)
                VALUES (?, ?, 'owner', ?)
                """,
                (project_id, user_id, now),
            )
        return True, "Project created.", project_id

    def get_user_by_email(self, *, email: str) -> dict[str, Any] | None:
        normalized_email = _normalize_email(email)
        with self._connect() as conn:
            row = conn.execute(
                "SELECT id, email, created_at, updated_at FROM client_users WHERE email=?",
                (normalized_email,),
            ).fetchone()
        if row is None:
            return None
        return {
            "id": int(row["id"]),
            "email": str(row["email"]),
            "created_at": str(row["created_at"]),
            "updated_at": str(row["updated_at"]),
        }

    def list_accessible_projects(self, *, user_id: int, limit: int = 30) -> list[dict[str, Any]]:
        if limit < 1:
            return []
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT
                    p.id,
                    p.user_id,
                    p.name,
                    p.niche,
                    p.lead_offer,
                    p.created_at,
                    p.updated_at,
                    COALESCE(m.role, CASE WHEN p.user_id=? THEN 'owner' END) AS my_role
                FROM client_projects p
                LEFT JOIN client_project_members m
                    ON m.project_id = p.id AND m.user_id = ?
                WHERE m.user_id IS NOT NULL OR p.user_id = ?
                ORDER BY p.id DESC
                LIMIT ?
                """,
                (user_id, user_id, user_id, limit),
            ).fetchall()
        return [
            {
                "id": int(row["id"]),
                "owner_user_id": int(row["user_id"]),
                "name": str(row["name"]),
                "niche": str(row["niche"]),
                "lead_offer": str(row["lead_offer"]),
                "created_at": str(row["created_at"]),
                "updated_at": str(row["updated_at"]),
                "my_role": str(row["my_role"] or "read_only"),
            }
            for row in rows
        ]

    def list_projects(self, *, user_id: int, limit: int = 30) -> list[dict[str, Any]]:
        # Backward-compatible alias kept for earlier webapp code.
        return self.list_accessible_projects(user_id=user_id, limit=limit)

    def _ensure_default_subscription(self, *, conn: sqlite3.Connection, user_id: int) -> None:
        now = _iso(_utc_now())
        starter = PLAN_CATALOG["starter"]
        conn.execute(
            """
            INSERT OR IGNORE INTO client_subscriptions (
                user_id, plan, status, project_limit, monthly_generation_limit, created_at, updated_at
            ) VALUES (?, 'starter', 'active', ?, ?, ?, ?)
            """,
            (
                user_id,
                int(starter["project_limit"]),
                int(starter["monthly_generation_limit"]),
                now,
                now,
            ),
        )

    @staticmethod
    def _month_range_utc(now: dt.datetime | None = None) -> tuple[str, str]:
        value = now or _utc_now()
        start = value.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        if start.month == 12:
            end = start.replace(year=start.year + 1, month=1)
        else:
            end = start.replace(month=start.month + 1)
        return _iso(start), _iso(end)

    def get_subscription(self, *, user_id: int) -> dict[str, Any]:
        month_start, month_end = self._month_range_utc()
        with self._connect() as conn:
            self._ensure_default_subscription(conn=conn, user_id=user_id)
            row = conn.execute(
                """
                SELECT user_id, plan, status, project_limit, monthly_generation_limit, created_at, updated_at
                FROM client_subscriptions
                WHERE user_id=?
                LIMIT 1
                """,
                (user_id,),
            ).fetchone()
            runs_row = conn.execute(
                """
                SELECT COUNT(*) AS cnt
                FROM client_project_runs
                WHERE user_id=? AND created_at >= ? AND created_at < ?
                """,
                (user_id, month_start, month_end),
            ).fetchone()
        generation_used = int(runs_row["cnt"]) if runs_row is not None else 0
        monthly_generation_limit = int(row["monthly_generation_limit"]) if row is not None else 0
        return {
            "user_id": user_id,
            "plan": str(row["plan"]) if row is not None else "starter",
            "status": str(row["status"]) if row is not None else "active",
            "project_limit": int(row["project_limit"]) if row is not None else 0,
            "monthly_generation_limit": monthly_generation_limit,
            "generation_used_this_month": generation_used,
            "generation_remaining_this_month": max(0, monthly_generation_limit - generation_used),
            "month_start": month_start,
            "month_end": month_end,
            "created_at": str(row["created_at"]) if row is not None else "",
            "updated_at": str(row["updated_at"]) if row is not None else "",
        }

    def set_subscription_plan(self, *, user_id: int, plan: str) -> tuple[bool, str]:
        normalized_plan = plan.strip().lower()
        if normalized_plan not in PLAN_CATALOG:
            supported = ", ".join(sorted(PLAN_CATALOG))
            return False, f"Unsupported plan '{plan}'. Supported: {supported}"
        config = PLAN_CATALOG[normalized_plan]
        now = _iso(_utc_now())
        with self._connect() as conn:
            self._ensure_default_subscription(conn=conn, user_id=user_id)
            conn.execute(
                """
                UPDATE client_subscriptions
                SET plan=?, status='active', project_limit=?, monthly_generation_limit=?, updated_at=?
                WHERE user_id=?
                """,
                (
                    normalized_plan,
                    int(config["project_limit"]),
                    int(config["monthly_generation_limit"]),
                    now,
                    user_id,
                ),
            )
        return True, f"Plan updated to '{normalized_plan}'."

    def can_create_project(self, *, user_id: int) -> tuple[bool, str | None, dict[str, Any]]:
        subscription = self.get_subscription(user_id=user_id)
        if subscription["status"] != "active":
            return False, "Subscription is not active.", subscription
        with self._connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS cnt FROM client_projects WHERE user_id=?",
                (user_id,),
            ).fetchone()
        owned_project_count = int(row["cnt"]) if row is not None else 0
        limit = int(subscription["project_limit"])
        if owned_project_count >= limit:
            return (
                False,
                f"Project limit reached ({owned_project_count}/{limit}). Upgrade plan to add more projects.",
                {**subscription, "owned_project_count": owned_project_count},
            )
        return True, None, {**subscription, "owned_project_count": owned_project_count}

    def can_run_generation(self, *, user_id: int) -> tuple[bool, str | None, dict[str, Any]]:
        subscription = self.get_subscription(user_id=user_id)
        if subscription["status"] != "active":
            return False, "Subscription is not active.", subscription
        used = int(subscription["generation_used_this_month"])
        limit = int(subscription["monthly_generation_limit"])
        if used >= limit:
            return (
                False,
                f"Monthly generation limit reached ({used}/{limit}). Upgrade plan to continue.",
                subscription,
            )
        return True, None, subscription

    def get_project_for_user(
        self,
        *,
        user_id: int,
        project_id: int,
    ) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT
                    p.id,
                    p.user_id,
                    p.name,
                    p.niche,
                    p.lead_offer,
                    p.created_at,
                    p.updated_at,
                    COALESCE(m.role, CASE WHEN p.user_id=? THEN 'owner' END) AS my_role
                FROM client_projects p
                LEFT JOIN client_project_members m
                    ON m.project_id = p.id AND m.user_id = ?
                WHERE p.id = ? AND (m.user_id IS NOT NULL OR p.user_id = ?)
                LIMIT 1
                """,
                (user_id, user_id, project_id, user_id),
            ).fetchone()
        if row is None:
            return None
        return {
            "id": int(row["id"]),
            "owner_user_id": int(row["user_id"]),
            "name": str(row["name"]),
            "niche": str(row["niche"]),
            "lead_offer": str(row["lead_offer"]),
            "created_at": str(row["created_at"]),
            "updated_at": str(row["updated_at"]),
            "my_role": str(row["my_role"] or "read_only"),
        }

    def list_project_members(self, *, project_id: int) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT m.user_id, u.email, m.role, m.created_at
                FROM client_project_members m
                JOIN client_users u ON u.id = m.user_id
                WHERE m.project_id=?
                ORDER BY
                    CASE m.role
                        WHEN 'owner' THEN 0
                        WHEN 'manager' THEN 1
                        ELSE 2
                    END,
                    m.id ASC
                """,
                (project_id,),
            ).fetchall()
        return [
            {
                "user_id": int(row["user_id"]),
                "email": str(row["email"]),
                "role": str(row["role"]),
                "created_at": str(row["created_at"]),
            }
            for row in rows
        ]

    def upsert_project_member(
        self,
        *,
        owner_user_id: int,
        project_id: int,
        member_email: str,
        role: str,
    ) -> tuple[bool, str]:
        project = self.get_project_for_user(user_id=owner_user_id, project_id=project_id)
        if project is None:
            return False, "Project is not accessible."
        if project["my_role"] != "owner":
            return False, "Only owner can manage roles."

        try:
            normalized_role = normalize_project_role(role)
        except ValueError as exc:
            return False, str(exc)

        member = self.get_user_by_email(email=member_email)
        if member is None:
            return False, "User with this email is not registered."

        member_user_id = int(member["id"])
        if member_user_id == owner_user_id and normalized_role != "owner":
            return False, "Owner role cannot be downgraded from this form."
        if normalized_role == "owner" and member_user_id != owner_user_id:
            return False, "Owner transfer is not supported yet."

        now = _iso(_utc_now())
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO client_project_members (project_id, user_id, role, created_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(project_id, user_id)
                DO UPDATE SET role=excluded.role
                """,
                (project_id, member_user_id, normalized_role, now),
            )
        return True, f"Member {member['email']} now has role '{normalized_role}'."

    def record_sales_metrics(
        self,
        *,
        project_id: int,
        period_date: str,
        impressions: int,
        clicks: int,
        leads: int,
        sales: int,
        revenue: float,
        ad_cost: float,
        notes: str = "",
    ) -> tuple[bool, str, int | None]:
        clean_date = period_date.strip()
        if not clean_date:
            clean_date = _utc_now().date().isoformat()
        try:
            dt.date.fromisoformat(clean_date)
        except ValueError:
            return False, "Date must be in YYYY-MM-DD format.", None

        values_int = [impressions, clicks, leads, sales]
        if any(value < 0 for value in values_int):
            return False, "Metrics cannot be negative.", None
        if revenue < 0 or ad_cost < 0:
            return False, "Revenue and cost cannot be negative.", None

        now = _iso(_utc_now())
        with self._connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO client_project_sales_metrics (
                    project_id, period_date, impressions, clicks, leads, sales,
                    revenue, ad_cost, notes, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    project_id,
                    clean_date,
                    impressions,
                    clicks,
                    leads,
                    sales,
                    revenue,
                    ad_cost,
                    notes.strip(),
                    now,
                ),
            )
        return True, "Sales metric saved.", int(cursor.lastrowid)

    def list_sales_metrics(
        self,
        *,
        project_id: int,
        limit: int = 30,
    ) -> list[dict[str, Any]]:
        if limit < 1:
            return []
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT *
                FROM client_project_sales_metrics
                WHERE project_id=?
                ORDER BY period_date DESC, id DESC
                LIMIT ?
                """,
                (project_id, limit),
            ).fetchall()
        return [
            {
                "id": int(row["id"]),
                "project_id": int(row["project_id"]),
                "period_date": str(row["period_date"]),
                "impressions": int(row["impressions"]),
                "clicks": int(row["clicks"]),
                "leads": int(row["leads"]),
                "sales": int(row["sales"]),
                "revenue": float(row["revenue"]),
                "ad_cost": float(row["ad_cost"]),
                "notes": str(row["notes"]),
                "created_at": str(row["created_at"]),
            }
            for row in rows
        ]

    @staticmethod
    def _summary_from_totals(
        *,
        impressions: float,
        clicks: float,
        leads: float,
        sales: float,
        revenue: float,
        ad_cost: float,
    ) -> dict[str, float]:
        ctr = (clicks / impressions) if impressions > 0 else 0.0
        click_to_lead = (leads / clicks) if clicks > 0 else 0.0
        lead_to_sale = (sales / leads) if leads > 0 else 0.0
        cpl = (ad_cost / leads) if leads > 0 else 0.0
        cpa = (ad_cost / sales) if sales > 0 else 0.0
        roas = (revenue / ad_cost) if ad_cost > 0 else 0.0
        profit = revenue - ad_cost
        roi_percent = ((profit / ad_cost) * 100) if ad_cost > 0 else 0.0
        return {
            "impressions": int(impressions),
            "clicks": int(clicks),
            "leads": int(leads),
            "sales": int(sales),
            "revenue": round(revenue, 2),
            "ad_cost": round(ad_cost, 2),
            "profit": round(profit, 2),
            "ctr": round(ctr, 4),
            "click_to_lead": round(click_to_lead, 4),
            "lead_to_sale": round(lead_to_sale, 4),
            "cpl": round(cpl, 2),
            "cpa": round(cpa, 2),
            "roas": round(roas, 4),
            "roi_percent": round(roi_percent, 2),
        }

    def project_sales_summary(self, *, project_id: int) -> dict[str, float]:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT
                    COALESCE(SUM(impressions), 0) AS impressions,
                    COALESCE(SUM(clicks), 0) AS clicks,
                    COALESCE(SUM(leads), 0) AS leads,
                    COALESCE(SUM(sales), 0) AS sales,
                    COALESCE(SUM(revenue), 0.0) AS revenue,
                    COALESCE(SUM(ad_cost), 0.0) AS ad_cost
                FROM client_project_sales_metrics
                WHERE project_id=?
                """,
                (project_id,),
            ).fetchone()
        return self._summary_from_totals(
            impressions=float(row["impressions"]) if row else 0.0,
            clicks=float(row["clicks"]) if row else 0.0,
            leads=float(row["leads"]) if row else 0.0,
            sales=float(row["sales"]) if row else 0.0,
            revenue=float(row["revenue"]) if row else 0.0,
            ad_cost=float(row["ad_cost"]) if row else 0.0,
        )

    def record_project_run(
        self,
        *,
        project_id: int,
        user_id: int,
        output_json_path: str,
        assets_count: int,
        active_assets_count: int,
    ) -> int:
        now = _iso(_utc_now())
        with self._connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO client_project_runs (
                    project_id, user_id, output_json_path, assets_count, active_assets_count, created_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    project_id,
                    user_id,
                    output_json_path.strip(),
                    max(0, int(assets_count)),
                    max(0, int(active_assets_count)),
                    now,
                ),
            )
        return int(cursor.lastrowid)

    def list_project_runs(self, *, project_id: int, limit: int = 20) -> list[dict[str, Any]]:
        if limit < 1:
            return []
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, project_id, user_id, output_json_path, assets_count, active_assets_count, created_at
                FROM client_project_runs
                WHERE project_id=?
                ORDER BY id DESC
                LIMIT ?
                """,
                (project_id, limit),
            ).fetchall()
        return [
            {
                "id": int(row["id"]),
                "project_id": int(row["project_id"]),
                "user_id": int(row["user_id"]),
                "output_json_path": str(row["output_json_path"]),
                "assets_count": int(row["assets_count"]),
                "active_assets_count": int(row["active_assets_count"]),
                "created_at": str(row["created_at"]),
            }
            for row in rows
        ]

    @staticmethod
    def _count_rows_for_projects(
        *,
        conn: sqlite3.Connection,
        table_name: str,
        project_ids: list[int],
    ) -> int:
        if not project_ids:
            return 0
        placeholders = ",".join("?" for _ in project_ids)
        row = conn.execute(
            f"SELECT COUNT(*) AS cnt FROM {table_name} WHERE project_id IN ({placeholders})",
            tuple(project_ids),
        ).fetchone()
        return int(row["cnt"]) if row is not None else 0

    def onboarding_status(self, *, user_id: int) -> dict[str, Any]:
        projects = self.list_accessible_projects(user_id=user_id, limit=1000)
        project_ids = [int(project["id"]) for project in projects]
        first_project_id = int(project_ids[0]) if project_ids else None

        with self._connect() as conn:
            runs_count = self._count_rows_for_projects(
                conn=conn,
                table_name="client_project_runs",
                project_ids=project_ids,
            )
            sales_entries_count = self._count_rows_for_projects(
                conn=conn,
                table_name="client_project_sales_metrics",
                project_ids=project_ids,
            )

        step_create_project_done = len(project_ids) > 0
        step_first_generation_done = runs_count > 0
        step_first_sales_done = sales_entries_count > 0
        completed_steps = sum(
            int(value)
            for value in (
                step_create_project_done,
                step_first_generation_done,
                step_first_sales_done,
            )
        )
        progress_percent = int(round((completed_steps / 3) * 100))

        steps = [
            {
                "id": "create_project",
                "title": "Create your first project",
                "done": step_create_project_done,
                "action_path": "/app/onboarding",
            },
            {
                "id": "first_generation",
                "title": "Run first generation from project workspace",
                "done": step_first_generation_done,
                "action_path": (
                    f"/app/projects/{first_project_id}#run-generation"
                    if first_project_id is not None
                    else "/app/onboarding"
                ),
            },
            {
                "id": "first_sales",
                "title": "Add first sales metrics",
                "done": step_first_sales_done,
                "action_path": (
                    f"/app/projects/{first_project_id}#sales-input"
                    if first_project_id is not None
                    else "/app/onboarding"
                ),
            },
        ]

        next_step = next((step for step in steps if not step["done"]), None)
        return {
            "progress_percent": progress_percent,
            "completed_steps": completed_steps,
            "total_steps": len(steps),
            "steps": steps,
            "first_project_id": first_project_id,
            "project_count": len(project_ids),
            "runs_count": runs_count,
            "sales_entries_count": sales_entries_count,
            "is_completed": completed_steps == len(steps),
            "next_step": next_step,
        }

    def portfolio_sales_summary(self, *, user_id: int) -> dict[str, float]:
        projects = self.list_accessible_projects(user_id=user_id, limit=1000)
        project_ids = [project["id"] for project in projects]
        if not project_ids:
            summary = self._summary_from_totals(
                impressions=0.0,
                clicks=0.0,
                leads=0.0,
                sales=0.0,
                revenue=0.0,
                ad_cost=0.0,
            )
            summary["projects_count"] = 0
            return summary

        placeholders = ",".join("?" for _ in project_ids)
        query = (
            "SELECT "
            "COALESCE(SUM(impressions), 0) AS impressions, "
            "COALESCE(SUM(clicks), 0) AS clicks, "
            "COALESCE(SUM(leads), 0) AS leads, "
            "COALESCE(SUM(sales), 0) AS sales, "
            "COALESCE(SUM(revenue), 0.0) AS revenue, "
            "COALESCE(SUM(ad_cost), 0.0) AS ad_cost "
            f"FROM client_project_sales_metrics WHERE project_id IN ({placeholders})"
        )
        with self._connect() as conn:
            row = conn.execute(query, tuple(project_ids)).fetchone()
        summary = self._summary_from_totals(
            impressions=float(row["impressions"]) if row else 0.0,
            clicks=float(row["clicks"]) if row else 0.0,
            leads=float(row["leads"]) if row else 0.0,
            sales=float(row["sales"]) if row else 0.0,
            revenue=float(row["revenue"]) if row else 0.0,
            ad_cost=float(row["ad_cost"]) if row else 0.0,
        )
        summary["projects_count"] = len(project_ids)
        return summary
