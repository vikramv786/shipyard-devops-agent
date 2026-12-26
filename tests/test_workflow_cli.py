"""Tests for the workflow-once command."""

import json
import sys
from unittest.mock import patch
from uuid import uuid4

import pytest

from shipyard_devops_agent.cli import main
from shipyard_devops_agent.webhook_jobs import WebhookJobStore

REPOSITORY = "vikramv786/shipyard-target-demo"


def invoke(monkeypatch, *arguments):
    monkeypatch.setattr(sys, "argv", ["shipyard", *arguments])
    return main()


def test_workflow_cli_requires_dry_run(monkeypatch):
    with pytest.raises(SystemExit):
        invoke(monkeypatch, "workflow-once")


def test_workflow_cli_requires_allowlist(tmp_path, monkeypatch):
    monkeypatch.setenv(
        "SHIPYARD_DATABASE_PATH",
        str(tmp_path / "jobs.db"),
    )
    monkeypatch.delenv("SHIPYARD_ALLOWED_REPOSITORY", raising=False)

    with pytest.raises(SystemExit):
        invoke(monkeypatch, "workflow-once", "--dry-run")


def test_workflow_cli_idle(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv(
        "SHIPYARD_DATABASE_PATH",
        str(tmp_path / "jobs.db"),
    )
    monkeypatch.setenv("SHIPYARD_ALLOWED_REPOSITORY", REPOSITORY)

    assert invoke(monkeypatch, "workflow-once", "--dry-run") == 0

    output = json.loads(capsys.readouterr().out)
    assert output == {"status": "idle"}


def test_workflow_cli_processes_one_run(tmp_path, monkeypatch, capsys):
    database = tmp_path / "jobs.db"
    store = WebhookJobStore(database)
    delivery = str(uuid4())

    store.enqueue(
        delivery_id=delivery,
        event_name="workflow_run",
        action="completed",
        repository=REPOSITORY,
        subject_number=12345,
    )

    monkeypatch.setenv("SHIPYARD_DATABASE_PATH", str(database))
    monkeypatch.setenv("SHIPYARD_ALLOWED_REPOSITORY", REPOSITORY)

    report = {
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

    with patch(
        "shipyard_devops_agent.workflow_worker.triage_workflow_run",
        return_value=report,
    ) as mocked:
        assert invoke(
            monkeypatch, "workflow-once", "--dry-run"
        ) == 0

    output = json.loads(capsys.readouterr().out)

    assert output["status"] == "completed"
    assert output["delivery_id"] == delivery
    assert store.get_job(delivery)["status"] == "completed"
    assert store.get_result(delivery)["failed_job_count"] == 1

    mocked.assert_called_once_with(REPOSITORY, 12345)


def test_workflow_cli_leaves_pr_jobs_pending(
    tmp_path, monkeypatch, capsys
):
    database = tmp_path / "jobs.db"
    store = WebhookJobStore(database)
    delivery = str(uuid4())

    store.enqueue(
        delivery_id=delivery,
        event_name="pull_request",
        action="opened",
        repository=REPOSITORY,
        subject_number=10,
    )

    monkeypatch.setenv("SHIPYARD_DATABASE_PATH", str(database))
    monkeypatch.setenv("SHIPYARD_ALLOWED_REPOSITORY", REPOSITORY)

    with patch(
        "shipyard_devops_agent.workflow_worker.triage_workflow_run"
    ) as mocked:
        assert invoke(
            monkeypatch, "workflow-once", "--dry-run"
        ) == 0

    assert json.loads(capsys.readouterr().out) == {"status": "idle"}
    assert store.get_job(delivery)["status"] == "pending"
    mocked.assert_not_called()


def test_workflow_cli_rejects_wrong_repository(
    tmp_path, monkeypatch, capsys
):
    database = tmp_path / "jobs.db"
    store = WebhookJobStore(database)
    delivery = str(uuid4())

    store.enqueue(
        delivery_id=delivery,
        event_name="workflow_run",
        action="completed",
        repository="another/repository",
        subject_number=12345,
    )

    monkeypatch.setenv("SHIPYARD_DATABASE_PATH", str(database))
    monkeypatch.setenv("SHIPYARD_ALLOWED_REPOSITORY", REPOSITORY)

    with patch(
        "shipyard_devops_agent.workflow_worker.triage_workflow_run"
    ) as mocked:
        assert invoke(
            monkeypatch, "workflow-once", "--dry-run"
        ) == 0

    output = json.loads(capsys.readouterr().out)

    assert output["status"] == "failed"
    assert store.get_job(delivery)["status"] == "failed"
    mocked.assert_not_called()
