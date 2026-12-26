"""Fail-closed GitHub action planning. No network or write operations."""

from shipyard_devops_agent.policy import evaluate_action, evaluate_merge


def plan_action(
    *,
    action: str,
    expected_sha: str,
    current_sha: str,
    merge_context: dict | None = None,
    human_approved: bool = False,
) -> dict:
    """Return a safe action plan; never perform a GitHub write."""
    result = {
        "action": action,
        "decision": "deny",
        "reason": "",
        "dry_run": True,
        "github_writes_performed": False,
    }

    policy = evaluate_action(action)
    if policy["decision"] == "deny":
        result["reason"] = policy["reason"]
        return result

    if (
        not isinstance(expected_sha, str)
        or not isinstance(current_sha, str)
        or len(expected_sha) != 40
        or len(current_sha) != 40
        or any(char not in "0123456789abcdef" for char in expected_sha)
        or any(char not in "0123456789abcdef" for char in current_sha)
    ):
        result["reason"] = "A valid 40-character commit SHA is required."
        return result

    if expected_sha != current_sha:
        result["reason"] = "PR commit SHA is stale."
        return result

    if action != "merge":
        result["decision"] = "allow"
        result["reason"] = "Action is eligible for dry-run planning only."
        return result

    if not isinstance(merge_context, dict):
        result["reason"] = "Merge requires complete policy evidence."
        return result

    required_fields = {
        "ci_passed",
        "is_stale",
        "has_prompt_injection",
        "has_critical_findings",
        "touches_protected_paths",
        "is_docs_only",
        "review_passed",
        "is_oversized",
    }

    if set(merge_context) != required_fields:
        result["reason"] = "Merge policy evidence is incomplete or unexpected."
        return result

    if any(type(value) is not bool for value in merge_context.values()):
        result["reason"] = "Merge policy evidence must contain booleans."
        return result

    merge_policy = evaluate_merge(**merge_context)
    result["decision"] = merge_policy["decision"]
    result["reason"] = merge_policy["reason"]

    if result["decision"] == "require_approval":
        if human_approved:
            result["decision"] = "allow"
            result["reason"] = "Human-approved merge is eligible for dry-run only."
        else:
            result["reason"] = "Human approval required: " + result["reason"]

    return result