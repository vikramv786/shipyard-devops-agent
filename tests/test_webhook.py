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

def test_webhook_accepts_valid_signature(monkeypatch, tmp_path):
    secret = "dummy-test-secret"
    payload = b'{"action":"opened"}'

    monkeypatch.setenv("GITHUB_WEBHOOK_SECRET", secret)
    monkeypatch.setenv(
        "SHIPYARD_DATABASE_PATH",
        str(tmp_path / "valid-signature.db"),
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
            "X-GitHub-Delivery": "123e4567-e89b-12d3-a456-426614174000",
        },
    )

    assert response.status_code == 200
    assert response.json() == {"status": "accepted"}

def test_webhook_rejects_missing_delivery_id(monkeypatch):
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

    assert response.status_code == 400
    assert response.json() == {"detail": "Invalid webhook delivery ID"}

def test_webhook_rejects_duplicate_delivery(monkeypatch, tmp_path):
    secret = "dummy-test-secret"
    payload = b'{"action":"opened"}'
    delivery_id = "123e4567-e89b-12d3-a456-426614174001"

    monkeypatch.setenv("GITHUB_WEBHOOK_SECRET", secret)
    monkeypatch.setenv(
        "SHIPYARD_DATABASE_PATH",
        str(tmp_path / "webhook-deliveries.db"),
    )

    signature = hmac.new(
        secret.encode("utf-8"),
        payload,
        hashlib.sha256,
    ).hexdigest()

    headers = {
        "X-GitHub-Event": "pull_request",
        "X-Hub-Signature-256": f"sha256={signature}",
        "X-GitHub-Delivery": delivery_id,
    }

    first_response = client.post(
        "/webhook/github",
        content=payload,
        headers=headers,
    )

    second_response = client.post(
        "/webhook/github",
        content=payload,
        headers=headers,
    )

    assert first_response.status_code == 200
    assert first_response.json() == {"status": "accepted"}

    assert second_response.status_code == 200
    assert second_response.json() == {"status": "duplicate"}

def test_webhook_rejects_unsupported_event(monkeypatch, tmp_path):
    secret = "dummy-test-secret"
    payload = b'{"action":"opened"}'

    monkeypatch.setenv("GITHUB_WEBHOOK_SECRET", secret)
    monkeypatch.setenv(
        "SHIPYARD_DATABASE_PATH",
        str(tmp_path / "unsupported-event.db"),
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
            "X-GitHub-Event": "push",
            "X-Hub-Signature-256": f"sha256={signature}",
            "X-GitHub-Delivery": "123e4567-e89b-12d3-a456-426614174002",
        },
    )

    assert response.status_code == 400
    assert response.json() == {"detail": "Unsupported GitHub event"}