"""Read-only webhook worker tests using mocked GitHub analysis."""

from unittest.mock import MagicMock, patch
from uuid import uuid4

import pytest

from shipyard_devops_agent.webhook_jobs import WebhookJobStore
from shipyard_devops_agent.webhook_worker import process_one

REPOSITORY = "vikramv786/shipyard-target-demo"


def make_store(tmp_path):
    return WebhookJobStore(tmp_path / "worker.db")


def enqueue(store, event="pull_request", repository=REPOSITORY):
    delivery = str(uuid4())
    store.enqueue(
        delivery_id=delivery,
        event_name=event,
        action="opened" if event == "pull_request" else "completed",
        repository=repository,
        subject_number=10,
    )
    return delivery


def sample_report():
    return {
        "repository": REPOSITORY,
        "pr_number": 10,
        "head_sha": "a" * 40,
        "ci": {"status": "passed"},
        "policy": {"decision": "require_approval"},
        "review_findings": [
            {
                "category": "prompt_injection",
                "severity": "high",
                "message": "Sensitive example text must not persist",
            }
        ],
        "review_complete": True,
        "dry_run": True,
        "github_writes_performed": False,
    }


def test_idle_queue(tmp_path):
    store = make_store(tmp_path)
    result = process_one(
        store,
        reader=MagicMock(),
        allowed_repository=REPOSITORY,
    )
    assert result == {"status": "idle"}


def test_processes_pr_and_saves_sanitized_summary(tmp_path):
    store = make_store(tmp_path)
    delivery = enqueue(store)
    reader = MagicMock()

    with patch(
        "shipyard_devops_agent.webhook_worker.analyze_pull_request",
        return_value=sample_report(),
    ) as analyze:
        result = process_one(
            store,
            reader=reader,
            allowed_repository=REPOSITORY,
        )

    assert result["status"] == "completed"
    assert store.get_job(delivery)["status"] == "completed"

    summary = store.get_result(delivery)
    assert summary["policy_decision"] == "require_approval"
    assert summary["finding_categories"] == ["prompt_injection"]
    assert "Sensitive example text" not in str(summary)
    assert summary["github_writes_performed"] is False

    analyze.assert_called_once_with(
        reader,
        REPOSITORY,
        10,
        required_checks=["lint", "test"],
    )


def test_skips_workflow_jobs(tmp_path):
    store = make_store(tmp_path)
    delivery = enqueue(store, event="workflow_run")

    result = process_one(
        store,
        reader=MagicMock(),
        allowed_repository=REPOSITORY,
    )

    assert result["status"] == "idle"
    assert store.get_job(delivery)["status"] == "pending"


def test_disallowed_repository_never_reaches_reader(tmp_path):
    store = make_store(tmp_path)
    delivery = enqueue(store, repository="untrusted/repo")
    reader = MagicMock()

    result = process_one(
        store,
        reader=reader,
        allowed_repository=REPOSITORY,
    )

    assert result["status"] == "failed"
    assert store.get_job(delivery)["status"] == "failed"
    reader.assert_not_called()


def test_analysis_failure_is_sanitized(tmp_path):
    store = make_store(tmp_path)
    delivery = enqueue(store)

    with patch(
        "shipyard_devops_agent.webhook_worker.analyze_pull_request",
        side_effect=RuntimeError("token=secret-do-not-store"),
    ):
        result = process_one(
            store,
            reader=MagicMock(),
            allowed_repository=REPOSITORY,
        )

    assert result["status"] == "failed"
    assert store.get_job(delivery)["last_error"] == (
        "Read-only analysis failed"
    )
    assert store.get_result(delivery) is None


def test_missing_allowlist_fails_before_claim(tmp_path, monkeypatch):
    store = make_store(tmp_path)
    delivery = enqueue(store)
    monkeypatch.delenv("SHIPYARD_ALLOWED_REPOSITORY", raising=False)

    with pytest.raises(ValueError):
        process_one(store, reader=MagicMock())

    assert store.get_job(delivery)["status"] == "pending"


def test_lost_lease_does_not_save_result(tmp_path):
    store = make_store(tmp_path)
    delivery = enqueue(store)

    with patch(
        "shipyard_devops_agent.webhook_worker.analyze_pull_request",
        return_value=sample_report(),
    ), patch.object(
        store,
        "save_result_and_complete",
        return_value=False,
    ):
        result = process_one(
            store,
            reader=MagicMock(),
            allowed_repository=REPOSITORY,
        )

    assert result["status"] == "lease_lost"
    assert store.get_result(delivery) is None


def test_old_attempt_cannot_overwrite_new_result(tmp_path):
    store = make_store(tmp_path)
    delivery = enqueue(store)

    first = store.claim_next(now=1000, lease_seconds=30)
    second = store.claim_next(now=1031, lease_seconds=300)

    assert first["attempts"] == 1
    assert second["attempts"] == 2

    stale = store.save_result_and_complete(
        delivery,
        expected_attempt=1,
        summary={"policy_decision": "allow"},
    )

    assert stale is False
    assert store.get_result(delivery) is None


def test_event_filter_claims_only_pull_requests(tmp_path):
    store = make_store(tmp_path)
    workflow = enqueue(store, event="workflow_run")
    pull_request = enqueue(store)

    claimed = store.claim_next(event_name="pull_request")

    assert claimed["delivery_id"] == pull_request
    assert store.get_job(workflow)["status"] == "pending"
