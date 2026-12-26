"""Read-only worker for queued GitHub Actions workflow runs."""

import os
import sqlite3

from shipyard_devops_agent.webhook_jobs import WebhookJobStore
from shipyard_devops_agent.workflow_triage import triage_workflow_run


def summarize_workflow_report(report: dict) -> dict:
    """Persist bounded CI metadata without raw logs."""
    allowed_categories = {
        "dependency_or_import",
        "test_api_error",
        "lint",
        "timeout",
        "test_assertion",
        "unknown",
    }

    categories = report.get("failure_categories", [])
    if not isinstance(categories, list):
        raise TypeError("Invalid failure categories")

    return {
        "repository": str(report["repository"])[:200],
        "workflow_run_id": int(report["workflow_run_id"]),
        "head_sha": str(report["head_sha"])[:64],
        "run_conclusion": str(
            report.get("run_conclusion") or "unknown"
        )[:32],
        "failed_job_count": int(report["failed_job_count"]),
        "failure_categories": sorted({
            category if category in allowed_categories else "unknown"
            for category in categories
            if isinstance(category, str)
        }),
        "triage_status": str(report["triage_status"])[:40],
        "dry_run": True,
        "github_writes_performed": False,
    }


def process_workflow_one(
    store: WebhookJobStore,
    *,
    allowed_repository: str | None = None,
) -> dict:
    """Claim and analyze at most one workflow run."""
    repository_allowlist = (
        allowed_repository
        if allowed_repository is not None
        else os.environ.get("SHIPYARD_ALLOWED_REPOSITORY", "")
    )

    if (
        repository_allowlist.count("/") != 1
        or not all(repository_allowlist.split("/"))
    ):
        raise ValueError(
            "SHIPYARD_ALLOWED_REPOSITORY must be OWNER/REPO"
        )

    job = store.claim_next(event_name="workflow_run")

    if job is None:
        return {"status": "idle"}

    delivery_id = job["delivery_id"]
    attempt = job["attempts"]

    if job["repository"] != repository_allowlist:
        marked = store.fail(
            delivery_id,
            expected_attempt=attempt,
            reason="Repository not allowed",
        )
        return {
            "status": "failed" if marked else "lease_lost",
            "delivery_id": delivery_id,
        }

    try:
        report = triage_workflow_run(
            job["repository"],
            job["subject_number"],
        )
        summary = summarize_workflow_report(report)

        if (
            summary["repository"] != job["repository"]
            or summary["workflow_run_id"] != job["subject_number"]
        ):
            raise ValueError("Workflow result identity mismatch")

        saved = store.save_result_and_complete(
            delivery_id,
            expected_attempt=attempt,
            summary=summary,
        )

        return {
            "status": "completed" if saved else "lease_lost",
            "delivery_id": delivery_id,
        }

    except (
        ValueError,
        TypeError,
        KeyError,
        RuntimeError,
        OSError,
        TimeoutError,
        sqlite3.Error,
    ):
        # Do not persist raw exception messages or GitHub log text.
        marked = store.fail(
            delivery_id,
            expected_attempt=attempt,
            reason="Read-only workflow triage failed",
        )
        return {
            "status": "failed" if marked else "lease_lost",
            "delivery_id": delivery_id,
        }
