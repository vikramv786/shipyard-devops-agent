"""Read-only triage for one exact GitHub Actions workflow run."""

import json

from shipyard_devops_agent.ci_evidence import classify_failure, run_gh


def triage_workflow_run(repository: str, run_id: int) -> dict:
    """Inspect one completed run, never other runs or PRs."""
    if repository.count("/") != 1 or not all(repository.split("/")):
        raise ValueError("Repository must be OWNER/REPO")
    if type(run_id) is not int or run_id <= 0:
        raise ValueError("Workflow run ID must be positive")

    run = json.loads(
        run_gh(
            "run",
            "view",
            str(run_id),
            "--repo",
            repository,
            "--json",
            "databaseId,headSha,status,conclusion,jobs",
        )
    )

    if type(run.get("databaseId")) is not int:
        raise ValueError("Missing workflow run identity")
    if run["databaseId"] != run_id:
        raise ValueError("Workflow run identity mismatch")
    if run.get("status") != "completed":
        raise ValueError("Workflow run is not completed")

    head_sha = run.get("headSha")
    if not isinstance(head_sha, str) or not head_sha:
        raise ValueError("Missing workflow run head SHA")

    jobs = run.get("jobs")
    if not isinstance(jobs, list):
        raise TypeError("Missing workflow jobs")

    categories = []
    failed_job_count = 0

    for job in jobs:
        if not isinstance(job, dict):
            raise TypeError("Invalid workflow job")

        if job.get("conclusion") != "failure":
            continue

        job_id = job.get("databaseId")
        if type(job_id) is not int or job_id <= 0:
            raise ValueError("Invalid failed job ID")

        failed_job_count += 1

        # Retrieve only the individual failed job's log.
        log = run_gh(
            "run",
            "view",
            "--job",
            str(job_id),
            "--repo",
            repository,
            "--log",
        )

        diagnosis = classify_failure(log[:500_000])
        categories.append(diagnosis["category"])

    return {
        "repository": repository,
        "workflow_run_id": run_id,
        "head_sha": head_sha,
        "run_conclusion": run.get("conclusion"),
        "failed_job_count": failed_job_count,
        "failure_categories": sorted(set(categories)),
        "triage_status": (
            "failures_identified"
            if failed_job_count
            else "no_failed_jobs_identified"
        ),
        "dry_run": True,
        "github_writes_performed": False,
    }
