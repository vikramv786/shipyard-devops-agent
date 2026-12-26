"""Tests for the controlled webhook worker CLI."""

import json
import sys
from unittest.mock import patch
from uuid import uuid4

import pytest

from shipyard_devops_agent.cli import main
from shipyard_devops_agent.webhook_jobs import WebhookJobStore

REPOSITORY = "vikramv786/shipyard-target-demo"


def invoke(monkeypatch, *arguments):
    monkeypatch.setattr(
        sys,
        "argv",
        ["shipyard", *arguments],
    )
    return main()


def test_worker_idle(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv(
        "SHIPYARD_DATABASE_PATH",
        str(tmp_path / "queue.db"),
    )
    monkeypatch.setenv("SHIPYARD_ALLOWED_REPOSITORY", REPOSITORY)

    assert invoke(monkeypatch, "worker-once", "--dry-run") == 0
    assert json.loads(capsys.readouterr().out) == {"status": "idle"}


def test_worker_requires_dry_run(monkeypatch):
    with pytest.raises(SystemExit):
        invoke(monkeypatch, "worker-once")


def test_worker_requires_allowlist(tmp_path, monkeypatch):
    monkeypatch.setenv(
        "SHIPYARD_DATABASE_PATH",
        str(tmp_path / "queue.db"),
    )
    monkeypatch.delenv("SHIPYARD_ALLOWED_REPOSITORY", raising=False)

    with pytest.raises(SystemExit):
        invoke(monkeypatch, "worker-once", "--dry-run")


def test_worker_processes_queued_pr(tmp_path, monkeypatch, capsys):
    database = tmp_path / "queue.db"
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

    report = {
        "repository": REPOSITORY,
        "pr_number": 10,
        "head_sha": "a" * 40,
        "ci": {"status": "passed"},
        "policy": {"decision": "require_approval"},
        "review_findings": [],
        "review_complete": True,
    }

    with patch(
        "shipyard_devops_agent.webhook_worker.analyze_pull_request",
        return_value=report,
    ), patch(
        "shipyard_devops_agent.webhook_worker.GitHubReader.from_environment"
    ):
        assert invoke(
            monkeypatch, "worker-once", "--dry-run"
        ) == 0

    output = json.loads(capsys.readouterr().out)
    assert output["status"] == "completed"
    assert store.get_job(delivery)["status"] == "completed"


def test_job_status_returns_summary(tmp_path, monkeypatch, capsys):
    database = tmp_path / "queue.db"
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

    assert invoke(
        monkeypatch, "job-status", "--delivery-id", delivery
    ) == 0

    output = json.loads(capsys.readouterr().out)
    assert output["status"] == "found"
    assert output["job"]["status"] == "pending"
    assert output["result"] is None


def test_job_status_rejects_bad_uuid(monkeypatch):
    with pytest.raises(SystemExit):
        invoke(
            monkeypatch,
            "job-status",
            "--delivery-id",
            "not-a-uuid",
        )


def test_retry_failed_job(tmp_path, monkeypatch, capsys):
    database = tmp_path / "queue.db"
    store = WebhookJobStore(database)
    delivery = str(uuid4())

    store.enqueue(
        delivery_id=delivery,
        event_name="pull_request",
        action="opened",
        repository=REPOSITORY,
        subject_number=10,
    )

    claimed = store.claim_next()
    store.fail(
        delivery,
        expected_attempt=claimed["attempts"],
        reason="Test failure",
    )

    monkeypatch.setenv("SHIPYARD_DATABASE_PATH", str(database))

    assert invoke(
        monkeypatch,
        "job-retry",
        "--delivery-id",
        delivery,
        "--dry-run",
    ) == 0

    output = json.loads(capsys.readouterr().out)
    assert output["status"] == "requeued"
    assert store.get_job(delivery)["status"] == "pending"


def test_retry_requires_dry_run(monkeypatch):
    with pytest.raises(SystemExit):
        invoke(
            monkeypatch,
            "job-retry",
            "--delivery-id",
            str(uuid4()),
        )
