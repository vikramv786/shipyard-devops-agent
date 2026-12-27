"""Read-only GitHub API access for Shipyard."""

import os
from typing import Any

from github import Auth, Github

from shipyard_devops_agent.github_app_auth import (
    app_auth_configured,
    get_installation_token,
)


class GitHubReader:
    """Retrieve GitHub data without exposing write operations."""

    def __init__(self, token: str):
        if not token:
            raise ValueError("A GitHub access token is required.")

        self.client = Github(auth=Auth.Token(token))

    @classmethod
    def from_environment(cls) -> "GitHubReader":
        """Prefer GitHub App credentials; retain token fallback."""
        if app_auth_configured():
            token = get_installation_token()
        else:
            token = os.environ.get("GITHUB_TOKEN", "")

        return cls(token)

    def get_pull_request(self, repository: str, pr_number: int) -> dict:
        """Read PR metadata, including its current head SHA."""
        repo = self.client.get_repo(repository)
        pr = repo.get_pull(pr_number)

        return {
            "repository": repository,
            "number": pr.number,
            "title": pr.title,
            "body": pr.body or "",
            "state": pr.state,
            "draft": pr.draft,
            "head_sha": pr.head.sha,
            "base_branch": pr.base.ref,
            "changed_files": pr.changed_files,
            "additions": pr.additions,
            "deletions": pr.deletions,
            "mergeable": pr.mergeable,
        }

    def get_changed_files(
        self, repository: str, pr_number: int
    ) -> list[dict[str, Any]]:
        """Read filenames, change status, and available patches."""
        repo = self.client.get_repo(repository)
        pr = repo.get_pull(pr_number)

        return [
            {
                "filename": file.filename,
                "status": file.status,
                "additions": file.additions,
                "deletions": file.deletions,
                "patch": file.patch or "",
            }
            for file in pr.get_files()
        ]

    def get_ci_checks(self, repository: str, head_sha: str) -> list[dict]:
        """Read GitHub check runs for an exact commit SHA."""
        repo = self.client.get_repo(repository)
        commit = repo.get_commit(head_sha)

        return [
            {
                "name": check.name,
                "status": check.status,
                "conclusion": check.conclusion,
                "html_url": check.html_url,
            }
            for check in commit.get_check_runs()
        ]


def summarize_ci_checks(checks: list[dict]) -> dict:
    """Summarize check runs without treating missing CI as success."""
    if not checks:
        return {
            "passed": False,
            "status": "unknown",
            "reason": "No GitHub check runs were found.",
        }

    if any(
        check["conclusion"] in {"failure", "timed_out", "cancelled", "action_required"}
        for check in checks
    ):
        return {
            "passed": False,
            "status": "failed",
            "reason": "At least one check did not pass.",
        }

    if any(
        check["status"] != "completed" or check["conclusion"] is None
        for check in checks
    ):
        return {
            "passed": False,
            "status": "pending",
            "reason": "Some checks have not completed.",
        }

    if all(check["conclusion"] == "success" for check in checks):
        return {
            "passed": True,
            "status": "passed",
            "reason": "All reported check runs succeeded.",
        }

    return {
        "passed": False,
        "status": "unknown",
        "reason": "Some checks have non-success conclusions.",
    }