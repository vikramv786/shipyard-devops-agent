"""Integration tests for PR analysis with required checks."""

from unittest.mock import MagicMock

from shipyard_devops_agent.pr_analysis import analyze_pull_request


def make_reader():
    reader = MagicMock()

    reader.get_pull_request.return_value = {
        "repository": "owner/repo",
        "number": 42,
        "title": "Documentation update",
        "body": "Documentation change",
        "state": "open",
        "draft": False,
        "head_sha": "abc123",
        "base_branch": "main",
        "changed_files": 1,
        "additions": 2,
        "deletions": 0,
        "mergeable": True,
    }

    reader.get_changed_files.return_value = [
        {
            "filename": "README.md",
            "status": "modified",
            "additions": 2,
            "deletions": 0,
            "patch": "+Documentation update",
        }
    ]

    reader.get_ci_checks.return_value = [
        {
            "name": "lint",
            "status": "completed",
            "conclusion": "success",
        },
        {
            "name": "test",
            "status": "completed",
            "conclusion": "success",
        },
    ]

    return reader


def test_expected_checks_allow_preliminary_review():
    reader = make_reader()

    report = analyze_pull_request(
        reader,
        "owner/repo",
        42,
        required_checks=["lint", "test"],
    )

    assert report["merge_safety"]["passed"] is True
    assert report["policy"]["decision"] == "require_approval"
    assert report["github_writes_performed"] is False


def test_missing_required_check_denies():
    reader = make_reader()

    report = analyze_pull_request(
        reader,
        "owner/repo",
        42,
        required_checks=["lint", "test", "security"],
    )

    assert report["merge_safety"]["passed"] is False
    assert report["policy"]["decision"] == "deny"


def test_stale_sha_denies():
    reader = make_reader()
    initial = reader.get_pull_request.return_value.copy()
    latest = initial.copy()
    latest["head_sha"] = "new456"
    reader.get_pull_request.side_effect = [initial, latest]

    report = analyze_pull_request(
        reader,
        "owner/repo",
        42,
        required_checks=["lint", "test"],
    )

    assert report["merge_safety"]["is_stale"] is True
    assert report["policy"]["decision"] == "deny"
