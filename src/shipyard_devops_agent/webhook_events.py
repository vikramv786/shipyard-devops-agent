SUPPORTED_GITHUB_EVENTS = frozenset({
    "pull_request",
    "workflow_run",
})


def validate_github_event(event_name: str | None) -> bool:
    """Return True only for supported GitHub webhook events."""
    return event_name in SUPPORTED_GITHUB_EVENTS