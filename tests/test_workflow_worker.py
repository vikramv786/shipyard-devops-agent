"""Tests for exact-run CI triage and workflow queue processing."""

import json
from unittest.mock import patch
from uuid import uuid4

import pytest

from shipyard_devops_agent.webhook_jobs import WebhookJobStore
from shipyard_devops_agent.workflow_triage import triage_workflow_run
from shipyard_devops_agent.workflow_worker import process_workflow_one

REPOSITORY = "vikramv786/shipyard-target-demo"


def make_store(tmp_path, event="workflow_run", repository=REPOSITORY):
    store = WebhookJobStore(tmp_path / "jobs.db")
    delivery = str(uuid4())
    store.enqueue(
        delivery_id=delivery,
        event_name=event,
        action="completed",
        repository=repository,
        subject_number=12345,
    )
    return store, delivery


def report():
    return {
        "repository": REPOSITORY,
        "workflow_run_id": 12345,
        "head_sha": "a" * 40,
        "run_conclusion": "failure",
        "failed_job_count": 1,
        "failure_categories": ["test_assertion"],
        "triage_status": "failures_identified",
        "dry_run": True,
        "github_writes_performed": False,
    }


def test_triage_exact_failed_run():
    run = {
        "databaseId": 12345,
        "headSha": "a" * 40,
        "status": "completed",
        "conclusion": "failure",
        "jobs": [
            {"databaseId": 77, "conclusion": "failure"},
            {"databaseId": 78, "conclusion": "success"},
        ],
    }

    with patch(
        "shipyard_devops_agent.workflow_triage.run_gh",
        side_effect=[
            json.dumps(run),
            "FAILED tests/test_app.py::test_example - AssertionError",
        ],
    ) as mocked:
        result = triage_workflow_run(REPOSITORY, 12345)

    assert result["failed_job_count"] == 1
    assert result["failure_categories"] == ["test_assertion"]
    assert result["github_writes_performed"] is False
    assert mocked.call_count == 2
    assert mocked.call_args.args == (
        "run", "view", "--job", "77",
        "--repo", REPOSITORY, "--log",
    )


def test_triage_rejects_wrong_run_id():
    run = {
        "databaseId": 99999,
        "headSha": "a" * 40,
        "status": "completed",
        "conclusion": "failure",
        "jobs": [],
    }

    with patch(
        "shipyard_devops_agent.workflow_triage.run_gh",
        return_value=json.dumps(run),
    ), pytest.raises(ValueError, match="identity mismatch"):
        triage_workflow_run(REPOSITORY, 12345)


def test_triage_rejects_incomplete_run():
    run = {
        "databaseId": 12345,
        "headSha": "a" * 40,
        "status": "in_progress",
        "conclusion": None,
        "jobs": [],
    }

    with patch(
        "shipyard_devops_agent.workflow_triage.run_gh",
        return_value=json.dumps(run),
    ), pytest.raises(ValueError, match="not completed"):
        triage_workflow_run(REPOSITORY, 12345)


def test_triage_success_has_no_failed_jobs():
    run = {
        "databaseId": 12345,
        "headSha": "a" * 40,
        "status": "completed",
        "conclusion": "success",
        "jobs": [{"databaseId": 78, "conclusion": "success"}],
    }

    with patch(
        "shipyard_devops_agent.workflow_triage.run_gh",
        return_value=json.dumps(run),
    ) as mocked:
        result = triage_workflow_run(REPOSITORY, 12345)

    assert result["failed_job_count"] == 0
    assert result["triage_status"] == "no_failed_jobs_identified"
    assert mocked.call_count == 1


def test_workflow_worker_idle(tmp_path):
    store = WebhookJobStore(tmp_path / "empty.db")
    assert process_workflow_one(
        store, allowed_repository=REPOSITORY
    ) == {"status": "idle"}


def test_workflow_worker_saves_sanitized_summary(tmp_path):
    store, delivery = make_store(tmp_path)

    with patch(
        "shipyard_devops_agent.workflow_worker.triage_workflow_run",
        return_value=report(),
    ):
        outcome = process_workflow_one(
            store, allowed_repository=REPOSITORY
        )

    assert outcome["status"] == "completed"
    assert store.get_job(delivery)["status"] == "completed"
    summary = store.get_result(delivery)
    assert summary["workflow_run_id"] == 12345
    assert summary["failure_categories"] == ["test_assertion"]
    assert "logs" not in summary


def test_workflow_worker_skips_pr_jobs(tmp_path):
    store, delivery = make_store(tmp_path, event="pull_request")

    with patch(
        "shipyard_devops_agent.workflow_worker.triage_workflow_run"
    ) as mocked:
        outcome = process_workflow_one(
            store, allowed_repository=REPOSITORY
        )

    assert outcome == {"status": "idle"}
    assert store.get_job(delivery)["status"] == "pending"
    mocked.assert_not_called()


def test_workflow_worker_rejects_other_repository(tmp_path):
    store, delivery = make_store(
        tmp_path, repository="another/repository"
    )

    with patch(
        "shipyard_devops_agent.workflow_worker.triage_workflow_run"
    ) as mocked:
        outcome = process_workflow_one(
            store, allowed_repository=REPOSITORY
        )

    assert outcome["status"] == "failed"
    assert store.get_job(delivery)["status"] == "failed"
    mocked.assert_not_called()


def test_workflow_worker_sanitizes_errors(tmp_path):
    store, delivery = make_store(tmp_path)

    with patch(
        "shipyard_devops_agent.workflow_worker.triage_workflow_run",
        side_effect=RuntimeError("SECRET_PRIVATE_LOG_TEXT"),
    ):
        outcome = process_workflow_one(
            store, allowed_repository=REPOSITORY
        )

    assert outcome["status"] == "failed"
    assert "SECRET_PRIVATE_LOG_TEXT" not in json.dumps(
        store.get_job(delivery)
    )


def test_workflow_worker_requires_allowlist_before_claim(tmp_path):
    store, delivery = make_store(tmp_path)

    with pytest.raises(ValueError):
        process_workflow_one(store, allowed_repository="")

    assert store.get_job(delivery)["status"] == "pending"
