import hashlib
import hmac

from shipyard_devops_agent.webhook_security import verify_github_signature


def test_accepts_valid_signature():
    payload = b'{"action":"opened"}'
    secret = "dummy-test-secret"

    digest = hmac.new(
        secret.encode("utf-8"),
        payload,
        hashlib.sha256,
    ).hexdigest()

    signature = f"sha256={digest}"

    assert verify_github_signature(payload, signature, secret) is True


def test_rejects_invalid_signature():
    payload = b'{"action":"opened"}'

    assert (
        verify_github_signature(
            payload,
            "sha256=invalid-signature",
            "dummy-test-secret",
        )
        is False
    )


def test_rejects_missing_signature():
    assert verify_github_signature(b"{}", None, "dummy-test-secret") is False


def test_rejects_empty_secret():
    assert verify_github_signature(b"{}", "sha256=anything", "") is False