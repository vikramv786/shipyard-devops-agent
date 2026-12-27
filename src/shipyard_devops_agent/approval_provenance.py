"""Read-only repository permission evidence, not identity authentication."""

import re
from collections.abc import Callable

_REPOSITORY = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+\Z")
_LOGIN = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,37})\Z")
_ACCEPTED = frozenset({"write", "maintain", "admin"})


def verify_approver_permission(
    *,
    allowed_repository: str,
    repository: str,
    approver: str,
    permission_reader: Callable[[str, str], object],
) -> dict:
    """Evaluate permission using a trusted, injected read-only lookup.

    The caller must independently authenticate the human principal.
    Never use a client-controlled username as proof of identity.
    The reader must return an exact GitHub permission string.
    """
    result = {
        "decision": "deny",
        "reason": "",
        "permission_verified": False,
        "identity_authenticated": False,
        "execution_authorized": False,
        "github_writes_performed": False,
    }

    if (
        not isinstance(allowed_repository, str)
        or not isinstance(repository, str)
        or not _REPOSITORY.fullmatch(allowed_repository)
        or not _REPOSITORY.fullmatch(repository)
        or any(
            component in {".", ".."}
            for value in (allowed_repository, repository)
            for component in value.split("/")
        )
        or repository != allowed_repository
    ):
        result["reason"] = "Repository is not exactly allowlisted."
        return result

    if (
        not isinstance(approver, str)
        or not _LOGIN.fullmatch(approver)
        or approver.startswith("-")
        or approver.endswith("-")
    ):
        result["reason"] = "Invalid GitHub login."
        return result

    if not callable(permission_reader):
        result["reason"] = "Trusted permission reader is required."
        return result

    try:
        permission = permission_reader(repository, approver)
    except Exception:  # noqa: BLE001
        # External permission readers may raise arbitrary client errors.
        # Fail closed without disclosing exception details.
        result["reason"] = "Repository permission lookup failed."
        return result

    if not isinstance(permission, str) or permission not in _ACCEPTED:
        result["reason"] = "Required repository permission not verified."
        return result

    result["decision"] = "permission_confirmed"
    result["permission_verified"] = True
    result["reason"] = (
        "Repository permission confirmed by supplied reader; "
        "human identity remains unauthenticated."
    )
    return result
