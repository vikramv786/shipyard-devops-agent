"""Deterministic, offline merge policy decision engine.

Facts must originate from trusted GitHub reads and stored review state.
Policy must be loaded from the target repository's default branch.
This module does not fetch GitHub data or execute actions.
"""

import fnmatch
import re

_SHA = re.compile(r"[0-9a-f]{40}\Z")

_REQUIRED_POLICY = {
    "allowed_paths",
    "protected_paths",
    "max_changed_lines",
    "large_pr_lines",
}


def _result(rule_id, decision, reason, labels=()):
    return {
        "rule_id": rule_id,
        "decision": decision,
        "reason": reason,
        "labels": list(labels),
        "github_writes_performed": False,
    }


def _paths_match(path, patterns):
    return any(
        fnmatch.fnmatchcase(path, pattern)
        or (
            pattern.endswith("/**")
            and path.startswith(pattern[:-3] + "/")
        )
        for pattern in patterns
    )


def _valid_path(path):
    return (
        isinstance(path, str)
        and bool(path)
        and not path.startswith("/")
        and "\\" not in path
        and "\x00" not in path
        and all(part not in {"", ".", ".."} for part in path.split("/"))
    )


def _valid_patterns(patterns):
    return (
        isinstance(patterns, list)
        and all(
            isinstance(p, str)
            and bool(p)
            and not p.startswith("/")
            and "\\" not in p
            and "\x00" not in p
            and all(part not in {"", ".", ".."} for part in p.split("/"))
            for p in patterns
        )
    )


def decide_merge(*, facts: dict, policy: dict) -> dict:
    """Return ALLOW, NEEDS_APPROVAL, or BLOCK with a stable rule ID.

    This is a pure policy assessment, never an execution authorization.
    """
    blocked = lambda reason: _result("POLICY-INVALID", "BLOCK", reason)

    if not isinstance(policy, dict):
        return blocked("Policy unavailable.")

    if not _REQUIRED_POLICY.issubset(policy):
        return blocked("Required policy fields missing.")

    allowed = policy["allowed_paths"]
    protected = policy["protected_paths"]
    auto_limit = policy["max_changed_lines"]
    large_limit = policy["large_pr_lines"]

    if not _valid_patterns(allowed) or not _valid_patterns(protected):
        return blocked("Invalid path policy.")

    if (
        type(auto_limit) is not int
        or type(large_limit) is not int
        or auto_limit < 0
        or large_limit < auto_limit
    ):
        return blocked("Invalid size thresholds.")

    if not isinstance(facts, dict):
        return blocked("Trusted merge facts missing.")

    required = {
        "current_sha",
        "reviewed_sha",
        "ci_sha",
        "ci_passed",
        "review_approved",
        "injection_suspected",
        "changed_files",
        "changed_lines",
    }
    if not required.issubset(facts):
        return blocked("Required merge facts missing.")

    current = facts["current_sha"]
    reviewed = facts["reviewed_sha"]
    ci_sha = facts["ci_sha"]

    if not all(
        isinstance(sha, str) and _SHA.fullmatch(sha)
        for sha in (current, reviewed, ci_sha)
    ):
        return blocked("Invalid commit evidence.")

    paths = facts["changed_files"]
    lines = facts["changed_lines"]

    if (
        not isinstance(paths, list)
        or not paths
        or not all(_valid_path(p) for p in paths)
        or len(set(paths)) != len(paths)
        or type(lines) is not int
        or lines < 0
        or any(
            type(facts[k]) is not bool
            for k in ("ci_passed", "review_approved", "injection_suspected")
        )
    ):
        return blocked("Invalid merge facts.")

    if current != reviewed:
        return _result(
            "MERGE-STALE-SHA", "BLOCK",
            "Reviewed SHA differs from current head.",
        )

    if current != ci_sha or not facts["ci_passed"]:
        return _result(
            "MERGE-CI-NOT-GREEN", "BLOCK",
            "Successful CI is required for the current head.",
        )

    if facts["injection_suspected"]:
        return _result(
            "MERGE-INJECTION", "BLOCK",
            "Prompt injection suspected.",
            ("prompt-injection-suspected",),
        )

    if not facts["review_approved"]:
        return _result(
            "MERGE-VERDICT", "BLOCK",
            "Approved review required.",
        )

    if any(_paths_match(path, protected) for path in paths):
        return _result(
            "MERGE-T2-PROTECTED-PATH", "BLOCK",
            "Protected path changed.",
            ("protected-path",),
        )

    if lines > large_limit:
        return _result(
            "MERGE-T1-LARGE", "NEEDS_APPROVAL",
            "Large pull request requires human approval.",
            ("size/XL",),
        )

    # Test changes are never Tier 0, even when allowed_paths
    # accidentally includes them.
    test_files = any(
        path.startswith(("tests/", "test/", "test_"))
        or path.endswith(
            ("_test.py", ".test.js", ".spec.js", ".test.ts", ".spec.ts")
        )
        for path in paths
    )

    if (
        not test_files
        and lines <= auto_limit
        and all(_paths_match(path, allowed) for path in paths)
    ):
        return _result(
            "MERGE-T0-AUTO", "ALLOW",
            "Small, reviewed, green, allowed-path-only change.",
        )

    return _result(
        "MERGE-T1-DEFAULT", "NEEDS_APPROVAL",
        "Human approval required for this change.",
    )
