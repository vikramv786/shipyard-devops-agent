"""Verify GitHub identity and permission without authorizing merges."""

import re
from collections.abc import Callable

_SHA = re.compile(r"[0-9a-f]{40}\Z")
_REPO = "vikramv786/shipyard-target-demo"


def verify_approval_principal(
    *,
    repository: str,
    expected_sha: str,
    current_sha: str,
    identity_reader: Callable[[], object],
    permission_reader: Callable[[str, str], object],
) -> dict:
    """Verify an authenticated principal via trusted injected readers.

    Callers must obtain identity from an authenticated GitHub API
    session, never from user-supplied text. This does not execute
    or authorize any GitHub write.
    """
    result = {
        "decision": "deny",
        "reason": "",
        "identity_authenticated": False,
        "permission_verified": False,
        "execution_authorized": False,
        "github_writes_performed": False,
    }

    if repository != _REPO:
        result["reason"] = "Repository allowlist mismatch."
        return result

    if (
        not isinstance(expected_sha, str)
        or not _SHA.fullmatch(expected_sha)
        or current_sha != expected_sha
    ):
        result["reason"] = "Stale or invalid commit SHA."
        return result

    if not callable(identity_reader) or not callable(permission_reader):
        result["reason"] = "Trusted identity and permission readers required."
        return result

    try:
        login = identity_reader()
    except Exception:  # noqa: BLE001
        result["reason"] = "Authenticated identity lookup failed."
        return result

    if (
        not isinstance(login, str)
        or not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,37})", login)
        or login.endswith("-")
    ):
        result["reason"] = "Invalid authenticated identity."
        return result

    result["identity_authenticated"] = True

    try:
        permission = permission_reader(repository, login)
    except Exception:  # noqa: BLE001
        result["reason"] = "Repository permission lookup failed."
        return result

    if permission not in {"write", "maintain", "admin"}:
        result["reason"] = "Approver lacks repository write permission."
        return result

    result["permission_verified"] = True
    result["decision"] = "principal_verified"
    result["reason"] = "Authenticated GitHub principal and permission verified."
    result["approver"] = login
    result["permission"] = permission
    return result