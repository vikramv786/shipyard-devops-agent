"""SQLite-backed dry-run action audit with atomic deduplication."""

import hashlib
import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from shipyard_devops_agent.action_executor import plan_action


class ActionAuditStore:
    """Persist dry-run action plans without performing GitHub writes."""

    def __init__(self, database_path: str | Path):
        self.database_path = str(database_path)
        self._initialize()

    def _connect(self):
        connection = sqlite3.connect(self.database_path, timeout=30)
        connection.row_factory = sqlite3.Row
        return connection

    def _initialize(self):
        with self._connect() as connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS action_plans (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    idempotency_key TEXT NOT NULL UNIQUE,
                    request_fingerprint TEXT NOT NULL,
                    repository TEXT NOT NULL,
                    pr_number INTEGER NOT NULL,
                    expected_sha TEXT NOT NULL,
                    action TEXT NOT NULL,
                    decision TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    dry_run INTEGER NOT NULL CHECK (dry_run = 1),
                    github_writes_performed INTEGER NOT NULL
                        CHECK (github_writes_performed = 0),
                    created_at TEXT NOT NULL
                )
                """
            )

    def record_plan(
        self,
        *,
        idempotency_key: str,
        repository: str,
        pr_number: int,
        action: str,
        expected_sha: str,
        current_sha: str,
        merge_context: dict | None = None,
        human_approved: bool = False,
    ) -> dict:
        """Atomically record one dry-run plan per idempotency key."""
        if not isinstance(idempotency_key, str) or not idempotency_key.strip():
            raise ValueError("A nonempty idempotency key is required.")
        if not isinstance(repository, str) or repository.count("/") != 1:
            raise ValueError("Repository must be OWNER/REPO.")
        if type(pr_number) is not int or pr_number < 1:
            raise ValueError("PR number must be a positive integer.")

        request_payload = {
            "repository": repository,
            "pr_number": pr_number,
            "action": action,
            "expected_sha": expected_sha,
            "current_sha": current_sha,
            "merge_context": merge_context,
            "human_approved": human_approved,
        }
        canonical = json.dumps(
            request_payload,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        )
        fingerprint = hashlib.sha256(canonical.encode("utf-8")).hexdigest()

        plan = plan_action(
            action=action,
            expected_sha=expected_sha,
            current_sha=current_sha,
            merge_context=merge_context,
            human_approved=human_approved,
        )

        created_at = datetime.now(UTC).isoformat()

        with self._connect() as connection:
            cursor = connection.execute(
                """
                INSERT OR IGNORE INTO action_plans (
                    idempotency_key, request_fingerprint, repository, pr_number, expected_sha,
                    action, decision, reason, dry_run,
                    github_writes_performed, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, 0, ?)
                """,
                (
                    idempotency_key,
                    fingerprint,
                    repository,
                    pr_number,
                    expected_sha,
                    action,
                    plan["decision"],
                    plan["reason"],
                    created_at,
                ),
            )
            created = cursor.rowcount == 1
            row = connection.execute(
                """
                SELECT * FROM action_plans WHERE idempotency_key = ?
                """,
                (idempotency_key,),
            ).fetchone()

        if row["request_fingerprint"] != fingerprint:
            raise ValueError(
                "Idempotency key conflicts with a different action request."
            )

        result = dict(row)
        result["dry_run"] = bool(result["dry_run"])
        result["github_writes_performed"] = bool(
            result["github_writes_performed"]
        )
        result["created"] = created
        return result

    def get_plan(self, idempotency_key: str) -> dict | None:
        """Fetch a previously recorded plan."""
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT * FROM action_plans WHERE idempotency_key = ?
                """,
                (idempotency_key,),
            ).fetchone()

        if row is None:
            return None

        result = dict(row)
        result["dry_run"] = bool(result["dry_run"])
        result["github_writes_performed"] = bool(
            result["github_writes_performed"]
        )
        return result

    def list_plans(self, repository: str, pr_number: int) -> list[dict]:
        """Return action history for one pull request."""
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT * FROM action_plans
                WHERE repository = ? AND pr_number = ?
                ORDER BY id
                """,
                (repository, pr_number),
            ).fetchall()

        return [
            {
                **dict(row),
                "dry_run": bool(row["dry_run"]),
                "github_writes_performed": bool(
                    row["github_writes_performed"]
                ),
            }
            for row in rows
        ]

    def export_plans(self, repository: str, pr_number: int) -> str:
        """Export PR action history as JSON without credentials."""
        return json.dumps(
            self.list_plans(repository, pr_number),
            indent=2,
            sort_keys=True,
        )