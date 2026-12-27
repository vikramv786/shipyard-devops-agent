"""Tests for SHA-bound, non-authorizing approval requests."""

import pytest

from shipyard_devops_agent.approval_queue import ApprovalQueue

SHA = "a" * 40
OTHER_SHA = "b" * 40
REPO = "vikramv786/shipyard-target-demo"


@pytest.fixture
def queue(tmp_path):
    return ApprovalQueue(tmp_path / "approvals.db")


def test_request_is_pending(queue):
    result = queue.request(
        repository=REPO, pr_number=10, expected_sha=SHA
    )
    assert result["state"] == "pending"


def test_request_is_idempotent(queue):
    kwargs = {
        "repository": REPO,
        "pr_number": 10,
        "expected_sha": SHA,
    }
    queue.request(**kwargs)
    queue.request(**kwargs)
    assert len(queue.list_repository(REPO)) == 1


def test_stale_sha_cannot_confirm(queue):
    queue.request(repository=REPO, pr_number=10, expected_sha=SHA)
    assert not queue.confirm_operator(
        repository=REPO,
        pr_number=10,
        expected_sha=SHA,
        current_sha=OTHER_SHA,
    )


def test_confirmation_is_not_execution_authorization(queue):
    queue.request(repository=REPO, pr_number=10, expected_sha=SHA)
    assert queue.confirm_operator(
        repository=REPO,
        pr_number=10,
        expected_sha=SHA,
        current_sha=SHA,
    )
    record = queue.get(
        repository=REPO, pr_number=10, expected_sha=SHA
    )
    assert record["state"] == "operator_confirmed"
    assert "execution_authorized" not in record
    assert not queue.confirm_operator(
        repository=REPO,
        pr_number=10,
        expected_sha=SHA,
        current_sha=SHA,
    )


@pytest.mark.parametrize(
    ("repository", "number", "sha"),
    [
        ("other/repository", 0, SHA),
        (REPO, True, SHA),
        (REPO, 10, "invalid"),
        ("../target", 10, SHA),
    ],
)
def test_invalid_requests_fail_closed(queue, repository, number, sha):
    with pytest.raises(ValueError):
        queue.request(
            repository=repository,
            pr_number=number,
            expected_sha=sha,
        )


def test_repository_isolation(queue):
    queue.request(repository=REPO, pr_number=10, expected_sha=SHA)
    assert queue.list_repository("other/repository") == []