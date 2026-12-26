"""Tests for deterministic merge-safety evidence."""

from shipyard_devops_agent.merge_safety import evaluate_pr_safety


def make_pr(**overrides):
    pr = {
        "head_sha": "abc123",
        "state": "open",
        "draft": False,
        "mergeable": True,
    }
    pr.update(overrides)
    return pr


def make_checks():
    return [
        {"name": "lint", "status": "completed", "conclusion": "success"},
        {"name": "test", "status": "completed", "conclusion": "success"},
    ]


def assess(pr=None, latest_pr=None, checks=None, required_checks=None):
    original = pr if pr is not None else make_pr()
    latest = latest_pr if latest_pr is not None else original
    return evaluate_pr_safety(
        pr=original,
        latest_pr=latest,
        checks=checks if checks is not None else make_checks(),
        required_checks=(
            required_checks if required_checks is not None
            else ["lint", "test"]
        ),
    )


def test_valid_snapshot_passes_preliminary_safety():
    assert assess()["passed"] is True


def test_changed_head_sha_is_stale():
    result = assess(latest_pr=make_pr(head_sha="new456"))
    assert result["is_stale"] is True
    assert result["passed"] is False


def test_closed_pr_fails():
    assert assess(pr=make_pr(state="closed"))["passed"] is False


def test_draft_pr_fails():
    assert assess(pr=make_pr(draft=True))["passed"] is False


def test_unmergeable_pr_fails():
    assert assess(pr=make_pr(mergeable=False))["passed"] is False


def test_unknown_mergeability_fails():
    assert assess(pr=make_pr(mergeable=None))["passed"] is False


def test_missing_required_check_fails():
    result = assess(required_checks=["lint", "test", "security"])
    assert result["passed"] is False
    assert result["missing_required_checks"] == ["security"]


def test_failed_required_check_fails():
    checks = make_checks()
    checks[1]["conclusion"] = "failure"
    assert assess(checks=checks)["passed"] is False


def test_no_required_checks_fails_closed():
    result = assess(required_checks=[])
    assert result["passed"] is False


def test_pending_check_fails():
    checks = make_checks()
    checks[0]["status"] = "in_progress"
    checks[0]["conclusion"] = None
    assert assess(checks=checks)["passed"] is False
