"""Verify authenticated webhook receipt creates durable jobs."""

import hashlib
import hmac
import json
from uuid import uuid4

from fastapi.testclient import TestClient

from shipyard_devops_agent.webhook import app
from shipyard_devops_agent.webhook_jobs import WebhookJobStore

client = TestClient(app)


def test_signed_pr_creates_pending_job(monkeypatch, tmp_path):
    database = tmp_path / "integration.db"
    secret = "integration-test-secret"
    delivery = str(uuid4())

    monkeypatch.setenv("GITHUB_WEBHOOK_SECRET", secret)
    monkeypatch.setenv("SHIPYARD_DATABASE_PATH", str(database))

    body = json.dumps({
        "action": "opened",
        "number": 10,
        "repository": {
            "full_name": "vikramv786/shipyard-target-demo"
        },
        "pull_request": {"number": 10},
    }).encode()

    signature = hmac.new(
        secret.encode(),
        body,
        hashlib.sha256,
    ).hexdigest()

    headers = {
        "X-GitHub-Event": "pull_request",
        "X-GitHub-Delivery": delivery,
        "X-Hub-Signature-256": f"sha256={signature}",
    }

    response = client.post(
        "/webhook/github",
        content=body,
        headers=headers,
    )

    assert response.status_code == 200
    assert response.json() == {"status": "accepted"}

    store = WebhookJobStore(database)
    job = store.get_job(delivery)

    assert job["status"] == "pending"
    assert job["repository"] == "vikramv786/shipyard-target-demo"
    assert job["subject_number"] == 10

    duplicate = client.post(
        "/webhook/github",
        content=body,
        headers=headers,
    )

    assert duplicate.json() == {"status": "duplicate"}
    assert store.get_job(delivery)["attempts"] == 0
