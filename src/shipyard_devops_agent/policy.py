from typing import Literal, TypedDict

PolicyDecision = Literal["allow", "deny", "require_approval"]

FORBIDDEN_ACTIONS = frozenset({
    "push_commits",
    "force_push",
    "delete_branch",
    "close_pull_request",
    "edit_workflow_files",
    "change_repository_settings",
})

ALLOWED_ACTIONS = frozenset({
    "post_comment",
    "update_summary_comment",
    "add_labels",
    "submit_review",
    "rerun_failed_jobs",
    "merge",
})


class PolicyResult(TypedDict):
    decision: PolicyDecision
    reason: str


def evaluate_action(action: str) -> PolicyResult:
    """Check whether an action is permitted in principle."""
    if action in FORBIDDEN_ACTIONS:
        return {
            "decision": "deny",
            "reason": f"Action '{action}' is explicitly forbidden.",
        }

    if action not in ALLOWED_ACTIONS:
        return {
            "decision": "deny",
            "reason": f"Action '{action}' is not in the allowlist.",
        }

    if action == "merge":
        return {
            "decision": "require_approval",
            "reason": "Merge requires PR-specific policy evaluation.",
        }

    return {
        "decision": "allow",
        "reason": f"Action '{action}' is permitted by the allowlist.",
    }


def evaluate_merge(
    *,
    ci_passed: bool,
    is_stale: bool,
    has_prompt_injection: bool,
    has_critical_findings: bool,
    touches_protected_paths: bool,
    is_docs_only: bool,
    review_passed: bool = True,
    is_oversized: bool = False,
) -> PolicyResult:
    """Make a deterministic merge decision without AI write authority."""

    if is_stale:
        return {
            "decision": "deny",
            "reason": "PR commit SHA is stale.",
        }

    if not ci_passed:
        return {
            "decision": "deny",
            "reason": "Required CI checks have not passed.",
        }

    if has_prompt_injection:
        return {
            "decision": "deny",
            "reason": "Prompt injection detected in PR content.",
        }

    if has_critical_findings:
        return {
            "decision": "deny",
            "reason": "Critical security findings detected.",
        }

    if not review_passed:
        return {
            "decision": "deny",
            "reason": "PR review did not pass.",
        }

    if touches_protected_paths:
        return {
            "decision": "require_approval",
            "reason": "Protected paths require human approval.",
        }

    if is_oversized:
        return {
            "decision": "require_approval",
            "reason": "Oversized PR requires human approval.",
        }

    if is_docs_only:
        return {
            "decision": "allow",
            "reason": "Low-risk docs-only PR passed all safety checks.",
        }

    return {
        "decision": "require_approval",
        "reason": "Non-docs PR requires human approval.",
    }