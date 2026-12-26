"""SQLite-backed webhook job queue with atomic delivery deduplication."""

import json
import sqlite3
import time
from pathlib import Path


class WebhookJobStore:
    """Persist accepted webhook jobs without executing them."""

    def __init__(self, database_path: str | Path):
        self.database_path = Path(database_path)
        self._initialize_database()

    def _connect(self):
        connection = sqlite3.connect(
            self.database_path,
            timeout=10,
        )
        connection.row_factory = sqlite3.Row
        return connection

    def _initialize_database(self):
        with self._connect() as connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS deliveries (
                    delivery_id TEXT PRIMARY KEY,
                    received_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS webhook_jobs (
                    delivery_id TEXT PRIMARY KEY,
                    event_name TEXT NOT NULL,
                    action TEXT NOT NULL,
                    repository TEXT NOT NULL,
                    subject_number INTEGER NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending'
                        CHECK (
                            status IN (
                                'pending',
                                'processing',
                                'completed',
                                'failed'
                            )
                        ),
                    attempts INTEGER NOT NULL DEFAULT 0,
                    lease_until REAL,
                    last_error TEXT,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL,
                    FOREIGN KEY (delivery_id)
                        REFERENCES deliveries(delivery_id)
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS webhook_job_results (
                    delivery_id TEXT PRIMARY KEY,
                    summary_json TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    FOREIGN KEY (delivery_id)
                        REFERENCES webhook_jobs(delivery_id)
                )
                """
            )
            connection.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_webhook_jobs_status
                ON webhook_jobs(status, lease_until, created_at)
                """
            )

    def enqueue(
        self,
        delivery_id: str,
        event_name: str,
        action: str,
        repository: str,
        subject_number: int,
        *,
        should_process: bool = True,
    ) -> bool:
        """Record a delivery and optional job in one transaction.

        Returns False for a previously recorded delivery.
        """
        now = time.time()

        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            inserted = connection.execute(
                """
                INSERT OR IGNORE INTO deliveries(delivery_id)
                VALUES (?)
                """,
                (delivery_id,),
            )

            if inserted.rowcount == 0:
                return False

            if should_process:
                connection.execute(
                    """
                    INSERT INTO webhook_jobs (
                        delivery_id, event_name, action, repository,
                        subject_number, created_at, updated_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        delivery_id,
                        event_name,
                        action,
                        repository,
                        subject_number,
                        now,
                        now,
                    ),
                )

        return True

    def get_job(self, delivery_id: str) -> dict | None:
        """Read a job without changing its state."""
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT * FROM webhook_jobs WHERE delivery_id = ?
                """,
                (delivery_id,),
            ).fetchone()

        return dict(row) if row is not None else None

    def claim_next(
        self,
        *,
        lease_seconds: int = 300,
        now: float | None = None,
        event_name: str | None = None,
    ) -> dict | None:
        """Atomically claim a pending or expired processing job."""
        if lease_seconds <= 0:
            raise ValueError("lease_seconds must be positive")

        current = time.time() if now is None else now

        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")

            row = connection.execute(
                """
                SELECT delivery_id
                FROM webhook_jobs
                WHERE (
                    status = 'pending'
                    OR (
                        status = 'processing'
                        AND lease_until <= ?
                    )
                )
                AND (? IS NULL OR event_name = ?)
                ORDER BY created_at, delivery_id
                LIMIT 1
                """,
                (current, event_name, event_name),
            ).fetchone()

            if row is None:
                return None

            delivery_id = row["delivery_id"]
            connection.execute(
                """
                UPDATE webhook_jobs
                SET status = 'processing',
                    attempts = attempts + 1,
                    lease_until = ?,
                    updated_at = ?,
                    last_error = NULL
                WHERE delivery_id = ?
                """,
                (
                    current + lease_seconds,
                    current,
                    delivery_id,
                ),
            )

            claimed = connection.execute(
                """
                SELECT * FROM webhook_jobs WHERE delivery_id = ?
                """,
                (delivery_id,),
            ).fetchone()

        return dict(claimed)

    def complete(
        self,
        delivery_id: str,
        *,
        expected_attempt: int,
    ) -> bool:
        """Complete only the currently owned processing attempt."""
        with self._connect() as connection:
            cursor = connection.execute(
                """
                UPDATE webhook_jobs
                SET status = 'completed',
                    lease_until = NULL,
                    updated_at = ?
                WHERE delivery_id = ?
                  AND status = 'processing'
                  AND attempts = ?
                """,
                (time.time(), delivery_id, expected_attempt),
            )
            return cursor.rowcount == 1

    def fail(
        self,
        delivery_id: str,
        *,
        expected_attempt: int,
        reason: str = "Processing failed",
    ) -> bool:
        """Mark a processing attempt as failed, without automatic retry."""
        with self._connect() as connection:
            cursor = connection.execute(
                """
                UPDATE webhook_jobs
                SET status = 'failed',
                    lease_until = NULL,
                    last_error = ?,
                    updated_at = ?
                WHERE delivery_id = ?
                  AND status = 'processing'
                  AND attempts = ?
                """,
                (
                    reason[:200],
                    time.time(),
                    delivery_id,
                    expected_attempt,
                ),
            )
            return cursor.rowcount == 1

    def retry_failed(self, delivery_id: str) -> bool:
        """Explicitly requeue a failed job."""
        with self._connect() as connection:
            cursor = connection.execute(
                """
                UPDATE webhook_jobs
                SET status = 'pending',
                    lease_until = NULL,
                    last_error = NULL,
                    updated_at = ?
                WHERE delivery_id = ?
                  AND status = 'failed'
                """,
                (time.time(), delivery_id),
            )
            return cursor.rowcount == 1

    def save_result_and_complete(
        self,
        delivery_id: str,
        *,
        expected_attempt: int,
        summary: dict,
    ) -> bool:
        """Atomically store a summary and complete the owned attempt."""
        now = time.time()
        serialized = json.dumps(summary, sort_keys=True)

        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            cursor = connection.execute(
                """
                UPDATE webhook_jobs
                SET status = 'completed',
                    lease_until = NULL,
                    updated_at = ?
                WHERE delivery_id = ?
                  AND status = 'processing'
                  AND attempts = ?
                  AND lease_until > ?
                """,
                (now, delivery_id, expected_attempt, now),
            )

            if cursor.rowcount != 1:
                return False

            connection.execute(
                """
                INSERT INTO webhook_job_results (
                    delivery_id, summary_json, created_at
                )
                VALUES (?, ?, ?)
                ON CONFLICT(delivery_id)
                DO UPDATE SET
                    summary_json = excluded.summary_json,
                    created_at = excluded.created_at
                """,
                (delivery_id, serialized, now),
            )

        return True

    def get_result(self, delivery_id: str) -> dict | None:
        """Read the stored audit summary."""
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT summary_json
                FROM webhook_job_results
                WHERE delivery_id = ?
                """,
                (delivery_id,),
            ).fetchone()

        return json.loads(row["summary_json"]) if row else None

    def export_job(self, delivery_id: str) -> str | None:
        """Return safe job metadata as JSON for diagnostics."""
        job = self.get_job(delivery_id)
        return json.dumps(job, sort_keys=True) if job else None
