"""Tests for authenticated event archival and offline replay."""

import hashlib
import hmac
import json
import sqlite3
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from shipyard_devops_agent.webhook import app
from shipyard_devops_agent.webhook_jobs import WebhookJobStore

REPOSITORY = "vikramv786/shipyard-target-demo"


def send_event(monkeypatch, database, action="opened", delivery=None):
    secret = "archive-test-secret"
    delivery = delivery or str(uuid4())

    monkeypatch.setenv("GITHUB_WEBHOOK_SECRET", secret)
    monkeypatch.setenv("SHIPYARD_DATABASE_PATH", str(database))

    body = json.dumps({
        "action": action,
        "number": 10,
        "repository": {"full_name": REPOSITORY},
        "pull_request": {"number": 10},
    }).encode()

    signature = hmac.new(
        secret.encode(), body, hashlib.sha256
    ).hexdigest()

    response = TestClient(app).post(
        "/webhook/github",
        content=body,
        headers={
            "X-GitHub-Event": "pull_request",
            "X-GitHub-Delivery": delivery,
            "X-Hub-Signature-256": f"sha256={signature}",
        },
    )
    return delivery, body, response


def test_authenticated_event_archived(monkeypatch, tmp_path):
    database = tmp_path / "archive.db"
    delivery, body, response = send_event(monkeypatch, database)

    assert response.status_code == 200
    assert response.json() == {"status": "accepted"}

    store = WebhookJobStore(database)
    before = store.get_job(delivery)
    result = store.inspect_replay(delivery)

    assert result["delivery_id"] == delivery
    assert result["repository"] == REPOSITORY
    assert result["subject_number"] == 10
    assert result["body_sha256"] == hashlib.sha256(body).hexdigest()
    assert result["replay_mode"] == "offline_inspection"
    assert result["dry_run"] is True
    assert result["github_writes_performed"] is False
    assert "raw_body" not in result
    assert "payload" not in result
    assert store.get_job(delivery) == before


def test_duplicate_does_not_replace_archive(monkeypatch, tmp_path):
    database = tmp_path / "duplicate.db"
    delivery, body, first = send_event(monkeypatch, database)
    assert first.json() == {"status": "accepted"}

    _, _, duplicate = send_event(
        monkeypatch, database, action="reopened", delivery=delivery
    )
    assert duplicate.json() == {"status": "duplicate"}

    store = WebhookJobStore(database)
    result = store.inspect_replay(delivery)

    assert result["action"] == "opened"
    assert result["body_sha256"] == hashlib.sha256(body).hexdigest()
    assert store.get_job(delivery)["attempts"] == 0


def test_ignored_event_archived_without_job(monkeypatch, tmp_path):
    database = tmp_path / "ignored.db"
    delivery, _, response = send_event(
        monkeypatch, database, action="closed"
    )

    assert response.json() == {"status": "ignored"}

    store = WebhookJobStore(database)
    assert store.get_job(delivery) is None
    assert store.inspect_replay(delivery)["eligible_for_processing"] is False


def test_tampered_archive_rejected(monkeypatch, tmp_path):
    database = tmp_path / "tamper.db"
    delivery, _, _ = send_event(monkeypatch, database)

    with sqlite3.connect(database) as connection:
        connection.execute(
            """
            UPDATE webhook_event_archive
            SET raw_body = ?
            WHERE delivery_id = ?
            """,
            (b'{"action":"tampered"}', delivery),
        )

    store = WebhookJobStore(database)
    with pytest.raises(ValueError, match="integrity"):
        store.inspect_replay(delivery)


def test_invalid_signature_never_archived(monkeypatch, tmp_path):
    database = tmp_path / "invalid.db"
    delivery = str(uuid4())

    monkeypatch.setenv("GITHUB_WEBHOOK_SECRET", "expected-secret")
    monkeypatch.setenv("SHIPYARD_DATABASE_PATH", str(database))

    response = TestClient(app).post(
        "/webhook/github",
        content=b"{}",
        headers={
            "X-GitHub-Event": "pull_request",
            "X-GitHub-Delivery": delivery,
            "X-Hub-Signature-256": "sha256=" + "0" * 64,
        },
    )

    assert response.status_code == 401

    store = WebhookJobStore(database)
    assert store.inspect_replay(delivery) is None
    assert store.get_job(delivery) is None


def test_existing_enqueue_callers_remain_compatible(tmp_path):
    store = WebhookJobStore(tmp_path / "legacy.db")
    delivery = str(uuid4())

    assert store.enqueue(
        delivery_id=delivery,
        event_name="pull_request",
        action="opened",
        repository=REPOSITORY,
        subject_number=10,
    )

    assert store.get_job(delivery)["status"] == "pending"
    assert store.inspect_replay(delivery) is None
