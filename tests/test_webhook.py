"""End-to-end tests for the authenticated GitHub webhook endpoint."""

import hashlib
import hmac
import json
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from shipyard_devops_agent.webhook import MAX_WEBHOOK_BYTES, app

client = TestClient(app)
SECRET = "dummy-test-secret"


def signed_headers(body, event="pull_request", delivery=None):
    digest = hmac.new(
        SECRET.encode(),
        body,
        hashlib.sha256,
    ).hexdigest()
    return {
        "X-GitHub-Event": event,
        "X-Hub-Signature-256": f"sha256={digest}",
        "X-GitHub-Delivery": delivery or str(uuid4()),
    }


def pr_payload(action="opened"):
    return {
        "action": action,
        "number": 10,
        "repository": {"full_name": "vikramv786/shipyard-target-demo"},
        "pull_request": {"number": 10},
    }


def post_signed(payload, event="pull_request", delivery=None):
    body = json.dumps(payload).encode()
    return client.post(
        "/webhook/github",
        content=body,
        headers=signed_headers(body, event, delivery),
    )


@pytest.fixture(autouse=True)
def webhook_environment(monkeypatch, tmp_path):
    monkeypatch.setenv("GITHUB_WEBHOOK_SECRET", SECRET)
    monkeypatch.setenv(
        "SHIPYARD_DATABASE_PATH",
        str(tmp_path / "deliveries.db"),
    )


def test_health_endpoint():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_rejects_unsigned_request():
    response = client.post(
        "/webhook/github",
        content=json.dumps(pr_payload()).encode(),
        headers={"X-GitHub-Event": "pull_request"},
    )
    assert response.status_code == 401


def test_accepts_valid_pull_request():
    response = post_signed(pr_payload())
    assert response.status_code == 200
    assert response.json() == {"status": "accepted"}


def test_rejects_missing_delivery_id():
    body = json.dumps(pr_payload()).encode()
    headers = signed_headers(body)
    del headers["X-GitHub-Delivery"]

    response = client.post(
        "/webhook/github",
        content=body,
        headers=headers,
    )
    assert response.status_code == 400
    assert response.json()["detail"] == "Invalid webhook delivery ID"


def test_rejects_duplicate_delivery():
    delivery = str(uuid4())
    first = post_signed(pr_payload(), delivery=delivery)
    second = post_signed(pr_payload(), delivery=delivery)

    assert first.json() == {"status": "accepted"}
    assert second.json() == {"status": "duplicate"}


def test_rejects_unsupported_event():
    response = post_signed(pr_payload(), event="push")
    assert response.status_code == 400
    assert response.json()["detail"] == "Unsupported GitHub event"


@pytest.mark.parametrize(
    "payload",
    [
        [],
        "hello",
        None,
        {},
        {"action": "opened"},
        {
            "action": "opened",
            "number": True,
            "repository": {"full_name": "owner/repo"},
            "pull_request": {"number": True},
        },
        {
            "action": "opened",
            "number": 1,
            "repository": {"full_name": "owner/repo"},
            "pull_request": {"number": 2},
        },
    ],
)
def test_rejects_invalid_payload_structure(payload):
    response = post_signed(payload)
    assert response.status_code == 400
    assert response.json()["detail"] == "Invalid GitHub event payload"


def test_ignores_unsupported_action():
    response = post_signed(pr_payload(action="closed"))
    assert response.status_code == 200
    assert response.json() == {"status": "ignored"}


def test_accepts_completed_workflow_run():
    response = post_signed(
        {
            "action": "completed",
            "repository": {"full_name": "owner/repo"},
            "workflow_run": {"id": 12345},
        },
        event="workflow_run",
    )
    assert response.status_code == 200
    assert response.json() == {"status": "accepted"}


def test_ignores_other_workflow_actions():
    response = post_signed(
        {
            "action": "requested",
            "repository": {"full_name": "owner/repo"},
            "workflow_run": {"id": 12345},
        },
        event="workflow_run",
    )
    assert response.json() == {"status": "ignored"}


def test_rejects_oversized_payload():
    body = b"x" * (MAX_WEBHOOK_BYTES + 1)
    response = client.post(
        "/webhook/github",
        content=body,
        headers=signed_headers(body),
    )
    assert response.status_code == 413


def test_rejects_tampered_payload():
    original = json.dumps(pr_payload()).encode()
    tampered = json.dumps(pr_payload(action="closed")).encode()

    response = client.post(
        "/webhook/github",
        content=tampered,
        headers=signed_headers(original),
    )
    assert response.status_code == 401
