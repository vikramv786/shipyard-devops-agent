"""Durable execution-intent ledger; this module performs no GitHub writes."""

import hashlib
import json
import re
import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

from shipyard_devops_agent.policy import ALLOWED_ACTIONS

SHA_PATTERN = re.compile(r"[0-9a-f]{40}\Z")
REPOSITORY_PATTERN = re.compile(
    r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+\Z"
)


class ActionExecutionLedger:
    """Persist one immutable request and conservative attempt state."""

    def __init__(self, database_path: str | Path):
        self.database_path = str(database_path)
        self._initialize()

    def _connect(self):
        connection = sqlite3.connect(
            self.database_path,
            timeout=10,
        )
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA busy_timeout = 10000")
        return connection

    def _initialize(self):
        with closing(self._connect()) as connection, connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS execution_intents (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    idempotency_key TEXT NOT NULL UNIQUE,
                    fingerprint TEXT NOT NULL,
                    repository TEXT NOT NULL,
                    pr_number INTEGER NOT NULL,
                    action TEXT NOT NULL,
                    expected_sha TEXT NOT NULL,
                    state TEXT NOT NULL CHECK (
                        state IN (
                            'prepared',
                            'attempting',
                            'succeeded',
                            'unknown'
                        )
                    ),
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )

    def prepare(
        self,
        *,
        idempotency_key: str,
        repository: str,
        pr_number: int,
        action: str,
        expected_sha: str,
    ) -> dict:
        """Record an intent; never treat it as execution approval."""
        if (
            not isinstance(idempotency_key, str)
            or not idempotency_key.strip()
            or len(idempotency_key) > 200
        ):
            raise ValueError("Invalid idempotency key.")

        if (
            not isinstance(repository, str)
            or not REPOSITORY_PATTERN.fullmatch(repository)
            or any(part in {".", ".."} for part in repository.split("/"))
        ):
            raise ValueError("Repository must be OWNER/REPO.")

        if type(pr_number) is not int or pr_number < 1:
            raise ValueError("Invalid PR number.")

        if not isinstance(action, str) or action not in ALLOWED_ACTIONS:
            raise ValueError("Action is not allowlisted.")

        if (
            not isinstance(expected_sha, str)
            or not SHA_PATTERN.fullmatch(expected_sha)
        ):
            raise ValueError("Invalid expected SHA.")

        request = {
            "repository": repository,
            "pr_number": pr_number,
            "action": action,
            "expected_sha": expected_sha,
        }
        fingerprint = hashlib.sha256(
            json.dumps(
                request,
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
        ).hexdigest()

        now = datetime.now(UTC).isoformat()

        with closing(self._connect()) as connection, connection:
            cursor = connection.execute(
                """
                INSERT OR IGNORE INTO execution_intents (
                    idempotency_key, fingerprint, repository,
                    pr_number, action, expected_sha,
                    state, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, 'prepared', ?, ?)
                """,
                (
                    idempotency_key,
                    fingerprint,
                    repository,
                    pr_number,
                    action,
                    expected_sha,
                    now,
                    now,
                ),
            )
            created = cursor.rowcount == 1
            row = connection.execute(
                """
                SELECT * FROM execution_intents
                WHERE idempotency_key = ?
                """,
                (idempotency_key,),
            ).fetchone()

        if row["fingerprint"] != fingerprint:
            raise ValueError(
                "Idempotency key conflicts with another request."
            )

        return {**dict(row), "created": created}

    def get(self, idempotency_key: str) -> dict | None:
        """Read a stored intent without changing state."""
        with closing(self._connect()) as connection, connection:
            row = connection.execute(
                """
                SELECT * FROM execution_intents
                WHERE idempotency_key = ?
                """,
                (idempotency_key,),
            ).fetchone()
        return dict(row) if row is not None else None

    def begin_attempt(self, idempotency_key: str) -> bool:
        """Atomically consume the only automatic attempt opportunity.

        This records state only. It does not call GitHub.
        An interrupted 'attempting' state must be reconciled manually.
        """
        now = datetime.now(UTC).isoformat()
        with closing(self._connect()) as connection, connection:
            cursor = connection.execute(
                """
                UPDATE execution_intents
                SET state = 'attempting', updated_at = ?
                WHERE idempotency_key = ? AND state = 'prepared'
                """,
                (now, idempotency_key),
            )
            return cursor.rowcount == 1

    def mark_succeeded(self, idempotency_key: str) -> bool:
        """Record externally verified success, without performing it."""
        return self._transition(
            idempotency_key, "attempting", "succeeded"
        )

    def mark_unknown(self, idempotency_key: str) -> bool:
        """Quarantine an uncertain attempt; no automatic retry."""
        return self._transition(
            idempotency_key, "attempting", "unknown"
        )

    def _transition(
        self, idempotency_key: str, previous: str, next_state: str
    ) -> bool:
        now = datetime.now(UTC).isoformat()
        with closing(self._connect()) as connection, connection:
            cursor = connection.execute(
                """
                UPDATE execution_intents
                SET state = ?, updated_at = ?
                WHERE idempotency_key = ? AND state = ?
                """,
                (next_state, now, idempotency_key, previous),
            )
            return cursor.rowcount == 1
