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
    """Evaluate an action against Shipyard's initial action allowlist."""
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

    return {
        "decision": "allow",
        "reason": f"Action '{action}' is permitted by the initial allowlist.",
    }