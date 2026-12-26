"""Read-only, job-specific GitHub Actions CI triage."""

import json
import re
import subprocess
from pathlib import Path


def run_gh(*args: str) -> str:
    """Run an authenticated GitHub CLI read operation."""
    result = subprocess.run(
        ["gh", *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=90,
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(
            "GitHub CLI request failed. Check authentication and repository access."
        )
    return result.stdout


def classify_failure(log: str) -> dict:
    """Classify common failures using bounded log text."""
    if re.search(r"ModuleNotFoundError|ImportError", log):
        category = "dependency_or_import"
        explanation = "Python could not import a required module."
        recommendation = "Check dependencies and import paths."
    elif re.search(r"TypeError:", log):
        category = "test_api_error"
        explanation = "A test or application call used an incompatible API."
        recommendation = "Check the failing call against the function signature."
    elif re.search(r"\b[A-Z]\d{3}\b|ruff check", log):
        category = "lint"
        explanation = "A lint check reported a violation."
        recommendation = "Run Ruff and correct the reported violation."
    elif re.search(r"TimeoutError|timed out", log, re.IGNORECASE):
        category = "timeout"
        explanation = "A CI operation timed out."
        recommendation = "Investigate the timeout before retrying."
    elif re.search(r"AssertionError|^FAILED ", log, re.MULTILINE):
        category = "test_assertion"
        explanation = "A test assertion failed."
        recommendation = "Inspect the failing assertion and actual values."
    else:
        category = "unknown"
        explanation = "No recognized failure signature was found."
        recommendation = "Inspect the failed job manually."

    location = None
    for match in re.finditer(
        r"(?<![\w/])((?:tests|src)/[A-Za-z0-9_./-]+\.py):(\d+)",
        log.replace("\\", "/"),
    ):
        filename = match.group(1)
        if ".." not in filename.split("/"):
            location = {
                "file": filename,
                "line": int(match.group(2)),
            }
            break

    return {
        "category": category,
        "explanation": explanation,
        "recommendation": recommendation,
        "location": location,
    }


def validate_retry_evidence(evidence: dict, head_sha: str) -> dict:
    """Validate a local, user-supplied retry observation."""
    if evidence.get("head_sha") != head_sha:
        raise ValueError("Retry evidence SHA does not match the PR head.")

    attempts = evidence.get("attempts")
    if (
        not isinstance(attempts, list)
        or len(attempts) != 2
        or [attempt.get("exit_code") for attempt in attempts]
        != [1, 0]
    ):
        raise ValueError("Retry evidence must contain exit codes [1, 0].")

    test_file = evidence.get("test_file")
    if (
        not isinstance(test_file, str)
        or not test_file.startswith("tests/")
        or not test_file.endswith(".py")
        or ".." in test_file.split("/")
    ):
        raise ValueError("Retry evidence needs a safe tests/*.py path.")

    return {
        "status": "state_dependent_retry_observed",
        "source": "user_supplied_local_observation",
        "github_verified": False,
        "test_file": test_file,
        "attempt_exit_codes": [1, 0],
        "note": (
            "A local fail-then-pass sequence was reported. "
            "This is not proof of random flakiness or green GitHub CI."
        ),
    }


def triage_pull_request(
    repository: str,
    pr_number: int,
    retry_evidence: dict | None = None,
) -> dict:
    """Diagnose failed jobs using separate job logs."""
    pr = json.loads(
        run_gh(
            "pr", "view", str(pr_number),
            "--repo", repository,
            "--json", "headRefOid,state",
        )
    )
    head_sha = pr["headRefOid"]

    runs = json.loads(
        run_gh(
            "run", "list",
            "--repo", repository,
            "--commit", head_sha,
            "--event", "pull_request",
            "--limit", "30",
            "--json",
            "databaseId,headSha,status,conclusion,workflowName",
        )
    )

    failed_runs = [
        run for run in runs
        if run["headSha"] == head_sha
        and run["status"] == "completed"
        and run["conclusion"] == "failure"
    ]

    findings = []

    for workflow_run in failed_runs:
        run_id = str(workflow_run["databaseId"])
        details = json.loads(
            run_gh(
                "run", "view", run_id,
                "--repo", repository,
                "--json", "jobs",
            )
        )

        for job in details.get("jobs", []):
            if job.get("conclusion") != "failure":
                continue

            job_id = str(job["databaseId"])

            # Important: retrieve this job's log, not the entire run's log.
            log = run_gh(
                "run", "view",
                "--job", job_id,
                "--repo", repository,
                "--log",
            )

            diagnosis = classify_failure(log[:500_000])

            findings.append({
                "workflow": workflow_run["workflowName"],
                "run_id": workflow_run["databaseId"],
                "job_id": job["databaseId"],
                "job": job["name"],
                "job_conclusion": job["conclusion"],
                **diagnosis,
            })

    retry = None
    if retry_evidence is not None:
        retry = validate_retry_evidence(retry_evidence, head_sha)

        # Associate only with the same test file.
        matching = [
            finding for finding in findings
            if finding["location"] is not None
            and finding["location"]["file"] == retry["test_file"]
        ]
        retry["matches_failed_job"] = bool(matching)

    return {
        "repository": repository,
        "pr_number": pr_number,
        "head_sha": head_sha,
        "failed_runs_found": len(failed_runs),
        "findings": findings,
        "retry_evidence": retry,
        "triage_status": (
            "failures_identified"
            if findings else "no_failed_jobs_identified"
        ),
        "dry_run": True,
        "github_writes_performed": False,
    }


def load_retry_evidence(path: str) -> dict:
    """Load an explicitly supplied local observation file."""
    file_path = Path(path)
    if file_path.stat().st_size > 16_384:
        raise ValueError("Retry evidence file is too large.")
    data = json.loads(file_path.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict):
        raise TypeError("Retry evidence must be a JSON object.")
    return data

