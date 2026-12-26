"""Read-only GitHub Actions failure triage."""

import json
import re
import subprocess


def run_gh(*args: str) -> str:
    """Execute an authenticated, read-only GitHub CLI command."""
    result = subprocess.run(
        ["gh", *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(
            "GitHub CLI request failed. Check authentication and repository access."
        )
    return result.stdout


def classify_failure(log: str) -> dict:
    """Classify common CI failures without exposing full log contents."""
    if re.search(r"TypeError:", log):
        category = "test_api_error"
        explanation = "A test or application call used an incompatible API."
        recommendation = "Check the failing call against the function signature."
    elif re.search(r"AssertionError|^FAILED ", log, re.MULTILINE):
        category = "test_assertion"
        explanation = "A test assertion did not match the actual result."
        recommendation = "Inspect expected and actual values in the failing test."
    elif re.search(r"ModuleNotFoundError|ImportError", log):
        category = "dependency_or_import"
        explanation = "Python could not import a required module."
        recommendation = "Check dependency installation and import paths."
    elif re.search(r"ruff check|^.*\bF\d{3}\b", log, re.MULTILINE):
        category = "lint"
        explanation = "A lint check reported a code-quality violation."
        recommendation = "Run Ruff locally and correct the reported violation."
    elif re.search(r"TimeoutError|timed out", log, re.IGNORECASE):
        category = "timeout"
        explanation = "A CI operation timed out."
        recommendation = "Inspect slow operations and retry only after investigation."
    else:
        category = "unknown"
        explanation = "The available log did not match a known failure pattern."
        recommendation = "Inspect the failing job logs manually."

    # Only expose a bounded, repository-relative Python file location.
    location_match = re.search(
        r"(?<![\w/])((?:tests|src)/[A-Za-z0-9_./-]+\.py):(\d+)",
        log,
    )
    location = None
    if location_match:
        filename = location_match.group(1)
        if ".." not in filename.split("/"):
            location = {
                "file": filename,
                "line": int(location_match.group(2)),
            }

    return {
        "category": category,
        "explanation": explanation,
        "recommendation": recommendation,
        "location": location,
    }


def triage_pull_request(repository: str, pr_number: int) -> dict:
    """Retrieve and classify failed CI jobs for a real PR."""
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
            "--json", "databaseId,headSha,status,conclusion,workflowName",
        )
    )

    matching_runs = [
        run for run in runs
        if run["headSha"] == head_sha
        and run["status"] == "completed"
        and run["conclusion"] == "failure"
    ]

    findings = []
    for run in matching_runs:
        run_id = str(run["databaseId"])

        run_details = json.loads(
            run_gh(
                "run", "view", run_id,
                "--repo", repository,
                "--json", "jobs",
            )
        )

        failed_jobs = [
            job for job in run_details.get("jobs", [])
            if job.get("conclusion") == "failure"
        ]

        log = run_gh(
            "run", "view", run_id,
            "--repo", repository,
            "--log-failed",
        )

        diagnosis = classify_failure(log[:500_000])

        for job in failed_jobs:
            findings.append({
                "workflow": run["workflowName"],
                "run_id": run["databaseId"],
                "job": job["name"],
                "job_conclusion": job["conclusion"],
                **diagnosis,
            })

    return {
        "repository": repository,
        "pr_number": pr_number,
        "head_sha": head_sha,
        "failed_runs_found": len(matching_runs),
        "findings": findings,
        "triage_status": (
            "failures_identified" if findings
            else "no_failed_jobs_identified"
        ),
        "dry_run": True,
        "github_writes_performed": False,
    }
