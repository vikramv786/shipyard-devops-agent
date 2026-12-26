"""Tests for Shipyard's read-only GitHub client."""

from unittest.mock import MagicMock, patch

import pytest

from shipyard_devops_agent.github_reader import (
    GitHubReader,
    summarize_ci_checks,
)


def make_reader():
    """Create a reader with a mocked GitHub client."""
    with patch("shipyard_devops_agent.github_reader.Github") as github_class:
        reader = GitHubReader("fake-test-token")
        reader.client = github_class.return_value
        return reader


def test_reader_requires_token():
    with pytest.raises(ValueError):
        GitHubReader("")


def test_reader_reads_pr_metadata():
    reader = make_reader()

    pr = MagicMock()
    pr.number = 42
    pr.title = "Fix failing tests"
    pr.body = "PR description"
    pr.state = "open"
    pr.draft = False
    pr.head.sha = "abc123"
    pr.base.ref = "main"
    pr.changed_files = 2
    pr.additions = 10
    pr.deletions = 3
    pr.mergeable = True

    reader.client.get_repo.return_value.get_pull.return_value = pr

    result = reader.get_pull_request("owner/repo", 42)

    assert result["number"] == 42
    assert result["head_sha"] == "abc123"
    assert result["changed_files"] == 2
    assert result["title"] == "Fix failing tests"


def test_reader_reads_changed_files():
    reader = make_reader()

    changed_file = MagicMock()
    changed_file.filename = "src/app.py"
    changed_file.status = "modified"
    changed_file.additions = 3
    changed_file.deletions = 1
    changed_file.patch = "@@ -1 +1 @@\n-old\n+new"

    pr = reader.client.get_repo.return_value.get_pull.return_value
    pr.get_files.return_value = [changed_file]

    files = reader.get_changed_files("owner/repo", 42)

    assert len(files) == 1
    assert files[0]["filename"] == "src/app.py"
    assert "+new" in files[0]["patch"]


def test_reader_reads_ci_checks_for_sha():
    reader = make_reader()

    check = MagicMock()
    check.name = "pytest"
    check.status = "completed"
    check.conclusion = "success"
    check.html_url = "https://github.com/owner/repo/actions"

    repo = reader.client.get_repo.return_value
    repo.get_commit.return_value.get_check_runs.return_value = [check]

    checks = reader.get_ci_checks("owner/repo", "abc123")

    repo.get_commit.assert_called_once_with("abc123")
    assert checks[0]["name"] == "pytest"
    assert checks[0]["conclusion"] == "success"


@pytest.mark.parametrize(
    ("checks", "expected_status", "expected_passed"),
    [
        ([], "unknown", False),
        (
            [{"status": "completed", "conclusion": "success"}],
            "passed",
            True,
        ),
        (
            [{"status": "completed", "conclusion": "failure"}],
            "failed",
            False,
        ),
        (
            [{"status": "in_progress", "conclusion": None}],
            "pending",
            False,
        ),
        (
            [{"status": "completed", "conclusion": "neutral"}],
            "unknown",
            False,
        ),
    ],
)
def test_ci_summary(checks, expected_status, expected_passed):
    result = summarize_ci_checks(checks)

    assert result["status"] == expected_status
    assert result["passed"] is expected_passed