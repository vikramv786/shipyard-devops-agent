import hashlib
import hmac

from fastapi.testclient import TestClient

from shipyard_devops_agent.webhook import app

client = TestClient(app)


def test_health_endpoint():
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}

def test_webhook_rejects_unsigned_request(monkeypatch):
    monkeypatch.setenv("GITHUB_WEBHOOK_SECRET", "dummy-test-secret")

    response = client.post(
        "/webhook/github",
        content=b'{"action":"opened"}',
        headers={"X-GitHub-Event": "pull_request"},
    )

    assert response.status_code == 401
    assert response.json() == {"detail": "Invalid webhook signature"}

def test_webhook_accepts_valid_signature(monkeypatch):
    secret = "dummy-test-secret"
    payload = b'{"action":"opened"}'

    monkeypatch.setenv("GITHUB_WEBHOOK_SECRET", secret)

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
        },
    )

    assert response.status_code == 200
    assert response.json() == {"status": "accepted"}