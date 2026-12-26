"""Validate the minimal trusted structure of signed GitHub events."""

SUPPORTED_ACTIONS = {
    "pull_request": frozenset({
        "opened",
        "reopened",
        "synchronize",
        "ready_for_review",
    }),
    "workflow_run": frozenset({"completed"}),
}


def validate_event_payload(event_name: str, payload: object) -> bool:
    """Reject malformed event structures before recording a delivery."""
    if not isinstance(payload, dict):
        return False

    repository = payload.get("repository")
    if not isinstance(repository, dict):
        return False

    full_name = repository.get("full_name")
    if not isinstance(full_name, str):
        return False

    parts = full_name.split("/")
    if len(parts) != 2 or not all(parts):
        return False

    action = payload.get("action")
    if not isinstance(action, str) or not action:
        return False

    if event_name == "pull_request":
        pr = payload.get("pull_request")
        return (
            isinstance(pr, dict)
            and type(pr.get("number")) is int
            and pr["number"] > 0
            and type(payload.get("number")) is int
            and payload["number"] == pr["number"]
        )

    if event_name == "workflow_run":
        run = payload.get("workflow_run")
        return (
            isinstance(run, dict)
            and type(run.get("id")) is int
            and run["id"] > 0
        )

    return False


def is_action_supported(event_name: str, action: str) -> bool:
    """Only designated event actions are eligible for later processing."""
    return action in SUPPORTED_ACTIONS.get(event_name, frozenset())
