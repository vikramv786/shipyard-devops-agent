"""Tests for authenticated principal verification."""

from shipyard_devops_agent.verified_approval import (
    verify_approval_principal,
)

REPO = "vikramv786/shipyard-target-demo"
SHA = "a" * 40


def check(**overrides):
    kwargs = {
        "repository": REPO,
        "expected_sha": SHA,
        "current_sha": SHA,
        "identity_reader": lambda: "vikramv786",
        "permission_reader": lambda _repo, _user: "admin",
    }
    kwargs.update(overrides)
    return verify_approval_principal(**kwargs)


def test_valid_principal():
    result = check()
    assert result["decision"] == "principal_verified"
    assert result["identity_authenticated"]
    assert result["permission_verified"]
    assert not result["execution_authorized"]


def test_wrong_repository():
    assert check(repository="other/repo")["decision"] == "deny"


def test_stale_sha():
    assert check(current_sha="b" * 40)["decision"] == "deny"


def test_untrusted_identity():
    assert check(identity_reader=lambda: "bad user")["decision"] == "deny"


def test_insufficient_permission():
    result = check(
        permission_reader=lambda _repo, _user: "read"
    )
    assert result["decision"] == "deny"


def test_identity_lookup_failure():
    def fail():
        raise RuntimeError("API unavailable")

    assert check(identity_reader=fail)["decision"] == "deny"


def test_permission_lookup_failure():
    def fail(_repo, _user):
        raise RuntimeError("API unavailable")

    assert check(permission_reader=fail)["decision"] == "deny"


def test_never_authorizes_merge():
    result = check()
    assert result["github_writes_performed"] is False
    assert result["execution_authorized"] is False