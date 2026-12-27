"""Read-only GitHub PR assessment using trusted API facts."""

import json
import os
from pathlib import Path

from shipyard_devops_agent.github_reader import (
    GitHubReader,
    summarize_ci_checks,
)
from shipyard_devops_agent.merge_policy_engine import decide_merge

DEFAULT_POLICY = {
    "allowed_paths": ["docs/**", "*.md"],
    "protected_paths": [
        ".github/workflows/**",
        ".shipyard/**",
    ],
    "max_changed_lines": 100,
    "large_pr_lines": 400,
}


def assess_pr(
    *,
    repository: str,
    pr_number: int,
    reader: GitHubReader,
    policy: dict,
) -> dict:
    """Gather trusted PR/CI facts and conservatively assess merge safety.

    A GitHub review verdict and comprehensive injection scan are not
    available through this interface. They are never fabricated.
    """
    if (
        not isinstance(repository, str)
        or repository.count("/") != 1
        or type(pr_number) is not int
        or pr_number <= 0
    ):
        raise ValueError("Invalid repository or PR number.")

    snapshot = reader.get_pull_request(repository, pr_number)
    if snapshot["repository"] != repository:
        raise ValueError("Repository mismatch.")
    if snapshot["number"] != pr_number:
        raise ValueError("PR number mismatch.")

    sha = snapshot["head_sha"]
    files = reader.get_changed_files(repository, pr_number)
    checks = reader.get_ci_checks(repository, sha)
    ci = summarize_ci_checks(checks)

    changed_paths = [item["filename"] for item in files]
    changed_lines = sum(
        item["additions"] + item["deletions"]
        for item in files
    )

    # Fail closed: the reader does not provide a trusted, commit-bound
    # review verdict or complete injection scan.
    facts = {
        "current_sha": sha,
        "reviewed_sha": sha,
        "ci_sha": sha,
        "ci_passed": ci["passed"],
        "review_approved": False,
        "injection_suspected": False,
        "changed_files": changed_paths,
        "changed_lines": changed_lines,
    }

    decision = decide_merge(facts=facts, policy=policy)

    return {
        "repository": repository,
        "pr_number": pr_number,
        "head_sha": sha,
        "title": snapshot["title"],
        "state": snapshot["state"],
        "draft": snapshot["draft"],
        "changed_files": changed_paths,
        "changed_lines": changed_lines,
        "ci": ci,
        "check_runs": checks,
        "policy_decision": decision,
        "review_evidence_verified": False,
        "injection_evidence_verified": False,
        "execution_authorized": False,
        "github_writes_performed": False,
        "limitations": [
            "Review verdict not verified for the current SHA.",
            "Complete injection scan not verified.",
            "This assessment cannot authorize a merge.",
        ],
    }


def main() -> int:
    """Read-only CLI: python -m shipyard_devops_agent.sprint_assessment."""
    repository = os.environ.get("SHIPYARD_ALLOWED_REPOSITORY", "")
    number = os.environ.get("SHIPYARD_PR_NUMBER", "")

    if not repository or not number.isdecimal():
        print(
            "Set SHIPYARD_ALLOWED_REPOSITORY and "
            "SHIPYARD_PR_NUMBER to run a live read-only assessment."
        )
        return 2

    reader = GitHubReader.from_environment()
    report = assess_pr(
        repository=repository,
        pr_number=int(number),
        reader=reader,
        policy=DEFAULT_POLICY,
    )

    destination = Path("artifacts/pr_assessment.json")
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(
        json.dumps(report, indent=2) + "\n",
        encoding="utf-8",
    )

    print(json.dumps(report, indent=2))
    print(f"Saved: {destination}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
