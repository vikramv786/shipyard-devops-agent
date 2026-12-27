"""No-network tests for read-only approver permission verification."""

import pytest

from shipyard_devops_agent.approval_provenance import (
    verify_approver_permission,
)


def verify(*, permission="write", reader=None, **overrides):
    if reader is None:
        reader = lambda repository, login: permission

    args = {
        "allowed_repository": "owner/repo",
        "repository": "owner/repo",
        "approver": "maintainer",
        "permission_reader": reader,
    }
    args.update(overrides)
    return verify_approver_permission(**args)


@pytest.mark.parametrize("permission", ["write", "maintain", "admin"])
def test_accepted_permissions_remain_non_executable(permission):
    result = verify(permission=permission)
    assert result["decision"] == "permission_confirmed"
    assert result["permission_verified"] is True
    assert result["identity_authenticated"] is False
    assert result["execution_authorized"] is False
    assert result["github_writes_performed"] is False


@pytest.mark.parametrize(
    "permission",
    ["read", "triage", "none", "WRITE", "", None, True, 1, {}, []],
)
def test_insufficient_or_malformed_permissions_denied(permission):
    result = verify(permission=permission)
    assert result["decision"] == "deny"
    assert result["permission_verified"] is False


@pytest.mark.parametrize(
    "changes",
    [
        {"repository": "other/repo"},
        {"allowed_repository": "other/repo"},
        {"repository": "owner/repo/extra"},
        {"repository": "../repo"},
        {"repository": "owner"},
        {"repository": ""},
        {"allowed_repository": ""},
        {"approver": ""},
        {"approver": "-invalid"},
        {"approver": "invalid-"},
        {"approver": "name with spaces"},
        {"approver": None},
        {"approver": "x" * 40},
        {"permission_reader": None},
    ],
)
def test_invalid_inputs_fail_without_lookup(changes):
    calls = []

    def reader(repository, login):
        calls.append((repository, login))
        return "admin"

    args = {
        "allowed_repository": "owner/repo",
        "repository": "owner/repo",
        "approver": "maintainer",
        "permission_reader": reader,
    }
    args.update(changes)
    result = verify_approver_permission(**args)
    assert result["decision"] == "deny"
    assert calls == []


def test_exact_repository_and_login_forwarded_to_reader():
    calls = []

    def reader(repository, login):
        calls.append((repository, login))
        return "maintain"

    result = verify(reader=reader)
    assert calls == [("owner/repo", "maintainer")]
    assert result["permission_verified"] is True


def test_lookup_failure_is_fail_closed():
    def reader(repository, login):
        raise RuntimeError("private upstream detail")

    result = verify(reader=reader)
    assert result["decision"] == "deny"
    assert "private upstream detail" not in result["reason"]


def test_no_github_or_execution_dependency():
    import shipyard_devops_agent.approval_provenance as module

    assert not hasattr(module, "Github")
    assert not hasattr(module, "GitHubReader")
    assert not hasattr(module, "ActionExecutionLedger")
    assert not hasattr(module, "begin_attempt")


def test_permission_evidence_does_not_claim_identity():
    result = verify(permission="admin")
    assert result["permission_verified"] is True
    assert result["identity_authenticated"] is False
    assert result["execution_authorized"] is False
