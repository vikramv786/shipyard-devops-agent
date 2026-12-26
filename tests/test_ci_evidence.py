"""Tests for read-only CI failure triage."""

import json
from unittest.mock import patch

from shipyard_devops_agent.ci_evidence import (
    classify_failure,
    triage_pull_request,
)


def test_type_error_classification():
    log = (
        "E TypeError: calculate_total() takes 1 positional argument\n"
        "tests/test_c1_broken.py:8: TypeError"
    )
    result = classify_failure(log)
    assert result["category"] == "test_api_error"
    assert result["location"] == {
        "file": "tests/test_c1_broken.py",
        "line": 8,
    }


def test_assertion_classification():
    result = classify_failure(
        "AssertionError\nFAILED tests/test_example.py:12"
    )
    assert result["category"] == "test_assertion"


def test_import_classification():
    result = classify_failure("ModuleNotFoundError: No module named 'x'")
    assert result["category"] == "dependency_or_import"


def test_timeout_classification():
    result = classify_failure("TimeoutError: operation timed out")
    assert result["category"] == "timeout"


def test_unknown_classification():
    result = classify_failure("Process exited unexpectedly")
    assert result["category"] == "unknown"


def test_path_traversal_not_reported():
    result = classify_failure("TypeError: bad\nsrc/../secret.py:1")
    assert result["location"] is None


def test_realistic_triage_with_mocked_github_cli():
    pr = {"headRefOid": "abc123", "state": "OPEN"}
    runs = [{
        "databaseId": 12345,
        "headSha": "abc123",
        "status": "completed",
        "conclusion": "failure",
        "workflowName": "Shipyard Target CI",
    }]
    jobs = {"jobs": [{
        "name": "test",
        "databaseId": 67890,
        "conclusion": "failure",
    }]}

    responses = [
        json.dumps(pr),
        json.dumps(runs),
        json.dumps(jobs),
        "TypeError: wrong arguments\ntests/test_c1_broken.py:8",
    ]

    with patch(
        "shipyard_devops_agent.ci_evidence.run_gh",
        side_effect=responses,
    ):
        report = triage_pull_request("owner/repo", 2)

    assert report["failed_runs_found"] == 1
    assert report["findings"][0]["job"] == "test"
    assert report["findings"][0]["category"] == "test_api_error"
    assert report["github_writes_performed"] is False


def test_no_failed_runs():
    responses = [
        json.dumps({"headRefOid": "abc123", "state": "OPEN"}),
        json.dumps([]),
    ]

    with patch(
        "shipyard_devops_agent.ci_evidence.run_gh",
        side_effect=responses,
    ):
        report = triage_pull_request("owner/repo", 1)

    assert report["findings"] == []
    assert report["failed_runs_found"] == 0

