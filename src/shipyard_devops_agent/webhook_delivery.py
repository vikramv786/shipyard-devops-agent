from uuid import UUID


def validate_delivery_id(delivery_id: str | None) -> bool:
    """Check whether a GitHub webhook delivery ID is a valid UUID."""
    if not delivery_id:
        return False

    try:
        UUID(delivery_id)
    except (ValueError, AttributeError, TypeError):
        return False

    return True