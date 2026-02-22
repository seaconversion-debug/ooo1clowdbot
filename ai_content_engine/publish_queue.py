from __future__ import annotations

import datetime as dt
import hashlib
import json
import logging
import re
import sqlite3
import time
from dataclasses import asdict, dataclass
from itertools import islice
from pathlib import Path
from typing import Any, Iterable, Iterator

from .models import ContentAsset
from .social_orchestration import normalize_platform


def _utc_now() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


def _iso(value: dt.datetime) -> str:
    return value.isoformat(timespec="seconds")


RECOVERABLE_ROOT_CAUSES = {
    "transient_network",
    "rate_limit",
    "provider_unavailable",
    "temporary_failure",
}


def classify_root_cause(error: str) -> tuple[str, str, bool]:
    lowered = (error or "").lower()
    if "no connector configured" in lowered:
        return (
            "connector_missing",
            "Configure webhook connector or provider mapping for this platform.",
            False,
        )
    if any(token in lowered for token in ("unauthorized", "forbidden", "401", "403")):
        return ("auth_error", "Rotate credentials and verify webhook authentication.", False)
    if "429" in lowered or "rate limit" in lowered or "too many requests" in lowered:
        return ("rate_limit", "Reduce throughput and retry with larger backoff.", True)
    if re.search(r"\b5\d\d\b", lowered):
        return ("provider_unavailable", "Provider is unstable, retry later.", True)
    if any(
        token in lowered
        for token in (
            "timed out",
            "timeout",
            "temporary failure",
            "connection reset",
            "connection aborted",
            "name or service not known",
            "dns",
            "unreachable",
        )
    ):
        return ("transient_network", "Retry after delay; monitor network reliability.", True)
    if any(token in lowered for token in ("invalid", "validation", "bad request", "payload", "400")):
        return ("payload_validation", "Fix payload schema/mapping before requeue.", False)
    return ("unknown", "Manual inspection required before replay.", False)


@dataclass(slots=True)
class QueueJob:
    id: int
    platform: str
    payload: dict[str, Any]
    status: str
    attempts: int
    max_attempts: int
    next_attempt_at: str
    created_at: str
    updated_at: str
    last_error: str | None
    external_id: str | None
    idempotency_key: str


@dataclass(slots=True)
class EnqueueReport:
    created: int
    duplicate: int

    @property
    def total(self) -> int:
        return self.created + self.duplicate


@dataclass(slots=True)
class DeadLetterJob:
    id: int
    original_job_id: int
    platform: str
    payload: dict[str, Any]
    attempts: int
    max_attempts: int
    last_error: str
    failed_at: str
    idempotency_key: str
    root_cause: str
    recommended_action: str
    is_recoverable: bool


class PublishQueue:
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
        CREATE TABLE IF NOT EXISTS publish_jobs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            platform TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            idempotency_key TEXT NOT NULL,
            status TEXT NOT NULL CHECK (status IN ('queued', 'processing', 'retry', 'success', 'failed')),
            attempts INTEGER NOT NULL DEFAULT 0,
            max_attempts INTEGER NOT NULL DEFAULT 5,
            next_attempt_at TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            last_error TEXT,
            external_id TEXT
        );

        CREATE INDEX IF NOT EXISTS idx_publish_jobs_status_next_attempt
        ON publish_jobs(status, next_attempt_at);

        CREATE TABLE IF NOT EXISTS dead_letter_jobs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            original_job_id INTEGER NOT NULL UNIQUE,
            platform TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            attempts INTEGER NOT NULL,
            max_attempts INTEGER NOT NULL,
            last_error TEXT NOT NULL,
            failed_at TEXT NOT NULL,
            idempotency_key TEXT NOT NULL,
            root_cause TEXT NOT NULL DEFAULT 'unknown',
            recommended_action TEXT NOT NULL DEFAULT '',
            is_recoverable INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_dead_letter_platform_failed_at
        ON dead_letter_jobs(platform, failed_at);
        """
        with self._connect() as conn:
            conn.executescript(schema)
            self._migrate_schema(conn)
            conn.execute(
                """
                CREATE UNIQUE INDEX IF NOT EXISTS idx_publish_jobs_idempotency_key
                ON publish_jobs(idempotency_key)
                """
            )

    @staticmethod
    def _column_exists(conn: sqlite3.Connection, table: str, column: str) -> bool:
        rows = conn.execute(f"PRAGMA table_info({table})").fetchall()
        return any(str(row["name"]) == column for row in rows)

    def _migrate_schema(self, conn: sqlite3.Connection) -> None:
        if not self._column_exists(conn, "publish_jobs", "idempotency_key"):
            conn.execute("ALTER TABLE publish_jobs ADD COLUMN idempotency_key TEXT")
            rows = conn.execute("SELECT id FROM publish_jobs WHERE idempotency_key IS NULL").fetchall()
            for row in rows:
                conn.execute(
                    "UPDATE publish_jobs SET idempotency_key=? WHERE id=?",
                    (f"legacy-{row['id']}", row["id"]),
                )
        if not self._column_exists(conn, "dead_letter_jobs", "root_cause"):
            conn.execute(
                "ALTER TABLE dead_letter_jobs ADD COLUMN root_cause TEXT NOT NULL DEFAULT 'unknown'"
            )
        if not self._column_exists(conn, "dead_letter_jobs", "recommended_action"):
            conn.execute(
                "ALTER TABLE dead_letter_jobs ADD COLUMN recommended_action TEXT NOT NULL DEFAULT ''"
            )
        if not self._column_exists(conn, "dead_letter_jobs", "is_recoverable"):
            conn.execute(
                "ALTER TABLE dead_letter_jobs ADD COLUMN is_recoverable INTEGER NOT NULL DEFAULT 0"
            )

    @staticmethod
    def _serialize_asset_payload(asset: ContentAsset, target_platform: str) -> dict[str, Any]:
        return {
            "target_platform": target_platform,
            "asset": asdict(asset),
            "text": f"{asset.hook}\n\n{asset.body}\n\n{asset.cta}",
            "source_platform": asset.platform,
            "asset_id": asset.id,
        }

    @staticmethod
    def _compute_idempotency_key(platform: str, payload: dict[str, Any]) -> str:
        canonical = json.dumps(payload, sort_keys=True, ensure_ascii=False)
        digest = hashlib.sha256(f"{platform}|{canonical}".encode("utf-8")).hexdigest()
        return digest

    def enqueue_job(
        self,
        *,
        platform: str,
        payload: dict[str, Any],
        max_attempts: int = 5,
        idempotency_key: str | None = None,
    ) -> int | None:
        if max_attempts < 1:
            raise ValueError("max_attempts must be at least 1")

        normalized_platform = normalize_platform(platform)
        key = idempotency_key or self._compute_idempotency_key(normalized_platform, payload)
        now = _iso(_utc_now())
        payload_json = json.dumps(payload, ensure_ascii=False)
        with self._connect() as conn:
            cursor = conn.execute(
                """
                INSERT OR IGNORE INTO publish_jobs (
                    platform, payload_json, idempotency_key, status, attempts, max_attempts,
                    next_attempt_at, created_at, updated_at
                ) VALUES (?, ?, ?, 'queued', 0, ?, ?, ?, ?)
                """,
                (normalized_platform, payload_json, key, max_attempts, now, now, now),
            )
            if cursor.rowcount == 0:
                return None
            return int(cursor.lastrowid)

    def enqueue_assets_report(
        self,
        *,
        assets: list[ContentAsset],
        target_platforms: list[str],
        max_attempts: int = 5,
    ) -> EnqueueReport:
        normalized_targets = {normalize_platform(platform) for platform in target_platforms}
        if not normalized_targets:
            return EnqueueReport(created=0, duplicate=0)

        created = 0
        duplicate = 0
        for asset in assets:
            if asset.platform not in normalized_targets:
                continue
            payload = self._serialize_asset_payload(asset, target_platform=asset.platform)
            inserted_id = self.enqueue_job(
                platform=asset.platform,
                payload=payload,
                max_attempts=max_attempts,
            )
            if inserted_id is None:
                duplicate += 1
            else:
                created += 1
        return EnqueueReport(created=created, duplicate=duplicate)

    def enqueue_assets(
        self,
        *,
        assets: list[ContentAsset],
        target_platforms: list[str],
        max_attempts: int = 5,
    ) -> int:
        return self.enqueue_assets_report(
            assets=assets,
            target_platforms=target_platforms,
            max_attempts=max_attempts,
        ).created

    @staticmethod
    def _row_to_job(row: sqlite3.Row) -> QueueJob:
        return QueueJob(
            id=int(row["id"]),
            platform=str(row["platform"]),
            payload=json.loads(row["payload_json"]),
            status=str(row["status"]),
            attempts=int(row["attempts"]),
            max_attempts=int(row["max_attempts"]),
            next_attempt_at=str(row["next_attempt_at"]),
            created_at=str(row["created_at"]),
            updated_at=str(row["updated_at"]),
            last_error=row["last_error"],
            external_id=row["external_id"],
            idempotency_key=str(row["idempotency_key"]),
        )

    def claim_due_jobs(self, limit: int = 20) -> list[QueueJob]:
        if limit < 1:
            return []
        now = _iso(_utc_now())
        claimed: list[QueueJob] = []

        with self._connect() as conn:
            due_rows = conn.execute(
                """
                SELECT * FROM publish_jobs
                WHERE status IN ('queued', 'retry') AND next_attempt_at <= ?
                ORDER BY id ASC
                LIMIT ?
                """,
                (now, limit),
            ).fetchall()

            for row in due_rows:
                cursor = conn.execute(
                    """
                    UPDATE publish_jobs
                    SET status='processing', attempts=attempts + 1, updated_at=?
                    WHERE id=? AND status IN ('queued', 'retry')
                    """,
                    (now, row["id"]),
                )
                if cursor.rowcount != 1:
                    continue
                refreshed = conn.execute(
                    "SELECT * FROM publish_jobs WHERE id=?",
                    (row["id"],),
                ).fetchone()
                if refreshed is not None:
                    claimed.append(self._row_to_job(refreshed))
        return claimed

    def mark_success(self, job_id: int, external_id: str | None = None) -> None:
        now = _iso(_utc_now())
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE publish_jobs
                SET status='success', updated_at=?, external_id=?, last_error=NULL
                WHERE id=?
                """,
                (now, external_id, job_id),
            )

    def mark_retry_or_failed(self, job: QueueJob, error: str, retry_delay_seconds: int) -> str:
        now = _utc_now()
        status = "retry"
        next_attempt_at = now + dt.timedelta(seconds=max(0, retry_delay_seconds))
        if job.attempts >= job.max_attempts:
            status = "failed"
            next_attempt_at = now

        with self._connect() as conn:
            conn.execute(
                """
                UPDATE publish_jobs
                SET status=?, updated_at=?, next_attempt_at=?, last_error=?
                WHERE id=?
                """,
                (
                    status,
                    _iso(now),
                    _iso(next_attempt_at),
                    error[:1500],
                    job.id,
                ),
            )
        if status == "failed":
            self._move_to_dead_letter(job, error=error)
        return status

    def stats(self) -> dict[str, int]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT status, COUNT(*) AS cnt FROM publish_jobs GROUP BY status"
            ).fetchall()
        stats = {status: 0 for status in ("queued", "processing", "retry", "success", "failed")}
        for row in rows:
            stats[str(row["status"])] = int(row["cnt"])
        stats["total"] = sum(stats.values())
        stats["dead_letter"] = self.dead_letter_count()
        return stats

    def dead_letter_count(self) -> int:
        with self._connect() as conn:
            row = conn.execute("SELECT COUNT(*) AS cnt FROM dead_letter_jobs").fetchone()
        return int(row["cnt"]) if row is not None else 0

    def _move_to_dead_letter(self, job: QueueJob, error: str) -> None:
        now = _iso(_utc_now())
        root_cause, recommended_action, is_recoverable = classify_root_cause(error)
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR IGNORE INTO dead_letter_jobs (
                    original_job_id, platform, payload_json, attempts, max_attempts,
                    last_error, failed_at, idempotency_key, root_cause, recommended_action,
                    is_recoverable, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    job.id,
                    job.platform,
                    json.dumps(job.payload, ensure_ascii=False),
                    job.attempts,
                    job.max_attempts,
                    error[:1500],
                    now,
                    job.idempotency_key,
                    root_cause,
                    recommended_action[:500],
                    1 if is_recoverable else 0,
                    now,
                ),
            )

    def list_dead_letters(
        self,
        limit: int = 100,
        root_cause: str = "",
        only_recoverable: bool = False,
    ) -> list[DeadLetterJob]:
        if limit < 1:
            return []
        query = "SELECT * FROM dead_letter_jobs"
        params: list[Any] = []
        where_parts: list[str] = []
        if root_cause.strip():
            where_parts.append("root_cause=?")
            params.append(root_cause.strip())
        if only_recoverable:
            where_parts.append("is_recoverable=1")
        if where_parts:
            query += " WHERE " + " AND ".join(where_parts)
        query += " ORDER BY id DESC LIMIT ?"
        params.append(limit)

        with self._connect() as conn:
            rows = conn.execute(query, tuple(params)).fetchall()
        return [
            DeadLetterJob(
                id=int(row["id"]),
                original_job_id=int(row["original_job_id"]),
                platform=str(row["platform"]),
                payload=json.loads(row["payload_json"]),
                attempts=int(row["attempts"]),
                max_attempts=int(row["max_attempts"]),
                last_error=str(row["last_error"]),
                failed_at=str(row["failed_at"]),
                idempotency_key=str(row["idempotency_key"]),
                root_cause=str(row["root_cause"]),
                recommended_action=str(row["recommended_action"]),
                is_recoverable=bool(int(row["is_recoverable"])),
            )
            for row in rows
        ]

    def list_jobs(self, limit: int = 100, statuses: list[str] | None = None) -> list[QueueJob]:
        if limit < 1:
            return []

        allowed_statuses = {"queued", "processing", "retry", "success", "failed"}
        query = "SELECT * FROM publish_jobs"
        params: list[Any] = []
        if statuses:
            filtered = [status for status in statuses if status in allowed_statuses]
            if filtered:
                placeholders = ",".join("?" for _ in filtered)
                query += f" WHERE status IN ({placeholders})"
                params.extend(filtered)
        query += " ORDER BY id DESC LIMIT ?"
        params.append(limit)

        with self._connect() as conn:
            rows = conn.execute(query, tuple(params)).fetchall()
        return [self._row_to_job(row) for row in rows]

    def requeue_dead_letter(self, dead_letter_id: int) -> tuple[bool, str]:
        now = _iso(_utc_now())
        with self._connect() as conn:
            dead_letter = conn.execute(
                "SELECT * FROM dead_letter_jobs WHERE id=?",
                (dead_letter_id,),
            ).fetchone()
            if dead_letter is None:
                return False, f"dead_letter_id={dead_letter_id} not found"

            original_job_id = int(dead_letter["original_job_id"])
            existing_job = conn.execute(
                "SELECT * FROM publish_jobs WHERE id=?",
                (original_job_id,),
            ).fetchone()

            if existing_job is not None:
                conn.execute(
                    """
                    UPDATE publish_jobs
                    SET status='queued', attempts=0, next_attempt_at=?, updated_at=?, last_error=NULL
                    WHERE id=?
                    """,
                    (now, now, original_job_id),
                )
                target_job_id = original_job_id
            else:
                payload_json = str(dead_letter["payload_json"])
                platform = str(dead_letter["platform"])
                idempotency_key = str(dead_letter["idempotency_key"])
                max_attempts = int(dead_letter["max_attempts"])

                cursor = conn.execute(
                    """
                    INSERT OR IGNORE INTO publish_jobs (
                        platform, payload_json, idempotency_key, status, attempts, max_attempts,
                        next_attempt_at, created_at, updated_at, last_error, external_id
                    ) VALUES (?, ?, ?, 'queued', 0, ?, ?, ?, ?, NULL, NULL)
                    """,
                    (
                        platform,
                        payload_json,
                        idempotency_key,
                        max_attempts,
                        now,
                        now,
                        now,
                    ),
                )
                if cursor.rowcount == 0:
                    row = conn.execute(
                        "SELECT id FROM publish_jobs WHERE idempotency_key=?",
                        (idempotency_key,),
                    ).fetchone()
                    if row is None:
                        return False, "failed to requeue dead-letter job due to idempotency conflict"
                    target_job_id = int(row["id"])
                    conn.execute(
                        """
                        UPDATE publish_jobs
                        SET status='queued', attempts=0, next_attempt_at=?, updated_at=?, last_error=NULL
                        WHERE id=?
                        """,
                        (now, now, target_job_id),
                    )
                else:
                    target_job_id = int(cursor.lastrowid)

            conn.execute("DELETE FROM dead_letter_jobs WHERE id=?", (dead_letter_id,))
            return True, f"dead_letter_id={dead_letter_id} requeued as job_id={target_job_id}"

    def dead_letter_breakdown(self) -> dict[str, int]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT root_cause, COUNT(*) AS cnt
                FROM dead_letter_jobs
                GROUP BY root_cause
                ORDER BY cnt DESC
                """
            ).fetchall()
        return {str(row["root_cause"]): int(row["cnt"]) for row in rows}

    def requeue_dead_letters_bulk(
        self,
        *,
        limit: int = 50,
        root_cause: str = "",
        only_recoverable: bool = False,
    ) -> dict[str, int]:
        if limit < 1:
            return {"requested": 0, "attempted": 0, "requeued": 0, "failed": 0}

        query = "SELECT id FROM dead_letter_jobs"
        params: list[Any] = []
        where_parts: list[str] = []
        if root_cause.strip():
            where_parts.append("root_cause=?")
            params.append(root_cause.strip())
        if only_recoverable:
            where_parts.append("is_recoverable=1")
        if where_parts:
            query += " WHERE " + " AND ".join(where_parts)
        query += " ORDER BY id ASC LIMIT ?"
        params.append(limit)

        with self._connect() as conn:
            rows = conn.execute(query, tuple(params)).fetchall()
        dead_letter_ids = [int(row["id"]) for row in rows]

        summary = {
            "requested": limit,
            "attempted": len(dead_letter_ids),
            "requeued": 0,
            "failed": 0,
        }
        for dead_letter_id in dead_letter_ids:
            ok, _message = self.requeue_dead_letter(dead_letter_id)
            if ok:
                summary["requeued"] += 1
            else:
                summary["failed"] += 1
        return summary


def compute_retry_delay_seconds(
    *,
    attempt_number: int,
    base_seconds: int = 5,
    max_seconds: int = 300,
) -> int:
    if base_seconds <= 0:
        return 0
    delay = base_seconds * (2 ** max(0, attempt_number - 1))
    if max_seconds >= 0:
        delay = min(delay, max_seconds)
    return int(delay)


def configure_queue_logger(log_path: Path) -> logging.Logger:
    logger = logging.getLogger("ai_content_engine.queue")
    logger.setLevel(logging.INFO)
    logger.propagate = False

    log_path.parent.mkdir(parents=True, exist_ok=True)
    absolute_log_path = str(log_path.resolve())
    has_handler = False
    for handler in logger.handlers:
        if isinstance(handler, logging.FileHandler) and handler.baseFilename == absolute_log_path:
            has_handler = True
            break
    if not has_handler:
        file_handler = logging.FileHandler(absolute_log_path, encoding="utf-8")
        file_handler.setFormatter(
            logging.Formatter("%(asctime)s | %(levelname)s | %(message)s")
        )
        logger.addHandler(file_handler)
    return logger


def _batched(items: Iterable[QueueJob], size: int) -> Iterator[list[QueueJob]]:
    if size < 1:
        size = 1
    iterator = iter(items)
    while True:
        chunk = list(islice(iterator, size))
        if not chunk:
            return
        yield chunk


def process_queue_once(
    *,
    queue: PublishQueue,
    connectors: dict[str, Any],
    dry_run: bool = True,
    limit: int = 20,
    batch_size: int = 20,
    rate_limit_per_second: float = 0.0,
    retry_base_seconds: int = 5,
    retry_max_seconds: int = 300,
    logger: logging.Logger | None = None,
) -> dict[str, int]:
    log = logger or logging.getLogger("ai_content_engine.queue")
    jobs = queue.claim_due_jobs(limit=limit)

    summary = {"claimed": len(jobs), "success": 0, "retry": 0, "failed": 0, "batches": 0}
    min_interval = (1.0 / rate_limit_per_second) if rate_limit_per_second > 0 else 0.0
    next_allowed = time.monotonic()

    for batch in _batched(jobs, batch_size):
        summary["batches"] += 1
        log.info("processing_batch=%s size=%s", summary["batches"], len(batch))
        for job in batch:
            connector = connectors.get(job.platform)
            if connector is None:
                status = queue.mark_retry_or_failed(
                    job,
                    error=f"No connector configured for platform '{job.platform}'",
                    retry_delay_seconds=compute_retry_delay_seconds(
                        attempt_number=job.attempts,
                        base_seconds=retry_base_seconds,
                        max_seconds=retry_max_seconds,
                    ),
                )
                summary[status] += 1
                log.error("job=%s platform=%s status=%s reason=no_connector", job.id, job.platform, status)
                continue

            if min_interval > 0 and not dry_run:
                now = time.monotonic()
                if now < next_allowed:
                    time.sleep(next_allowed - now)
                next_allowed = time.monotonic() + min_interval

            try:
                response = connector.publish(job.payload, dry_run=dry_run)
                external_id = response.get("external_id")
                queue.mark_success(job.id, external_id=external_id)
                summary["success"] += 1
                log.info(
                    "job=%s platform=%s status=success external_id=%s",
                    job.id,
                    job.platform,
                    external_id or "",
                )
            except Exception as exc:  # noqa: BLE001
                retry_delay = compute_retry_delay_seconds(
                    attempt_number=job.attempts,
                    base_seconds=retry_base_seconds,
                    max_seconds=retry_max_seconds,
                )
                status = queue.mark_retry_or_failed(job, error=str(exc), retry_delay_seconds=retry_delay)
                summary[status] += 1
                log.warning(
                    "job=%s platform=%s status=%s retry_delay=%ss error=%s",
                    job.id,
                    job.platform,
                    status,
                    retry_delay,
                    str(exc),
                )
    return summary
