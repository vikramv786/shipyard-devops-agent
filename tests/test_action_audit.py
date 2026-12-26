"""Tests for SQLite dry-run action audit and idempotency."""

import json
import sqlite3

import pytest

from shipyard_devops_agent.action_audit import ActionAuditStore

SHA = "a" * 40
OTHER_SHA = "b" * 40


def record(store, **overrides):
    args = {
        "idempotency_key": "delivery-1:post_comment",
        "repository": "owner/repo",
        "pr_number": 7,
        "action": "post_comment",
        "expected_sha": SHA,
        "current_sha": SHA,
    }
    args.update(overrides)
    return store.record_plan(**args)


def test_new_plan_is_recorded(tmp_path):
    store = ActionAuditStore(tmp_path / "audit.db")
    result = record(store)
    assert result["created"] is True
    assert result["decision"] == "allow"
    assert result["dry_run"] is True
    assert result["github_writes_performed"] is False


def test_duplicate_key_is_not_recorded_twice(tmp_path):
    store = ActionAuditStore(tmp_path / "audit.db")
    first = record(store)
    second = record(store)
    assert first["created"] is True
    assert second["created"] is False
    assert second["id"] == first["id"]
    assert len(store.list_plans("owner/repo", 7)) == 1


def test_duplicate_survives_store_recreation(tmp_path):
    path = tmp_path / "audit.db"
    first = record(ActionAuditStore(path))
    second = record(ActionAuditStore(path))
    assert first["id"] == second["id"]
    assert second["created"] is False


def test_stale_sha_is_denied_and_audited(tmp_path):
    store = ActionAuditStore(tmp_path / "audit.db")
    result = record(store, current_sha=OTHER_SHA)
    assert result["decision"] == "deny"
    assert "stale" in result["reason"].lower()


def test_forbidden_action_is_denied_and_audited(tmp_path):
    store = ActionAuditStore(tmp_path / "audit.db")
    result = record(store, action="force_push")
    assert result["decision"] == "deny"


def test_distinct_keys_create_distinct_records(tmp_path):
    store = ActionAuditStore(tmp_path / "audit.db")
    record(store)
    record(store, idempotency_key="delivery-2:post_comment")
    assert len(store.list_plans("owner/repo", 7)) == 2


def test_get_missing_plan_returns_none(tmp_path):
    store = ActionAuditStore(tmp_path / "audit.db")
    assert store.get_plan("missing") is None


def test_history_is_scoped_to_pr(tmp_path):
    store = ActionAuditStore(tmp_path / "audit.db")
    record(store)
    record(
        store,
        idempotency_key="other-pr",
        pr_number=8,
    )
    assert len(store.list_plans("owner/repo", 7)) == 1
    assert len(store.list_plans("owner/repo", 8)) == 1


def test_export_is_valid_json(tmp_path):
    store = ActionAuditStore(tmp_path / "audit.db")
    record(store)
    exported = json.loads(store.export_plans("owner/repo", 7))
    assert len(exported) == 1
    assert exported[0]["github_writes_performed"] is False


@pytest.mark.parametrize(
    "bad_key",
    ["", " ", None],
)
def test_invalid_idempotency_keys_are_rejected(tmp_path, bad_key):
    store = ActionAuditStore(tmp_path / "audit.db")
    with pytest.raises(ValueError):
        record(store, idempotency_key=bad_key)


@pytest.mark.parametrize("bad_number", [0, -1, True, "7"])
def test_invalid_pr_numbers_are_rejected(tmp_path, bad_number):
    store = ActionAuditStore(tmp_path / "audit.db")
    with pytest.raises(ValueError):
        record(store, pr_number=bad_number)


def test_database_enforces_unique_key(tmp_path):
    path = tmp_path / "audit.db"
    store = ActionAuditStore(path)
    record(store)
    with sqlite3.connect(path) as connection:
        count = connection.execute(
            "SELECT COUNT(*) FROM action_plans"
        ).fetchone()[0]
    assert count == 1


def test_all_audit_records_remain_read_only(tmp_path):
    store = ActionAuditStore(tmp_path / "audit.db")
    record(store)
    record(store, idempotency_key="second", action="merge")
    for entry in store.list_plans("owner/repo", 7):
        assert entry["dry_run"] is True
        assert entry["github_writes_performed"] is False

def test_duplicate_key_rejects_different_action(tmp_path):
    store = ActionAuditStore(tmp_path / "audit.db")
    record(store)
    with pytest.raises(ValueError, match="conflicts"):
        record(store, action="add_labels")


def test_duplicate_key_rejects_different_sha(tmp_path):
    store = ActionAuditStore(tmp_path / "audit.db")
    record(store)
    with pytest.raises(ValueError, match="conflicts"):
        record(store, current_sha=OTHER_SHA)


def test_duplicate_key_rejects_different_pr(tmp_path):
    store = ActionAuditStore(tmp_path / "audit.db")
    record(store)
    with pytest.raises(ValueError, match="conflicts"):
        record(store, pr_number=8)


def test_duplicate_key_rejects_different_approval(tmp_path):
    store = ActionAuditStore(tmp_path / "audit.db")
    record(store)
    with pytest.raises(ValueError, match="conflicts"):
        record(store, human_approved=True)