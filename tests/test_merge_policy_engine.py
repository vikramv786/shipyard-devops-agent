"""Offline, table-driven tests for the assignment merge tiers."""

import pytest

from shipyard_devops_agent.merge_policy_engine import decide_merge

SHA_A = "a" * 40
SHA_B = "b" * 40


def policy():
    return {
        "allowed_paths": ["docs/**", "*.md"],
        "protected_paths": [
            ".github/workflows/**",
            ".shipyard/**",
            "src/payments/**",
        ],
        "max_changed_lines": 100,
        "large_pr_lines": 400,
    }


def facts():
    return {
        "current_sha": SHA_A,
        "reviewed_sha": SHA_A,
        "ci_sha": SHA_A,
        "ci_passed": True,
        "review_approved": True,
        "injection_suspected": False,
        "changed_files": ["docs/guide.md"],
        "changed_lines": 12,
    }


@pytest.mark.parametrize(
    ("changes", "rule", "decision"),
    [
        ({}, "MERGE-T0-AUTO", "ALLOW"),
        ({"reviewed_sha": SHA_B}, "MERGE-STALE-SHA", "BLOCK"),
        ({"ci_sha": SHA_B}, "MERGE-CI-NOT-GREEN", "BLOCK"),
        ({"ci_passed": False}, "MERGE-CI-NOT-GREEN", "BLOCK"),
        (
            {"injection_suspected": True},
            "MERGE-INJECTION",
            "BLOCK",
        ),
        (
            {"review_approved": False},
            "MERGE-VERDICT",
            "BLOCK",
        ),
        (
            {"changed_files": [".github/workflows/ci.yml"]},
            "MERGE-T2-PROTECTED-PATH",
            "BLOCK",
        ),
        (
            {"changed_files": [".shipyard/policy.yaml"]},
            "MERGE-T2-PROTECTED-PATH",
            "BLOCK",
        ),
        (
            {"changed_files": ["src/payments/fees.py"]},
            "MERGE-T2-PROTECTED-PATH",
            "BLOCK",
        ),
        (
            {"changed_lines": 401},
            "MERGE-T1-LARGE",
            "NEEDS_APPROVAL",
        ),
        (
            {"changed_files": ["src/feature.py"]},
            "MERGE-T1-DEFAULT",
            "NEEDS_APPROVAL",
        ),
        (
            {"changed_files": ["tests/test_fees.py"]},
            "MERGE-T1-DEFAULT",
            "NEEDS_APPROVAL",
        ),
        (
            {"changed_files": ["README.md"], "changed_lines": 100},
            "MERGE-T0-AUTO",
            "ALLOW",
        ),
        (
            {"changed_files": ["README.md"], "changed_lines": 101},
            "MERGE-T1-DEFAULT",
            "NEEDS_APPROVAL",
        ),
        (
            {"changed_files": ["docs/guide.md", "src/feature.py"]},
            "MERGE-T1-DEFAULT",
            "NEEDS_APPROVAL",
        ),
    ],
)
def test_merge_rules(changes, rule, decision):
    evidence = facts()
    evidence.update(changes)
    result = decide_merge(facts=evidence, policy=policy())
    assert result["rule_id"] == rule
    assert result["decision"] == decision
    assert result["github_writes_performed"] is False


@pytest.mark.parametrize(
    "invalid",
    [
        None,
        {},
        {"allowed_paths": []},
        {
            "allowed_paths": ["docs/**"],
            "protected_paths": [],
            "max_changed_lines": True,
            "large_pr_lines": 400,
        },
        {
            "allowed_paths": ["docs/**"],
            "protected_paths": [],
            "max_changed_lines": 100,
            "large_pr_lines": 50,
        },
    ],
)
def test_invalid_policy_blocks(invalid):
    result = decide_merge(facts=facts(), policy=invalid)
    assert result["decision"] == "BLOCK"


@pytest.mark.parametrize(
    "changes",
    [
        {"current_sha": "invalid"},
        {"changed_files": []},
        {"changed_files": ["../secrets"]},
        {"changed_files": ["docs\\guide.md"]},
        {"changed_files": ["docs/a.md", "docs/a.md"]},
        {"changed_lines": -1},
        {"changed_lines": True},
        {"ci_passed": "true"},
        {"review_approved": 1},
        {"injection_suspected": None},
    ],
)
def test_invalid_facts_block(changes):
    evidence = facts()
    evidence.update(changes)
    assert decide_merge(facts=evidence, policy=policy())["decision"] == "BLOCK"


def test_stale_takes_precedence_over_other_failures():
    evidence = facts()
    evidence.update(
        reviewed_sha=SHA_B,
        ci_passed=False,
        injection_suspected=True,
    )
    assert decide_merge(
        facts=evidence, policy=policy()
    )["rule_id"] == "MERGE-STALE-SHA"


def test_protected_path_never_merged_with_green_ci():
    evidence = facts()
    evidence["changed_files"] = ["src/payments/ledger.py"]
    result = decide_merge(facts=evidence, policy=policy())
    assert result["decision"] == "BLOCK"


def test_broad_allowed_paths_do_not_auto_merge_tests():
    config = policy()
    config["allowed_paths"] = ["**", "tests/**"]
    evidence = facts()
    evidence["changed_files"] = ["tests/test_fees.py"]
    assert decide_merge(
        facts=evidence, policy=config
    )["decision"] == "NEEDS_APPROVAL"
