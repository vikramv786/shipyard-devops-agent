"""Additional tests for job-specific logs and retry evidence."""

import json
from unittest.mock import patch

import pytest

from shipyard_devops_agent.ci_evidence import (
    triage_pull_request,
    validate_retry_evidence,
)


def test_job_specific_logs_are_classified_separately():
    responses = [
        json.dumps({"headRefOid": "abc123", "state": "OPEN"}),
        json.dumps([{
            "databaseId": 123,
            "headSha": "abc123",
            "status": "completed",
            "conclusion": "failure",
            "workflowName": "CI",
        }]),
        json.dumps({"jobs": [
            {"databaseId": 10, "name": "lint", "conclusion": "failure"},
            {"databaseId": 20, "name": "test", "conclusion": "failure"},
        ]}),
        "ruff check .\nF401 unused import",
        "AssertionError\ntests/test_example.py:8",
    ]

    with patch(
        "shipyard_devops_agent.ci_evidence.run_gh",
        side_effect=responses,
    ) as mock_gh:
        report = triage_pull_request("owner/repo", 3)

    assert [f["category"] for f in report["findings"]] == [
        "lint",
        "test_assertion",
    ]
    assert report["findings"][0]["job_id"] == 10
    assert report["findings"][1]["job_id"] == 20
    assert mock_gh.call_args_list[3].args == (
        "run", "view", "--job", "10",
        "--repo", "owner/repo", "--log",
    )


def test_controlled_retry_is_not_github_verified():
    evidence = {
        "head_sha": "abc123",
        "test_file": "tests/test_c2_flaky.py",
        "attempts": [{"exit_code": 1}, {"exit_code": 0}],
    }

    result = validate_retry_evidence(evidence, "abc123")

    assert result["status"] == "state_dependent_retry_observed"
    assert result["github_verified"] is False


def test_retry_sha_mismatch_is_rejected():
    evidence = {
        "head_sha": "old",
        "test_file": "tests/test_c2_flaky.py",
        "attempts": [{"exit_code": 1}, {"exit_code": 0}],
    }

    with pytest.raises(ValueError, match="SHA"):
        validate_retry_evidence(evidence, "new")


def test_two_failures_are_not_a_successful_retry():
    evidence = {
        "head_sha": "abc123",
        "test_file": "tests/test_c2_flaky.py",
        "attempts": [{"exit_code": 1}, {"exit_code": 1}],
    }

    with pytest.raises(ValueError, match="exit codes"):
        validate_retry_evidence(evidence, "abc123")
