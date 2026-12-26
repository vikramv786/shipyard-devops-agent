"""Deterministic checks for PR state, CI, and commit freshness."""

from shipyard_devops_agent.github_reader import summarize_ci_checks


def evaluate_pr_safety(
    *,
    pr: dict,
    latest_pr: dict,
    checks: list[dict],
    required_checks: list[str],
) -> dict:
    """Evaluate evidence without granting GitHub write permission."""
    reasons = []

    is_stale = pr["head_sha"] != latest_pr["head_sha"]
    if is_stale:
        reasons.append("PR head SHA changed during analysis.")

    if pr["state"] != "open" or latest_pr["state"] != "open":
        reasons.append("Pull request is not open.")

    if pr["draft"] or latest_pr["draft"]:
        reasons.append("Draft pull requests cannot be merged.")

    if pr["mergeable"] is not True or latest_pr["mergeable"] is not True:
        reasons.append("GitHub has not confirmed the PR is mergeable.")

    ci = summarize_ci_checks(checks)
    if not ci["passed"]:
        reasons.append("Reported CI checks have not all passed.")

    check_names = {}
    for check in checks:
        check_names.setdefault(check["name"], []).append(check)

    missing_checks = []
    for name in required_checks:
        matching = check_names.get(name, [])
        if not matching or not all(
            check["status"] == "completed"
            and check["conclusion"] == "success"
            for check in matching
        ):
            missing_checks.append(name)

    if missing_checks:
        reasons.append("Required checks missing or unsuccessful.")

    if not required_checks:
        reasons.append("No required CI checks have been configured for Shipyard.")

    return {
        "passed": not reasons,
        "is_stale": is_stale,
        "required_checks": required_checks,
        "missing_required_checks": missing_checks,
        "ci": ci,
        "reasons": reasons,
    }
