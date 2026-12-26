"""Tests for the fail-closed, dry-run-only action planner."""

import pytest

from shipyard_devops_agent.action_executor import plan_action

SHA = "a" * 40
NEW_SHA = "b" * 40


def merge_evidence(**overrides):
    evidence = {
        "ci_passed": True,
        "is_stale": False,
        "has_prompt_injection": False,
        "has_critical_findings": False,
        "touches_protected_paths": False,
        "is_docs_only": False,
        "review_passed": True,
        "is_oversized": False,
    }
    evidence.update(overrides)
    return evidence


def plan(action="post_comment", **overrides):
    args = {
        "action": action,
        "expected_sha": SHA,
        "current_sha": SHA,
    }
    args.update(overrides)
    return plan_action(**args)


@pytest.mark.parametrize(
    "action",
    [
        "push_commits",
        "force_push",
        "delete_branch",
        "close_pull_request",
        "edit_workflow_files",
        "change_repository_settings",
        "delete_repository",
    ],
)
def test_forbidden_and_unknown_actions_are_denied(action):
    result = plan(action)
    assert result["decision"] == "deny"
    assert result["github_writes_performed"] is False


def test_stale_sha_is_denied():
    assert plan(current_sha=NEW_SHA)["decision"] == "deny"


@pytest.mark.parametrize("sha", ["", "abc123", "x" * 40])
def test_invalid_sha_is_denied(sha):
    assert plan(expected_sha=sha)["decision"] == "deny"


@pytest.mark.parametrize(
    "action",
    [
        "post_comment",
        "update_summary_comment",
        "add_labels",
        "submit_review",
        "rerun_failed_jobs",
    ],
)
def test_allowed_actions_remain_dry_run(action):
    result = plan(action)
    assert result["decision"] == "allow"
    assert result["dry_run"] is True
    assert result["github_writes_performed"] is False


def test_merge_without_evidence_is_denied():
    assert plan("merge")["decision"] == "deny"


def test_merge_with_incomplete_evidence_is_denied():
    assert plan("merge", merge_context={"ci_passed": True})["decision"] == "deny"


def test_protected_path_merge_is_denied_even_with_human_approval():
    result = plan(
        "merge",
        merge_context=merge_evidence(touches_protected_paths=True),
        human_approved=True,
    )
    assert result["decision"] == "deny"


def test_prompt_injection_merge_is_denied_even_with_approval():
    result = plan(
        "merge",
        merge_context=merge_evidence(has_prompt_injection=True),
        human_approved=True,
    )
    assert result["decision"] == "deny"


def test_docs_only_merge_is_eligible_but_never_executed():
    result = plan(
        "merge",
        merge_context=merge_evidence(is_docs_only=True),
    )
    assert result["decision"] == "allow"
    assert result["github_writes_performed"] is False


def test_code_merge_requires_human_approval():
    result = plan("merge", merge_context=merge_evidence())
    assert result["decision"] == "require_approval"
    assert result["github_writes_performed"] is False


def test_human_approved_code_merge_still_does_not_execute():
    result = plan(
        "merge",
        merge_context=merge_evidence(),
        human_approved=True,
    )
    assert result["decision"] == "allow"
    assert result["dry_run"] is True
    assert result["github_writes_performed"] is False


def test_failed_ci_blocks_merge_despite_human_approval():
    result = plan(
        "merge",
        merge_context=merge_evidence(ci_passed=False),
        human_approved=True,
    )
    assert result["decision"] == "deny"


def test_invalid_merge_evidence_type_is_denied():
    result = plan(
        "merge",
        merge_context=merge_evidence(ci_passed="yes"),
    )
    assert result["decision"] == "deny"


def test_all_plans_are_read_only():
    for action in ("post_comment", "add_labels", "submit_review", "merge"):
        result = plan(action)
        assert result["dry_run"] is True
        assert result["github_writes_performed"] is False