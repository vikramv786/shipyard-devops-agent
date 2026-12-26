"""End-to-end tests from signed HTTP delivery through durable results."""

import hashlib
import hmac
import json
from unittest.mock import MagicMock, patch
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from shipyard_devops_agent.webhook import app
from shipyard_devops_agent.webhook_jobs import WebhookJobStore
from shipyard_devops_agent.webhook_worker import process_one
from shipyard_devops_agent.workflow_worker import process_workflow_one

REPOSITORY = "vikramv786/shipyard-target-demo"
SECRET = "integration-test-webhook-secret"
SENSITIVE = "SENSITIVE_EXAMPLE_MUST_NOT_PERSIST"


@pytest.fixture
def environment(tmp_path, monkeypatch):
    database = tmp_path / "integration.db"
    monkeypatch.setenv("GITHUB_WEBHOOK_SECRET", SECRET)
    monkeypatch.setenv("SHIPYARD_DATABASE_PATH", str(database))
    monkeypatch.setenv("SHIPYARD_ALLOWED_REPOSITORY", REPOSITORY)
    return database


def signed_post(client, payload, *, event="pull_request", delivery=None):
    body = json.dumps(payload, sort_keys=True).encode("utf-8")
    digest = hmac.new(
        SECRET.encode("utf-8"),
        body,
        hashlib.sha256,
    ).hexdigest()
    delivery_id = delivery or str(uuid4())

    response = client.post(
        "/webhook/github",
        content=body,
        headers={
            "X-GitHub-Event": event,
            "X-GitHub-Delivery": delivery_id,
            "X-Hub-Signature-256": f"sha256={digest}",
        },
    )
    return response, delivery_id


def pr_payload(*, action="opened", repository=REPOSITORY):
    return {
        "action": action,
        "number": 10,
        "repository": {"full_name": repository},
        "pull_request": {"number": 10},
    }


def workflow_payload(
    *, action="completed", repository=REPOSITORY, run_id=12345
):
    return {
        "action": action,
        "repository": {"full_name": repository},
        "workflow_run": {"id": run_id},
    }


def pr_report():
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
                "message": SENSITIVE,
            },
        ],
        "review_complete": True,
        "dry_run": True,
        "github_writes_performed": False,
    }


def workflow_report():
    return {
        "repository": REPOSITORY,
        "workflow_run_id": 12345,
        "head_sha": "b" * 40,
        "run_conclusion": "failure",
        "failed_job_count": 1,
        "failure_categories": ["test_assertion"],
        "triage_status": "failures_identified",
        "raw_logs": SENSITIVE,
        "dry_run": True,
        "github_writes_performed": False,
    }


def test_signed_pr_delivery_through_worker(environment):
    with TestClient(app) as client:
        response, delivery = signed_post(client, pr_payload())

    assert response.status_code == 200
    assert response.json() == {"status": "accepted"}

    store = WebhookJobStore(environment)
    assert store.get_job(delivery)["status"] == "pending"

    reader = MagicMock()
    with patch(
        "shipyard_devops_agent.webhook_worker.analyze_pull_request",
        return_value=pr_report(),
    ) as analyze:
        outcome = process_one(
            store,
            reader=reader,
            allowed_repository=REPOSITORY,
        )

    assert outcome == {"status": "completed", "delivery_id": delivery}
    assert store.get_job(delivery)["status"] == "completed"

    summary = WebhookJobStore(environment).get_result(delivery)
    assert summary["pr_number"] == 10
    assert summary["policy_decision"] == "require_approval"
    assert summary["finding_categories"] == ["prompt_injection"]
    assert summary["dry_run"] is True
    assert summary["github_writes_performed"] is False
    assert SENSITIVE not in json.dumps(summary)

    analyze.assert_called_once_with(
        reader,
        REPOSITORY,
        10,
        required_checks=["lint", "test"],
    )


def test_signed_workflow_delivery_through_worker(environment):
    with TestClient(app) as client:
        response, delivery = signed_post(
            client,
            workflow_payload(),
            event="workflow_run",
        )

    assert response.status_code == 200
    assert response.json() == {"status": "accepted"}

    store = WebhookJobStore(environment)
    assert store.get_job(delivery)["subject_number"] == 12345

    with patch(
        "shipyard_devops_agent.workflow_worker.triage_workflow_run",
        return_value=workflow_report(),
    ) as triage:
        outcome = process_workflow_one(
            store,
            allowed_repository=REPOSITORY,
        )

    assert outcome == {"status": "completed", "delivery_id": delivery}
    assert store.get_job(delivery)["status"] == "completed"

    summary = WebhookJobStore(environment).get_result(delivery)
    assert summary["workflow_run_id"] == 12345
    assert summary["failure_categories"] == ["test_assertion"]
    assert summary["github_writes_performed"] is False
    assert SENSITIVE not in json.dumps(summary)

    triage.assert_called_once_with(REPOSITORY, 12345)


def test_duplicate_delivery_does_not_create_second_job(environment):
    delivery = str(uuid4())

    with TestClient(app) as client:
        first, _ = signed_post(
            client,
            pr_payload(),
            delivery=delivery,
        )
        second, _ = signed_post(
            client,
            pr_payload(),
            delivery=delivery,
        )

    assert first.json() == {"status": "accepted"}
    assert second.json() == {"status": "duplicate"}

    store = WebhookJobStore(environment)
    assert store.get_job(delivery)["status"] == "pending"
    assert store.get_job(delivery)["attempts"] == 0


def test_tampered_signature_does_not_enqueue(environment):
    original = json.dumps(pr_payload(), sort_keys=True).encode()
    changed = json.dumps(
        pr_payload(action="closed"),
        sort_keys=True,
    ).encode()

    digest = hmac.new(
        SECRET.encode(),
        original,
        hashlib.sha256,
    ).hexdigest()
    delivery = str(uuid4())

    with TestClient(app) as client:
        response = client.post(
            "/webhook/github",
            content=changed,
            headers={
                "X-GitHub-Event": "pull_request",
                "X-GitHub-Delivery": delivery,
                "X-Hub-Signature-256": f"sha256={digest}",
            },
        )

    assert response.status_code == 401
    assert WebhookJobStore(environment).get_job(delivery) is None


def test_disallowed_pr_repository_never_reaches_analyzer(environment):
    with TestClient(app) as client:
        response, delivery = signed_post(
            client,
            pr_payload(repository="untrusted/repository"),
        )

    assert response.json() == {"status": "accepted"}

    store = WebhookJobStore(environment)
    with patch(
        "shipyard_devops_agent.webhook_worker.analyze_pull_request"
    ) as analyze:
        outcome = process_one(
            store,
            reader=MagicMock(),
            allowed_repository=REPOSITORY,
        )

    assert outcome["status"] == "failed"
    assert store.get_job(delivery)["status"] == "failed"
    assert store.get_result(delivery) is None
    analyze.assert_not_called()


def test_disallowed_workflow_repository_never_reaches_triage(environment):
    with TestClient(app) as client:
        response, delivery = signed_post(
            client,
            workflow_payload(repository="untrusted/repository"),
            event="workflow_run",
        )

    assert response.json() == {"status": "accepted"}

    store = WebhookJobStore(environment)
    with patch(
        "shipyard_devops_agent.workflow_worker.triage_workflow_run"
    ) as triage:
        outcome = process_workflow_one(
            store,
            allowed_repository=REPOSITORY,
        )

    assert outcome["status"] == "failed"
    assert store.get_job(delivery)["status"] == "failed"
    assert store.get_result(delivery) is None
    triage.assert_not_called()


def test_ignored_action_records_delivery_without_job(environment):
    with TestClient(app) as client:
        response, delivery = signed_post(
            client,
            pr_payload(action="closed"),
        )
        duplicate, _ = signed_post(
            client,
            pr_payload(action="closed"),
            delivery=delivery,
        )

    assert response.json() == {"status": "ignored"}
    assert duplicate.json() == {"status": "duplicate"}

    store = WebhookJobStore(environment)
    assert store.get_job(delivery) is None
    assert process_one(
        store,
        reader=MagicMock(),
        allowed_repository=REPOSITORY,
    ) == {"status": "idle"}


def test_workers_process_only_their_event_type(environment):
    with TestClient(app) as client:
        pr_response, pr_delivery = signed_post(client, pr_payload())
        workflow_response, workflow_delivery = signed_post(
            client,
            workflow_payload(),
            event="workflow_run",
        )

    assert pr_response.json() == {"status": "accepted"}
    assert workflow_response.json() == {"status": "accepted"}

    store = WebhookJobStore(environment)

    with patch(
        "shipyard_devops_agent.workflow_worker.triage_workflow_run",
        return_value=workflow_report(),
    ):
        workflow_outcome = process_workflow_one(
            store,
            allowed_repository=REPOSITORY,
        )

    assert workflow_outcome["delivery_id"] == workflow_delivery
    assert store.get_job(pr_delivery)["status"] == "pending"

    with patch(
        "shipyard_devops_agent.webhook_worker.analyze_pull_request",
        return_value=pr_report(),
    ):
        pr_outcome = process_one(
            store,
            reader=MagicMock(),
            allowed_repository=REPOSITORY,
        )

    assert pr_outcome["delivery_id"] == pr_delivery
    assert store.get_job(pr_delivery)["status"] == "completed"
    assert store.get_job(workflow_delivery)["status"] == "completed"
    assert store.get_result(pr_delivery)["pr_number"] == 10
    assert store.get_result(workflow_delivery)["workflow_run_id"] == 12345


def test_worker_failure_does_not_persist_sensitive_error(environment):
    with TestClient(app) as client:
        response, delivery = signed_post(client, pr_payload())

    assert response.json() == {"status": "accepted"}

    store = WebhookJobStore(environment)

    with patch(
        "shipyard_devops_agent.webhook_worker.analyze_pull_request",
        side_effect=RuntimeError(SENSITIVE),
    ):
        outcome = process_one(
            store,
            reader=MagicMock(),
            allowed_repository=REPOSITORY,
        )

    assert outcome["status"] == "failed"
    assert store.get_job(delivery)["status"] == "failed"
    assert SENSITIVE not in json.dumps(store.get_job(delivery))
    assert store.get_result(delivery) is None


def test_missing_webhook_secret_rejects_delivery(
    environment, monkeypatch
):
    monkeypatch.delenv("GITHUB_WEBHOOK_SECRET")

    with TestClient(app) as client:
        response, delivery = signed_post(client, pr_payload())

    assert response.status_code == 401
    assert WebhookJobStore(environment).get_job(delivery) is None


def test_invalid_delivery_id_does_not_enqueue(environment):
    with TestClient(app) as client:
        response, _ = signed_post(
            client,
            pr_payload(),
            delivery="not-a-uuid",
        )

    assert response.status_code == 400
    assert response.json()["detail"] == "Invalid webhook delivery ID"
    assert WebhookJobStore(environment).get_job("not-a-uuid") is None


def test_malformed_signed_payload_does_not_enqueue(environment):
    delivery = str(uuid4())

    with TestClient(app) as client:
        response, _ = signed_post(
            client,
            {
                "action": "opened",
                "repository": {"full_name": REPOSITORY},
                "number": 10,
                "pull_request": {"number": 11},
            },
            delivery=delivery,
        )

    assert response.status_code == 400
    assert WebhookJobStore(environment).get_job(delivery) is None


def test_workflow_failure_does_not_persist_sensitive_error(environment):
    with TestClient(app) as client:
        response, delivery = signed_post(
            client,
            workflow_payload(),
            event="workflow_run",
        )

    assert response.json() == {"status": "accepted"}

    store = WebhookJobStore(environment)

    with patch(
        "shipyard_devops_agent.workflow_worker.triage_workflow_run",
        side_effect=RuntimeError(SENSITIVE),
    ):
        outcome = process_workflow_one(
            store,
            allowed_repository=REPOSITORY,
        )

    assert outcome["status"] == "failed"
    assert store.get_job(delivery)["status"] == "failed"
    assert SENSITIVE not in json.dumps(store.get_job(delivery))
    assert store.get_result(delivery) is None


def test_expired_lease_recovery_preserves_single_result(environment):
    with TestClient(app) as client:
        response, delivery = signed_post(client, pr_payload())

    assert response.json() == {"status": "accepted"}

    first_store = WebhookJobStore(environment)
    first_claim = first_store.claim_next(
        event_name="pull_request",
        now=1000,
        lease_seconds=30,
    )

    assert first_claim["delivery_id"] == delivery
    assert first_claim["attempts"] == 1

    recovered_store = WebhookJobStore(environment)

    with patch(
        "shipyard_devops_agent.webhook_worker.analyze_pull_request",
        return_value=pr_report(),
    ):
        outcome = process_one(
            recovered_store,
            reader=MagicMock(),
            allowed_repository=REPOSITORY,
        )

    assert outcome["status"] == "completed"
    assert recovered_store.get_job(delivery)["attempts"] == 2

    stale_write = first_store.save_result_and_complete(
        delivery,
        expected_attempt=1,
        summary={"policy_decision": "allow"},
    )

    assert stale_write is False
    assert recovered_store.get_result(delivery)["policy_decision"] == (
        "require_approval"
    )
