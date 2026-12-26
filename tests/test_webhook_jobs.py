"""Tests for durable webhook job lifecycle and crash recovery."""

from uuid import uuid4

import pytest

from shipyard_devops_agent.webhook_jobs import WebhookJobStore


def enqueue(store, delivery_id=None, should_process=True):
    delivery_id = delivery_id or str(uuid4())
    recorded = store.enqueue(
        delivery_id=delivery_id,
        event_name="pull_request",
        action="opened",
        repository="owner/repo",
        subject_number=10,
        should_process=should_process,
    )
    return delivery_id, recorded


def test_enqueue_creates_pending_job(tmp_path):
    store = WebhookJobStore(tmp_path / "jobs.db")
    delivery, recorded = enqueue(store)

    assert recorded is True
    job = store.get_job(delivery)
    assert job["status"] == "pending"
    assert job["attempts"] == 0
    assert job["subject_number"] == 10


def test_duplicate_is_rejected_after_restart(tmp_path):
    path = tmp_path / "jobs.db"
    first = WebhookJobStore(path)
    delivery, recorded = enqueue(first)

    assert recorded is True

    restarted = WebhookJobStore(path)
    _, recorded_again = enqueue(restarted, delivery)

    assert recorded_again is False
    assert restarted.get_job(delivery)["status"] == "pending"


def test_ignored_action_has_no_job(tmp_path):
    store = WebhookJobStore(tmp_path / "jobs.db")
    delivery, recorded = enqueue(store, should_process=False)

    assert recorded is True
    assert store.get_job(delivery) is None

    _, duplicate = enqueue(store, delivery)
    assert duplicate is False


def test_claim_and_complete(tmp_path):
    store = WebhookJobStore(tmp_path / "jobs.db")
    delivery, _ = enqueue(store)

    claimed = store.claim_next(now=1000)

    assert claimed["delivery_id"] == delivery
    assert claimed["status"] == "processing"
    assert claimed["attempts"] == 1
    assert claimed["lease_until"] == 1300

    assert store.complete(delivery, expected_attempt=1) is True
    assert store.get_job(delivery)["status"] == "completed"
    assert store.claim_next(now=2000) is None


def test_active_lease_cannot_be_claimed_twice(tmp_path):
    store = WebhookJobStore(tmp_path / "jobs.db")
    enqueue(store)

    assert store.claim_next(now=1000) is not None
    assert store.claim_next(now=1100) is None


def test_expired_lease_is_reclaimed_after_restart(tmp_path):
    path = tmp_path / "jobs.db"
    first = WebhookJobStore(path)
    delivery, _ = enqueue(first)

    claimed = first.claim_next(now=1000, lease_seconds=30)
    assert claimed["attempts"] == 1

    restarted = WebhookJobStore(path)
    recovered = restarted.claim_next(now=1031)

    assert recovered["delivery_id"] == delivery
    assert recovered["attempts"] == 2

    assert first.complete(delivery, expected_attempt=1) is False
    assert restarted.complete(delivery, expected_attempt=2) is True


def test_failure_and_explicit_retry(tmp_path):
    store = WebhookJobStore(tmp_path / "jobs.db")
    delivery, _ = enqueue(store)

    claimed = store.claim_next(now=1000)
    assert store.fail(
        delivery,
        expected_attempt=claimed["attempts"],
        reason="Synthetic failure",
    )

    assert store.get_job(delivery)["status"] == "failed"
    assert store.claim_next(now=2000) is None

    assert store.retry_failed(delivery) is True
    retried = store.claim_next(now=2000)

    assert retried["attempts"] == 2
    assert retried["status"] == "processing"


def test_invalid_lease_duration(tmp_path):
    store = WebhookJobStore(tmp_path / "jobs.db")

    with pytest.raises(ValueError):
        store.claim_next(lease_seconds=0)


def test_no_jobs_returns_none(tmp_path):
    store = WebhookJobStore(tmp_path / "jobs.db")
    assert store.claim_next() is None


def test_existing_delivery_table_is_compatible(tmp_path):
    from shipyard_devops_agent.delivery_store import DeliveryStore

    path = tmp_path / "shared.db"
    legacy = DeliveryStore(path)
    delivery = str(uuid4())

    assert legacy.record_delivery(delivery) is True

    store = WebhookJobStore(path)
    _, recorded = enqueue(store, delivery)

    assert recorded is False
    assert store.get_job(delivery) is None
