"""Tests for signed but invalid webhook JSON."""

import hashlib
import hmac
from uuid import uuid4

from fastapi.testclient import TestClient

from shipyard_devops_agent.webhook import app

client = TestClient(app)


def test_webhook_rejects_invalid_json(monkeypatch, tmp_path):
    secret = "dummy-test-secret"
    payload = b'{"action": invalid-json}'

    monkeypatch.setenv("GITHUB_WEBHOOK_SECRET", secret)
    monkeypatch.setenv(
        "SHIPYARD_DATABASE_PATH",
        str(tmp_path / "invalid-json.db"),
    )

    signature = hmac.new(
        secret.encode("utf-8"),
        payload,
        hashlib.sha256,
    ).hexdigest()

    response = client.post(
        "/webhook/github",
        content=payload,
        headers={
            "X-GitHub-Event": "pull_request",
            "X-Hub-Signature-256": f"sha256={signature}",
            "X-GitHub-Delivery": str(uuid4()),
        },
    )

    assert response.status_code == 400
    assert response.json() == {"detail": "Invalid JSON payload"}
