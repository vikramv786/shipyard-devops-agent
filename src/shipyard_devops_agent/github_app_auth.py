"""GitHub App installation authentication.

Only installation tokens are returned. Never log private keys or tokens.
"""

import os
from pathlib import Path

from github import Auth, GithubIntegration

APP_VARIABLES = (
    "GITHUB_APP_ID",
    "GITHUB_APP_INSTALLATION_ID",
    "GITHUB_APP_PRIVATE_KEY_PATH",
)


def app_auth_configured() -> bool:
    """Whether any GitHub App configuration has been supplied."""
    return any(os.environ.get(name, "").strip() for name in APP_VARIABLES)


def _positive_id(value: str, name: str) -> int:
    if not value or not value.isascii() or not value.isdecimal():
        raise ValueError(f"{name} must be a positive integer")

    number = int(value)
    if number < 1:
        raise ValueError(f"{name} must be a positive integer")
    return number


def _get_installation_token(permissions: dict) -> str:
    """Exchange configured App credentials for an installation token.

    This function makes a GitHub API request when called.
    No token or private-key material is returned in error messages.
    """
    app_id = _positive_id(
        os.environ.get("GITHUB_APP_ID", "").strip(),
        "GITHUB_APP_ID",
    )
    installation_id = _positive_id(
        os.environ.get("GITHUB_APP_INSTALLATION_ID", "").strip(),
        "GITHUB_APP_INSTALLATION_ID",
    )
    key_location = os.environ.get(
        "GITHUB_APP_PRIVATE_KEY_PATH", ""
    ).strip()

    if not key_location:
        raise ValueError("GITHUB_APP_PRIVATE_KEY_PATH is required")

    key_path = Path(key_location).expanduser()

    if not key_path.is_file():
        raise ValueError("GitHub App private key file is unavailable")

    if key_path.stat().st_size > 64 * 1024:
        raise ValueError("GitHub App private key file is too large")

    try:
        private_key = key_path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        raise ValueError("Cannot read GitHub App private key") from exc

    if (
        "-----BEGIN " not in private_key
        or "PRIVATE KEY-----" not in private_key
        or "-----END " not in private_key
    ):
        raise ValueError("GitHub App private key has invalid PEM format")

    allowed_repository = os.environ.get(
        "SHIPYARD_ALLOWED_REPOSITORY", ""
    ).strip()

    parts = allowed_repository.split("/")
    if (
        len(parts) != 2
        or not all(parts)
        or any(
            part in {".", ".."}
            or not all(
                char.isascii()
                and (char.isalnum() or char in "-_.")
                for char in part
            )
            for part in parts
        )
    ):
        raise ValueError(
            "SHIPYARD_ALLOWED_REPOSITORY must be OWNER/REPO"
        )

    owner, repository = parts

    integration = GithubIntegration(
        auth=Auth.AppAuth(app_id, private_key)
    )

    # Verify that this installation actually serves the
    # explicitly allowed repository before requesting a token.
    installation = integration.get_installation(
        owner, repository
    )

    if (
        type(installation.id) is not int
        or installation.id != installation_id
    ):
        raise ValueError(
            "GitHub App installation does not match allowed repository"
        )

    access_token = integration.get_access_token(
        installation_id,
        permissions=permissions,
    )
    token = access_token.token

    if not isinstance(token, str) or not token:
        raise RuntimeError("GitHub App installation token unavailable")

    return token



def get_installation_token() -> str:
    """Issue a read-only installation token."""
    return _get_installation_token({
        "contents": "read", "pull_requests": "read", "checks": "read",
    })


def get_merge_installation_token() -> str:
    """Issue a merge token only when live writes are explicitly enabled."""
    if os.environ.get("SHIPYARD_ENABLE_MERGE_WRITES") != "YES":
        raise RuntimeError("Live merge writes are disabled")
    return _get_installation_token({
        "contents": "write", "pull_requests": "read",
    })



def get_review_installation_token() -> str:
    """Issue a review-only write token when explicitly enabled."""
    if os.environ.get("SHIPYARD_ENABLE_REVIEW_WRITES") != "YES":
        raise RuntimeError("Live review writes are disabled")

    return _get_installation_token({
        "contents": "read",
        "pull_requests": "write",
    })
