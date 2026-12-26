"""Read-only PR analysis and deterministic policy evaluation."""

from shipyard_devops_agent.agents.pr_review import review_pr_diff
from shipyard_devops_agent.merge_safety import evaluate_pr_safety
from shipyard_devops_agent.policy import evaluate_merge
from shipyard_devops_agent.protected_paths import find_protected_paths
from shipyard_devops_agent.secret_scanner import scan_added_secrets

DEFAULT_PROTECTED_PATTERNS = [
    ".github/workflows/**",
    ".github/CODEOWNERS",
    "CODEOWNERS",
    "pyproject.toml",
    "uv.lock",
    "src/**/security/**",
]

DOCS_PREFIXES = ("docs/",)
DOCS_FILENAMES = {"README.md", "CHANGELOG.md", "CONTRIBUTING.md"}


def is_docs_only(files: list[str]) -> bool:
    """Check whether all changed files are documentation."""
    return bool(files) and all(
        filename.startswith(DOCS_PREFIXES)
        or filename in DOCS_FILENAMES
        or filename.endswith(".md")
        for filename in files
    )


def analyze_pull_request(
    reader,
    repository: str,
    pr_number: int,
    required_checks: list[str] | None = None,
) -> dict:
    """Analyze a PR without performing GitHub write operations."""
    pr = reader.get_pull_request(repository, pr_number)
    files = reader.get_changed_files(repository, pr_number)
    checks = reader.get_ci_checks(repository, pr["head_sha"])

    filenames = [file["filename"] for file in files]
    protected = find_protected_paths(
        filenames,
        DEFAULT_PROTECTED_PATTERNS,
    )

    missing_patches = [
        file["filename"]
        for file in files
        if file["status"] != "removed" and not file.get("patch")
    ]

    findings = []
    for file in files:
        patch = file.get("patch") or ""
        if patch:
            for finding in scan_added_secrets(patch):
                findings.append({
                    **finding,
                    "filename": file["filename"],
                })
            for finding in review_pr_diff(patch):
                findings.append({
                    **finding,
                    "filename": file["filename"],
                })

    for finding in review_pr_diff(pr["body"]):
        findings.append({
            **finding,
            "filename": None,
        })

    # Re-read PR metadata after analysis to detect a changed head SHA.
    latest_pr = reader.get_pull_request(repository, pr_number)

    safety = evaluate_pr_safety(
        pr=pr,
        latest_pr=latest_pr,
        checks=checks,
        required_checks=required_checks or [],
    )

    has_prompt_injection = any(
        finding["category"] == "prompt_injection"
        for finding in findings
    )
    has_critical_findings = any(
        finding["severity"] == "critical"
        for finding in findings
    )

    review_complete = not missing_patches and bool(files)

    decision = evaluate_merge(
        ci_passed=safety["ci"]["passed"],
        is_stale=safety["is_stale"],
        has_prompt_injection=has_prompt_injection,
        has_critical_findings=has_critical_findings,
        touches_protected_paths=bool(protected),
        is_docs_only=is_docs_only(filenames),
        review_passed=review_complete,
        is_oversized=(
            pr["additions"] + pr["deletions"] > 500
            or len(files) > 30
        ),
    )

    # Unsafe PR state or missing required checks must block eligibility.
    if not safety["passed"]:
        decision = {
            "decision": "deny",
            "reason": "; ".join(safety["reasons"]),
        }

    # No live merge authorization until GitHub's actual branch rules,
    # commit statuses, and final SHA are independently verified.
    if decision["decision"] == "allow":
        decision = {
            "decision": "require_approval",
            "reason": (
                "Preliminary policy passed. GitHub branch rules, "
                "commit statuses, and final SHA still require verification."
            ),
        }

    return {
        "repository": repository,
        "pr_number": pr["number"],
        "title": pr["title"],
        "head_sha": pr["head_sha"],
        "state": pr["state"],
        "draft": pr["draft"],
        "ci": safety["ci"],
        "merge_safety": safety,
        "changed_files": filenames,
        "protected_files": protected,
        "docs_only": is_docs_only(filenames),
        "review_findings": findings,
        "review_complete": review_complete,
        "policy": decision,
        "dry_run": True,
        "github_writes_performed": False,
    }

