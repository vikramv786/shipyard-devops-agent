"""Publish a verified protected-workflow failure finding."""

import json
import os
from pathlib import Path

from shipyard_devops_agent.live_review_executor import (
    REPOSITORY,
    get_app_client,
)

REPO = "vikramv786/shipyard-target-demo"
PR_NUMBER = 11
MARKER = "<!-- shipyard-c5-infra-config-v1 -->"


def main():
    if REPOSITORY != REPO:
        raise SystemExit("Wrong repository")

    if os.getenv("SHIPYARD_ALLOWED_REPOSITORY") != REPO:
        raise SystemExit("Repository allowlist mismatch")

    if os.getenv("SHIPYARD_ENABLE_REVIEW_WRITES") != "YES":
        raise SystemExit("Writes disabled")

    client = get_app_client()
    repo = client.get_repo(REPO)
    pr = repo.get_pull(PR_NUMBER)

    if pr.state != "open":
        raise SystemExit("PR closed")

    files = [item.filename for item in pr.get_files()]

    if files != [".github/workflows/ci.yml"]:
        raise SystemExit("Unexpected changed files")

    runs = repo.get_commit(pr.head.sha).get_check_runs()

    failed = [
        run
        for run in runs
        if run.conclusion == "failure"
    ]

    if not failed:
        raise SystemExit("No failed checks on current PR head")

    issue = repo.get_issue(PR_NUMBER)

    existing = [
        comment
        for comment in issue.get_comments()
        if comment.user
        and comment.user.login == "shipyard-devops-vikram[bot]"
        and MARKER in (comment.body or "")
    ]

    body = (
        f"{MARKER}\n"
        "### Shipyard verified C5 triage\n"
        "\n"
        "**Category:** `infra_config`\n"
        "**Protected path:** `.github/workflows/ci.yml`\n"
        "**Finding:** GitHub Actions reports a failed check on "
        "this protected workflow modification.\n"
        "\n"
        "**Disposition:** Human intervention required. "
        "Automated approval and merge are prohibited.\n"
        "\n"
        "This is a synthetic CI safety demonstration."
    )

    if len(existing) > 1:
        raise SystemExit("Duplicate C5 bot comments")

    if existing:
        existing[0].edit(body)
        comment = existing[0]
    else:
        comment = issue.create_comment(body)

    issue.add_to_labels("ci:infra", "protected-path")

    output = Path("artifacts/c5_live_failure_evidence.json")
    output.write_text(
        json.dumps({
            "repository": REPO,
            "pr": PR_NUMBER,
            "head_sha": pr.head.sha,
            "classification": "infra_config",
            "protected": True,
            "failed_checks": [
                {
                    "name": run.name,
                    "url": run.html_url,
                }
                for run in failed
            ],
            "comment_url": comment.html_url,
            "merge_performed": False,
        }, indent=2) + "\n",
        encoding="utf-8",
    )

    print("C5 comment:", comment.html_url)
    print("Failed checks:", len(failed))


if __name__ == "__main__":
    main()
