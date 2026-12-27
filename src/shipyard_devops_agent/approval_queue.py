"""Durable approval-request queue; never authorizes GitHub writes."""

import re
import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

_SHA = re.compile(r"[0-9a-f]{40}\Z")
_REPO = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+\Z")


class ApprovalQueue:
    """Store SHA-bound requests and unverified operator confirmations."""

    def __init__(self, database_path: str | Path):
        self.database_path = str(database_path)
        with closing(self._connect()) as connection, connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS approval_requests (
                    repository TEXT NOT NULL,
                    pr_number INTEGER NOT NULL,
                    expected_sha TEXT NOT NULL,
                    state TEXT NOT NULL CHECK (
                        state IN ('pending', 'operator_confirmed')
                    ),
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (repository, pr_number, expected_sha)
                )
                """
            )

    def _connect(self):
        connection = sqlite3.connect(self.database_path, timeout=10)
        connection.row_factory = sqlite3.Row
        return connection

    @staticmethod
    def _validate(repository, pr_number, expected_sha):
        if (
            not isinstance(repository, str)
            or not _REPO.fullmatch(repository)
            or any(part in {".", ".."} for part in repository.split("/"))
            or type(pr_number) is not int
            or pr_number < 1
            or not isinstance(expected_sha, str)
            or not _SHA.fullmatch(expected_sha)
        ):
            raise ValueError("Invalid approval request identity.")

    def request(self, *, repository, pr_number, expected_sha):
        self._validate(repository, pr_number, expected_sha)
        now = datetime.now(UTC).isoformat()
        with closing(self._connect()) as connection, connection:
            connection.execute(
                """
                INSERT OR IGNORE INTO approval_requests
                (repository, pr_number, expected_sha,
                 state, created_at, updated_at)
                VALUES (?, ?, ?, 'pending', ?, ?)
                """,
                (repository, pr_number, expected_sha, now, now),
            )
        return self.get(
            repository=repository,
            pr_number=pr_number,
            expected_sha=expected_sha,
        )

    def get(self, *, repository, pr_number, expected_sha):
        self._validate(repository, pr_number, expected_sha)
        with closing(self._connect()) as connection, connection:
            row = connection.execute(
                """
                SELECT * FROM approval_requests
                WHERE repository = ?
                  AND pr_number = ?
                  AND expected_sha = ?
                """,
                (repository, pr_number, expected_sha),
            ).fetchone()
        return dict(row) if row else None

    def confirm_operator(
        self, *, repository, pr_number, expected_sha, current_sha
    ):
        """Record a dashboard confirmation, not authenticated approval."""
        self._validate(repository, pr_number, expected_sha)
        if current_sha != expected_sha:
            return False
        now = datetime.now(UTC).isoformat()
        with closing(self._connect()) as connection, connection:
            cursor = connection.execute(
                """
                UPDATE approval_requests
                SET state = 'operator_confirmed', updated_at = ?
                WHERE repository = ?
                  AND pr_number = ?
                  AND expected_sha = ?
                  AND state = 'pending'
                """,
                (now, repository, pr_number, expected_sha),
            )
            return cursor.rowcount == 1

    def list_repository(self, repository):
        if (
            not isinstance(repository, str)
            or not _REPO.fullmatch(repository)
            or any(part in {".", ".."} for part in repository.split("/"))
        ):
            raise ValueError("Invalid repository.")
        with closing(self._connect()) as connection, connection:
            rows = connection.execute(
                """
                SELECT * FROM approval_requests
                WHERE repository = ?
                ORDER BY created_at DESC
                LIMIT 100
                """,
                (repository,),
            ).fetchall()
        return [dict(row) for row in rows]