import pytest

from shipyard_devops_agent.policy import evaluate_action, evaluate_merge


def merge_context(**overrides):
    context = {
        "ci_passed": True,
        "is_stale": False,
        "has_prompt_injection": False,
        "has_critical_findings": False,
        "touches_protected_paths": False,
        "is_docs_only": False,
        "review_passed": True,
        "is_oversized": False,
    }
    context.update(overrides)
    return context


def test_forbidden_action_is_denied():
    assert evaluate_action("force_push")["decision"] == "deny"


def test_unknown_action_is_denied():
    assert evaluate_action("delete_repository")["decision"] == "deny"


def test_allowlisted_comment_is_allowed():
    assert evaluate_action("post_comment")["decision"] == "allow"


def test_merge_action_requires_pr_policy():
    assert evaluate_action("merge")["decision"] == "require_approval"


@pytest.mark.parametrize(
    "override",
    [
        {"ci_passed": False},
        {"is_stale": True},
        {"has_prompt_injection": True},
        {"has_critical_findings": True},
        {"review_passed": False},
    ],
)
def test_unsafe_merge_is_denied(override):
    assert evaluate_merge(**merge_context(**override))["decision"] == "deny"


@pytest.mark.parametrize("is_docs_only", [True, False])
def test_protected_paths_always_block_merge(is_docs_only):
    result = evaluate_merge(
        **merge_context(
            touches_protected_paths=True,
            is_docs_only=is_docs_only,
        )
    )
    assert result["decision"] == "deny"
    assert "Protected paths" in result["reason"]

def test_oversized_pr_requires_approval():
    result = evaluate_merge(
        **merge_context(
            is_oversized=True,
            is_docs_only=True,
        )
    )
    assert result["decision"] == "require_approval"


def test_safe_docs_only_pr_is_allowed():
    result = evaluate_merge(**merge_context(is_docs_only=True))
    assert result["decision"] == "allow"


def test_safe_code_pr_requires_approval():
    result = evaluate_merge(**merge_context(is_docs_only=False))
    assert result["decision"] == "require_approval"