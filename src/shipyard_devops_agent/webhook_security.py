import hashlib
import hmac


def verify_github_signature(
    payload: bytes,
    signature_header: str | None,
    webhook_secret: str,
) -> bool:
    """Verify a GitHub webhook's HMAC-SHA256 signature."""
    if not signature_header or not signature_header.startswith("sha256="):
        return False

    if not webhook_secret:
        return False

    expected_signature = hmac.new(
        webhook_secret.encode("utf-8"),
        payload,
        hashlib.sha256,
    ).hexdigest()

    received_signature = signature_header.removeprefix("sha256=")

    return hmac.compare_digest(expected_signature, received_signature)