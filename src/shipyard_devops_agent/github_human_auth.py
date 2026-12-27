"""Read-only GitHub human authentication for the approval workflow."""

import json
import os
import re
from urllib.request import HTTPRedirectHandler, Request, build_opener

from shipyard_devops_agent.verified_approval import verify_approval_principal


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _get_json(token: str, path: str) -> dict:
    request = Request(
        "https://api.github.com" + path,
        headers={
            "Authorization": "Bearer " + token,
            "Accept": "application/vnd.github+json",
            "User-Agent": "Shipyard",
        },
        method="GET",
    )
    with build_opener(_NoRedirect()).open(request, timeout=10) as response:
        raw = response.read(1_048_577)
    if len(raw) > 1_048_576:
        raise ValueError("GitHub response exceeds size limit")
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise TypeError("Unexpected GitHub response")
    return data


def _deny(reason: str) -> dict:
    return {
        "decision": "deny",
        "reason": reason,
        "identity_authenticated": False,
        "permission_verified": False,
        "execution_authorized": False,
        "github_writes_performed": False,
    }


def verify_human_approval(
    *, token: str, repository: str, pr_number: int, expected_sha: str
) -> dict:
    """Check real GitHub identity, permission and live PR head; never writes."""
    if (
        not isinstance(repository, str)
        or repository != os.environ.get("SHIPYARD_ALLOWED_REPOSITORY")
        or not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repository)
        or any(part in {".", ".."} for part in repository.split("/"))
        or type(pr_number) is not int
        or pr_number < 1
        or not isinstance(expected_sha, str)
        or not re.fullmatch(r"[0-9a-f]{40}", expected_sha)
    ):
        return _deny("Invalid or non-allowlisted approval request.")

    if (
        not isinstance(token, str)
        or not token
        or token.startswith("ghs_")
        or any(c.isspace() for c in token)
    ):
        return _deny("A human GitHub access token is required.")

    try:
        identity = _get_json(token, "/user")
        if identity.get("type") != "User":
            return _deny("Authenticated account is not a human GitHub user.")

        pr = _get_json(token, f"/repos/{repository}/pulls/{pr_number}")
        if (
            pr.get("state") != "open"
            or pr.get("draft") is not False
            or pr["base"]["repo"]["full_name"] != repository
            or pr.get("number") != pr_number
        ):
            return _deny("Pull request is not eligible for approval.")

        def permission_reader(repo, login):
            data = _get_json(
                token, f"/repos/{repo}/collaborators/{login}/permission"
            )
            if data.get("user", {}).get("login") != login:
                return None
            return data.get("permission")

        return verify_approval_principal(
            repository=repository,
            expected_sha=expected_sha,
            current_sha=pr["head"]["sha"],
            identity_reader=lambda: identity.get("login"),
            permission_reader=permission_reader,
        )
    except Exception:  # noqa: BLE001
        return _deny("GitHub authentication or PR lookup failed.")
