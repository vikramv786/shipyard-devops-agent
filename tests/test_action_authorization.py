"""Offline, fail-closed authorization assessment tests."""

import pytest

from shipyard_devops_agent.action_authorization import (
    assess_authorization,
)

SHA = "a" * 40
OTHER_SHA = "b" * 40


def approval(**overrides):
    record = {
        "approved": True,
        "repository": "owner/repo",
        "pr_number": 7,
        "action": "post_comment",
        "expected_sha": SHA,
        "approver": "maintainer",
    }
    record.update(overrides)
    return record


def assess(**overrides):
    args = {
        "allowed_repository": "owner/repo",
        "repository": "owner/repo",
        "pr_number": 7,
        "action": "post_comment",
        "expected_sha": SHA,
        "current_sha": SHA,
        "approval": approval(),
    }
    args.update(overrides)
    return assess_authorization(**args)


def merge_evidence(**overrides):
    evidence = {
        "ci_passed": True,
        "is_stale": False,
        "has_prompt_injection": False,
        "has_critical_findings": False,
        "touches_protected_paths": False,
        "is_docs_only": False,
        "review_passed": True,
        "is_oversized": False,
    }
    evidence.update(overrides)
    return evidence


def merge_assess(**overrides):
    args = {
        "action": "merge",
        "approval": approval(action="merge"),
        "merge_context": merge_evidence(),
    }
    args.update(overrides)
    return assess(**args)


def test_matching_request_is_only_offline_eligible():
    result = assess()
    assert result["decision"] == "eligible"
    assert result["execution_authorized"] is False
    assert result["github_writes_performed"] is False
    assert "unverified" in result["reason"]


@pytest.mark.parametrize(
    "overrides",
    [
        {"allowed_repository": "other/repo"},
        {"repository": "other/repo"},
        {"allowed_repository": ""},
        {"repository": "owner"},
        {"repository": "../repo"},
        {"repository": "owner/repo/extra"},
        {"pr_number": 0},
        {"pr_number": True},
        {"pr_number": "7"},
        {"action": "force_push"},
        {"action": "delete_branch"},
        {"action": "unknown"},
        {"expected_sha": "invalid"},
        {"current_sha": OTHER_SHA},
        {"current_sha": "x" * 40},
    ],
)
def test_invalid_request_is_denied(overrides):
    result = assess(**overrides)
    assert result["decision"] == "deny"
    assert result["execution_authorized"] is False


@pytest.mark.parametrize(
    "record",
    [
        None,
        {},
        approval(approved=False),
        approval(approved=1),
        approval(repository="other/repo"),
        approval(pr_number=8),
        approval(pr_number=True),
        approval(action="merge"),
        approval(expected_sha=OTHER_SHA),
        approval(approver=""),
        approval(approver=" "),
        approval(approver=None),
        approval(extra="unexpected"),
    ],
)
def test_missing_or_mismatched_approval_is_denied(record):
    assert assess(approval=record)["decision"] == "deny"


@pytest.mark.parametrize(
    "change",
    [
        {"ci_passed": False},
        {"is_stale": True},
        {"has_prompt_injection": True},
        {"has_critical_findings": True},
        {"touches_protected_paths": True},
        {"review_passed": False},
    ],
)
def test_unsafe_merge_denied_despite_approval(change):
    result = merge_assess(merge_context=merge_evidence(**change))
    assert result["decision"] == "deny"


def test_safe_code_merge_remains_offline_eligible_only():
    result = merge_assess()
    assert result["decision"] == "eligible"
    assert result["execution_authorized"] is False


def test_safe_docs_merge_remains_offline_eligible_only():
    result = merge_assess(
        merge_context=merge_evidence(is_docs_only=True)
    )
    assert result["decision"] == "eligible"
    assert result["execution_authorized"] is False


def test_oversized_merge_needs_matching_approval():
    result = merge_assess(
        merge_context=merge_evidence(is_oversized=True)
    )
    assert result["decision"] == "eligible"
    assert result["execution_authorized"] is False


@pytest.mark.parametrize(
    "evidence",
    [
        None,
        {},
        {"ci_passed": True},
        merge_evidence(ci_passed="yes"),
        merge_evidence(unexpected=True),
    ],
)
def test_incomplete_merge_evidence_denied(evidence):
    assert merge_assess(merge_context=evidence)["decision"] == "deny"


def test_no_ledger_or_github_dependency():
    import shipyard_devops_agent.action_authorization as module

    assert not hasattr(module, "ActionExecutionLedger")
    assert not hasattr(module, "Github")
    assert not hasattr(module, "GitHubReader")
