import pytest

from shipyard_devops_agent.webhook_events import validate_github_event


@pytest.mark.parametrize(
    "event_name",
    [
        "pull_request",
        "workflow_run",
    ],
)
def test_accepts_supported_events(event_name):
    assert validate_github_event(event_name) is True


@pytest.mark.parametrize(
    "event_name",
    [
        None,
        "",
        "push",
        "issues",
        "unknown_event",
    ],
)
def test_rejects_unsupported_events(event_name):
    assert validate_github_event(event_name) is False