"""Offline authorization assessment. No GitHub clients or execution calls."""

import re

from shipyard_devops_agent.action_executor import plan_action
from shipyard_devops_agent.policy import ALLOWED_ACTIONS

_REPOSITORY = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+\Z")
_SHA = re.compile(r"[0-9a-f]{40}\Z")

_APPROVAL_FIELDS = frozenset({
    "approved",
    "repository",
    "pr_number",
    "action",
    "expected_sha",
    "approver",
})


def assess_authorization(
    *,
    allowed_repository: str,
    repository: str,
    pr_number: int,
    action: str,
    expected_sha: str,
    current_sha: str,
    approval: dict | None,
    merge_context: dict | None = None,
) -> dict:
    """Assess supplied approval evidence; never authorize a live write.

    The approval dictionary is not authenticated by this function.
    A caller must separately establish the approver's identity and
    authority before this decision can be used by an executor.
    """
    result = {
        "decision": "deny",
        "reason": "",
        "execution_authorized": False,
        "github_writes_performed": False,
    }

    if (
        not isinstance(allowed_repository, str)
        or not _REPOSITORY.fullmatch(allowed_repository)
        or not isinstance(repository, str)
        or not _REPOSITORY.fullmatch(repository)
        or any(
            part in {".", ".."}
            for value in (allowed_repository, repository)
            for part in value.split("/")
        )
        or repository != allowed_repository
    ):
        result["reason"] = "Repository does not match the exact allowlist."
        return result

    if type(pr_number) is not int or pr_number < 1:
        result["reason"] = "Invalid PR number."
        return result

    if not isinstance(action, str) or action not in ALLOWED_ACTIONS:
        result["reason"] = "Action is not allowlisted."
        return result

    if (
        not isinstance(expected_sha, str)
        or not isinstance(current_sha, str)
        or not _SHA.fullmatch(expected_sha)
        or not _SHA.fullmatch(current_sha)
        or expected_sha != current_sha
    ):
        result["reason"] = "Commit SHA is invalid or stale."
        return result

    if not isinstance(approval, dict) or set(approval) != _APPROVAL_FIELDS:
        result["reason"] = "Complete approval evidence is required."
        return result

    if approval["approved"] is not True:
        result["reason"] = "Explicit approval is required."
        return result

    if (
        type(approval["pr_number"]) is not int
        or approval["repository"] != repository
        or approval["pr_number"] != pr_number
        or approval["action"] != action
        or approval["expected_sha"] != expected_sha
    ):
        result["reason"] = "Approval does not match this exact request."
        return result

    approver = approval["approver"]
    if (
        not isinstance(approver, str)
        or not approver.strip()
        or len(approver) > 200
    ):
        result["reason"] = "Approval must identify an approver."
        return result

    try:
        plan = plan_action(
            action=action,
            expected_sha=expected_sha,
            current_sha=current_sha,
            merge_context=merge_context,
            human_approved=True,
        )
    except (TypeError, ValueError, KeyError):
        result["reason"] = "Policy evidence is invalid."
        return result

    if plan.get("decision") != "allow":
        result["reason"] = "Policy denied request: " + str(
            plan.get("reason", "unknown reason")
        )
        return result

    if (
        plan.get("dry_run") is not True
        or plan.get("github_writes_performed") is not False
    ):
        result["reason"] = "Planner violated read-only safety contract."
        return result

    result["decision"] = "eligible"
    result["reason"] = (
        "Policy and supplied approval match; approver identity "
        "and authority remain unverified. Offline assessment only."
    )
    return result
