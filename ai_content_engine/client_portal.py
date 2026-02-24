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
        """
        with self._connect() as conn:
            conn.executescript(schema)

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
            return True, "Account created.", int(cursor.lastrowid)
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

        now = _iso(_utc_now())
        with self._connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO client_projects (user_id, name, niche, lead_offer, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (user_id, clean_name, niche.strip(), lead_offer.strip(), now, now),
            )
        return True, "Project created.", int(cursor.lastrowid)

    def list_projects(self, *, user_id: int, limit: int = 30) -> list[dict[str, Any]]:
        if limit < 1:
            return []
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, name, niche, lead_offer, created_at, updated_at
                FROM client_projects
                WHERE user_id=?
                ORDER BY id DESC
                LIMIT ?
                """,
                (user_id, limit),
            ).fetchall()
        return [
            {
                "id": int(row["id"]),
                "name": str(row["name"]),
                "niche": str(row["niche"]),
                "lead_offer": str(row["lead_offer"]),
                "created_at": str(row["created_at"]),
                "updated_at": str(row["updated_at"]),
            }
            for row in rows
        ]
