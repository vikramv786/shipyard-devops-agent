"""Read-only worker for durable GitHub pull-request jobs."""

import os
import sqlite3

from github import GithubException

from shipyard_devops_agent.github_reader import GitHubReader
from shipyard_devops_agent.pr_analysis import analyze_pull_request
from shipyard_devops_agent.webhook_jobs import WebhookJobStore


def summarize_report(report: dict) -> dict:
    """Persist bounded metadata, never raw PR content or patches."""
    findings = report.get("review_findings", [])

    categories = sorted({
        str(finding.get("category", "unknown"))[:40]
        for finding in findings
        if isinstance(finding, dict)
    })

    policy = report.get("policy", {})
    ci = report.get("ci", {})

    return {
        "repository": str(report["repository"])[:200],
        "pr_number": int(report["pr_number"]),
        "head_sha": str(report["head_sha"])[:64],
        "ci_status": str(ci.get("status", "unknown"))[:32],
        "policy_decision": str(
            policy.get("decision", "deny")
        )[:32],
        "finding_count": len(findings),
        "finding_categories": categories[:20],
        "review_complete": report.get("review_complete") is True,
        "dry_run": True,
        "github_writes_performed": False,
    }


def process_one(
    store: WebhookJobStore,
    *,
    reader=None,
    allowed_repository: str | None = None,
    required_checks: list[str] | None = None,
) -> dict:
    """Process at most one PR job without GitHub writes."""
    repository_allowlist = (
        allowed_repository
        if allowed_repository is not None
        else os.environ.get("SHIPYARD_ALLOWED_REPOSITORY", "")
    )

    if not repository_allowlist or repository_allowlist.count("/") != 1:
        raise ValueError("SHIPYARD_ALLOWED_REPOSITORY must be OWNER/REPO")

    job = store.claim_next(event_name="pull_request")

    if job is None:
        return {"status": "idle"}

    delivery_id = job["delivery_id"]
    attempt = job["attempts"]

    if job["repository"] != repository_allowlist:
        store.fail(
            delivery_id,
            expected_attempt=attempt,
            reason="Repository not allowed",
        )
        return {"status": "failed", "delivery_id": delivery_id}

    try:
        github_reader = (
            reader if reader is not None
            else GitHubReader.from_environment()
        )

        report = analyze_pull_request(
            github_reader,
            job["repository"],
            job["subject_number"],
            required_checks=required_checks or ["lint", "test"],
        )

        summary = summarize_report(report)

        if (
            summary["repository"] != job["repository"]
            or summary["pr_number"] != job["subject_number"]
        ):
            raise ValueError("Analysis result identity mismatch")

        saved = store.save_result_and_complete(
            delivery_id,
            expected_attempt=attempt,
            summary=summary,
        )

        if not saved:
            return {"status": "lease_lost", "delivery_id": delivery_id}

        return {"status": "completed", "delivery_id": delivery_id}

    except (
        GithubException,
        ValueError,
        RuntimeError,
        OSError,
        TimeoutError,
        sqlite3.Error,
    ):
        # Do not persist exception text: SDK errors can include
        # sensitive URLs, request details, or credential material.
        marked = store.fail(
            delivery_id,
            expected_attempt=attempt,
            reason="Read-only analysis failed",
        )

        return {
            "status": "failed" if marked else "lease_lost",
            "delivery_id": delivery_id,
        }
