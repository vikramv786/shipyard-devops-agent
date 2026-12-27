"""Offline tests for the durable, non-executing intent ledger."""

import sqlite3
from concurrent.futures import ThreadPoolExecutor

import pytest

from shipyard_devops_agent.action_execution_ledger import (
    ActionExecutionLedger,
)

SHA = "a" * 40


def prepare(ledger, **overrides):
    arguments = {
        "idempotency_key": "delivery-123:post_comment",
        "repository": "owner/repo",
        "pr_number": 7,
        "action": "post_comment",
        "expected_sha": SHA,
    }
    arguments.update(overrides)
    return ledger.prepare(**arguments)


def test_new_intent_is_prepared(tmp_path):
    ledger = ActionExecutionLedger(tmp_path / "ledger.db")
    result = prepare(ledger)
    assert result["created"] is True
    assert result["state"] == "prepared"
    assert result["repository"] == "owner/repo"


def test_duplicate_request_is_idempotent(tmp_path):
    ledger = ActionExecutionLedger(tmp_path / "ledger.db")
    first = prepare(ledger)
    second = prepare(ledger)
    assert second["created"] is False
    assert second["id"] == first["id"]


def test_duplicate_survives_restart(tmp_path):
    path = tmp_path / "ledger.db"
    first = prepare(ActionExecutionLedger(path))
    second = prepare(ActionExecutionLedger(path))
    assert first["id"] == second["id"]
    assert second["created"] is False


@pytest.mark.parametrize(
    "change",
    [
        {"repository": "other/repo"},
        {"pr_number": 8},
        {"action": "merge"},
        {"expected_sha": "b" * 40},
    ],
)
def test_conflicting_request_is_rejected(tmp_path, change):
    ledger = ActionExecutionLedger(tmp_path / "ledger.db")
    prepare(ledger)
    with pytest.raises(ValueError, match="conflicts"):
        prepare(ledger, **change)


@pytest.mark.parametrize(
    "change",
    [
        {"idempotency_key": ""},
        {"idempotency_key": " "},
        {"idempotency_key": None},
        {"repository": "owner"},
        {"repository": "../repo"},
        {"repository": "owner/repo/extra"},
        {"repository": "owner/repo name"},
        {"pr_number": 0},
        {"pr_number": True},
        {"pr_number": "7"},
        {"action": "force_push"},
        {"action": "unknown"},
        {"expected_sha": "abc"},
        {"expected_sha": "x" * 40},
    ],
)
def test_invalid_intents_fail_closed(tmp_path, change):
    ledger = ActionExecutionLedger(tmp_path / "ledger.db")
    with pytest.raises(ValueError):
        prepare(ledger, **change)


def test_only_one_attempt_can_begin(tmp_path):
    ledger = ActionExecutionLedger(tmp_path / "ledger.db")
    prepare(ledger)
    key = "delivery-123:post_comment"
    assert ledger.begin_attempt(key) is True
    assert ledger.begin_attempt(key) is False
    assert ledger.get(key)["state"] == "attempting"


def test_unknown_outcome_cannot_be_retried(tmp_path):
    ledger = ActionExecutionLedger(tmp_path / "ledger.db")
    prepare(ledger)
    key = "delivery-123:post_comment"
    assert ledger.begin_attempt(key) is True
    assert ledger.mark_unknown(key) is True
    assert ledger.begin_attempt(key) is False
    assert ledger.mark_succeeded(key) is False
    assert ledger.get(key)["state"] == "unknown"


def test_success_is_terminal(tmp_path):
    ledger = ActionExecutionLedger(tmp_path / "ledger.db")
    prepare(ledger)
    key = "delivery-123:post_comment"
    assert ledger.begin_attempt(key) is True
    assert ledger.mark_succeeded(key) is True
    assert ledger.mark_succeeded(key) is False
    assert ledger.begin_attempt(key) is False
    assert ledger.get(key)["state"] == "succeeded"


def test_unstarted_intent_cannot_claim_success(tmp_path):
    ledger = ActionExecutionLedger(tmp_path / "ledger.db")
    prepare(ledger)
    key = "delivery-123:post_comment"
    assert ledger.mark_succeeded(key) is False
    assert ledger.mark_unknown(key) is False
    assert ledger.get(key)["state"] == "prepared"


def test_missing_intent_is_not_claimed(tmp_path):
    ledger = ActionExecutionLedger(tmp_path / "ledger.db")
    assert ledger.get("missing") is None
    assert ledger.begin_attempt("missing") is False


def test_concurrent_attempt_claim_is_single_winner(tmp_path):
    ledger = ActionExecutionLedger(tmp_path / "ledger.db")
    prepare(ledger)
    key = "delivery-123:post_comment"
    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(
            pool.map(lambda _: ledger.begin_attempt(key), range(6))
        )
    assert results.count(True) == 1
    assert results.count(False) == 5


def test_concurrent_prepare_creates_one_row(tmp_path):
    ledger = ActionExecutionLedger(tmp_path / "ledger.db")
    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(
            pool.map(lambda _: prepare(ledger), range(6))
        )
    assert sum(item["created"] for item in results) == 1


def test_schema_keeps_unique_idempotency_key(tmp_path):
    path = tmp_path / "ledger.db"
    ledger = ActionExecutionLedger(path)
    prepare(ledger)
    with sqlite3.connect(path) as connection:
        count = connection.execute(
            "SELECT COUNT(*) FROM execution_intents"
        ).fetchone()[0]
    assert count == 1


def test_ledger_has_no_github_client():
    import shipyard_devops_agent.action_execution_ledger as module

    assert not hasattr(module, "Github")
    assert not hasattr(module, "GitHubReader")
