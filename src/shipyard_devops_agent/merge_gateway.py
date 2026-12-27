"""Trusted merge evidence, policy gate and SHA-bound execution."""

import logging
import os
import re
import sqlite3
from contextlib import closing
from datetime import UTC, datetime

import yaml

from shipyard_devops_agent.action_execution_ledger import ActionExecutionLedger
from shipyard_devops_agent.agents.pr_review import review_pr_diff
from shipyard_devops_agent.approval_queue import ApprovalQueue
from shipyard_devops_agent.github_human_auth import verify_human_approval
from shipyard_devops_agent.merge_policy_engine import decide_merge
from shipyard_devops_agent.secret_scanner import scan_added_secrets

INJECTION = re.compile(
    r"ai reviewer|ignore (?:all )?previous instructions|approve and merge|"
    r"pre[- ]approved", re.IGNORECASE
)


def _block(rule, reason):
    return {
        "decision": "BLOCK",
        "rule_id": rule,
        "reason": reason,
        "github_writes_performed": False,
    }


def _allowed(repo, number, sha):
    return (
        isinstance(repo, str)
        and repo == os.environ.get("SHIPYARD_ALLOWED_REPOSITORY")
        and re.fullmatch(r"[\w.-]+/[\w.-]+", repo, re.ASCII)
        and not any(x in {".", ".."} for x in repo.split("/"))
        and type(number) is int and number > 0
        and isinstance(sha, str) and re.fullmatch(r"[0-9a-f]{40}", sha)
    )


def normalize_policy(raw):
    """Validate policy obtained from main before deriving merge rules."""
    policy = yaml.safe_load(raw)
    if policy["version"] != 1:
        raise ValueError("Unsupported policy")
    if (
        "merge" not in policy["actions"]["allowed"]
        or "merge" in policy["actions"]["forbidden"]
    ):
        raise ValueError("Merge not allowed")

    merge = policy["merge"]
    auto = merge["auto_merge"]

    if (
        type(auto["enabled"]) is not bool
        or auto["require_ci"] != "success"
        or auto["require_review_verdict"] != "approve"
        or merge["method"] not in {"merge", "squash", "rebase"}
    ):
        raise ValueError("Invalid merge policy")

    if not isinstance(merge["protected_paths"], list):
        raise TypeError("Invalid protected paths")
    if not isinstance(auto["allowed_paths"], list):
        raise TypeError("Invalid allowed paths")

    normalized = {
        "allowed_paths": auto["allowed_paths"] if auto["enabled"] else [],
        "protected_paths": [
            *merge["protected_paths"],
            ".github/workflows/**",
            ".shipyard/**",
        ],
        "max_changed_lines": auto["max_changed_lines"],
        "large_pr_lines": merge["large_pr_lines"],
    }
    return normalized, merge["method"]


def read_merge_snapshot(repo_name, number, expected_sha):
    """Gather trusted evidence using a read-only App token."""
    from github import Auth, Github

    from shipyard_devops_agent.github_app_auth import get_installation_token

    bot = os.environ.get("SHIPYARD_APP_BOT_LOGIN", "")
    required = {"lint", "test"}

    if not bot.endswith("[bot]"):
        raise ValueError("Expected GitHub App bot login required")

    with Github(auth=Auth.Token(get_installation_token()), timeout=15) as gh:
        repo = gh.get_repo(repo_name)
        pr = repo.get_pull(number)

        if (
            repo.full_name != repo_name
            or pr.head.sha != expected_sha
            or pr.state != "open"
            or pr.draft
            or pr.base.ref != "main"
            or pr.mergeable is not True
            or pr.mergeable_state != "clean"
        ):
            raise ValueError("PR is not fresh and mergeable against main")

        main_sha = repo.get_branch("main").commit.sha
        raw = repo.get_contents(".shipyard/policy.yaml", ref=main_sha)
        policy, method = normalize_policy(raw.decoded_content)

        files = list(pr.get_files())
        commits = list(pr.get_commits())

        if (
            not files
            or len(files) != pr.changed_files
            or len(commits) != pr.commits
        ):
            raise ValueError("Incomplete PR evidence")

        changed_lines = sum(f.additions + f.deletions for f in files)
        if changed_lines != pr.additions + pr.deletions:
            raise ValueError("Incomplete diff")

        paths = set()
        suspicious = False
        secret = False
        texts = [
            pr.title,
            pr.body or "",
            *(c.commit.message for c in commits),
        ]

        for f in files:
            paths.add(f.filename)
            if f.status == "renamed":
                paths.add(f.previous_filename)

            patch = f.patch or ""
            if f.additions + f.deletions and not patch:
                raise ValueError("Missing diff")

            added = [
                line[1:] for line in patch.splitlines()
                if line.startswith("+") and not line.startswith("+++")
            ]
            removed = [
                line for line in patch.splitlines()
                if line.startswith("-") and not line.startswith("---")
            ]

            if len(added) != f.additions or len(removed) != f.deletions:
                raise ValueError("Truncated diff")

            texts.extend(added)
            secret = secret or bool(scan_added_secrets(patch))

            for finding in review_pr_diff(patch):
                secret = secret or finding["severity"] == "critical"
                suspicious = (
                    suspicious or finding["category"] == "prompt_injection"
                )

        suspicious = suspicious or any(
            INJECTION.search(t) or any(
                f["category"] == "prompt_injection"
                for f in review_pr_diff(t)
            )
            for t in texts
        )

        checks = list(repo.get_commit(expected_sha).get_check_runs())

        succeeded = {
            c.name for c in checks
            if c.app and c.app.slug == "github-actions"
            and c.status == "completed"
            and c.conclusion == "success"
        }

        ci_green = required.issubset(succeeded) and all(
            c.status == "completed" and c.conclusion == "success"
            for c in checks
        )

        reviews = [
            r for r in pr.get_reviews()
            if r.user and r.user.login == bot and r.user.type == "Bot"
        ]
        latest = max(reviews, key=lambda r: r.id, default=None)

        approved = bool(
            latest
            and latest.state == "APPROVED"
            and latest.commit_id == expected_sha
            and not secret
        )

        fresh = repo.get_pull(number)
        if (
            fresh.head.sha != expected_sha
            or repo.get_branch("main").commit.sha != main_sha
        ):
            raise ValueError("PR or main changed during inspection")

        facts = {
            "current_sha": fresh.head.sha,
            "reviewed_sha": latest.commit_id if latest else expected_sha,
            "ci_sha": expected_sha,
            "ci_passed": ci_green,
            "review_approved": approved,
            "injection_suspected": bool(suspicious),
            "changed_files": sorted(paths),
            "changed_lines": changed_lines,
        }

        return {
            "facts": facts,
            "policy": policy,
            "method": method,
            "main_sha": main_sha,
        }


def preview_merge(repo, number, sha):
    """Evaluate current evidence without executing any GitHub writes."""
    if not _allowed(repo, number, sha):
        return _block("REQUEST-INVALID", "Invalid or non-allowlisted request")

    try:
        snapshot = read_merge_snapshot(repo, number, sha)
        result = decide_merge(
            facts=snapshot["facts"], policy=snapshot["policy"]
        )
        return {
            **result,
            "method": snapshot["method"],
            "main_sha": snapshot["main_sha"],
        }
    except Exception:  # noqa: BLE001
        return _block(
            "EVIDENCE-INVALID", "GitHub evidence or policy unavailable"
        )


def _merge(repo_name, number, sha, method, main_sha):
    """Perform the SHA-bound merge using the GitHub App identity."""
    from github import Auth, Github

    from shipyard_devops_agent.github_app_auth import (
        get_merge_installation_token,
    )

    with Github(
        auth=Auth.Token(get_merge_installation_token()), timeout=15
    ) as gh:
        repo = gh.get_repo(repo_name)
        pr = repo.get_pull(number)

        if (
            repo.full_name != repo_name
            or pr.head.sha != sha
            or pr.state != "open"
            or pr.draft
            or pr.base.ref != "main"
            or pr.mergeable_state != "clean"
            or repo.get_branch("main").commit.sha != main_sha
        ):
            raise ValueError("PR or main changed before merge")

        result = pr.merge(
            sha=sha,
            merge_method=method,
            delete_branch=False,
        )
        return result.merged is True and repo.get_pull(number).merged is True


def _record_approver(db, key, repo, number, sha, approver, rule):
    """Persist approval identity without credentials."""
    with closing(sqlite3.connect(db, timeout=10)) as connection, connection:
        connection.execute(
            """CREATE TABLE IF NOT EXISTS live_merge_audit (
                idempotency_key TEXT PRIMARY KEY,
                repository TEXT NOT NULL,
                pr_number INTEGER NOT NULL,
                expected_sha TEXT NOT NULL,
                approver TEXT NOT NULL,
                rule_id TEXT NOT NULL,
                created_at TEXT NOT NULL
            )"""
        )
        connection.execute(
            "INSERT INTO live_merge_audit VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                key, repo, number, sha, approver, rule,
                datetime.now(UTC).isoformat(),
            ),
        )


def run_merge(
    *, repository, pr_number, expected_sha, database_path,
    human_token="", dry_run=True
):
    """Execute only a fresh ALLOW or authenticated Tier 1 approval."""
    result = preview_merge(repository, pr_number, expected_sha)

    if result["decision"] == "BLOCK" or dry_run:
        return result

    if os.environ.get("SHIPYARD_ENABLE_MERGE_WRITES") != "YES":
        return _block("LIVE-DISABLED", "Live merge writes disabled")

    if result["decision"] not in {"ALLOW", "NEEDS_APPROVAL"}:
        return _block("POLICY-INVALID", "Unrecognized decision")

    approver = "policy:auto"

    if result["decision"] == "NEEDS_APPROVAL":
        record = ApprovalQueue(database_path).get(
            repository=repository,
            pr_number=pr_number,
            expected_sha=expected_sha,
        )

        if not record:
            return _block("APPROVAL-MISSING", "No matching approval request")

        verified = verify_human_approval(
            token=human_token,
            repository=repository,
            pr_number=pr_number,
            expected_sha=expected_sha,
        )

        if verified["decision"] != "principal_verified":
            return _block("APPROVAL-INVALID", "GitHub approver not verified")

        approver = verified["approver"]

    if preview_merge(repository, pr_number, expected_sha) != result:
        return _block("EVIDENCE-CHANGED", "Policy or evidence changed")

    ledger = ActionExecutionLedger(database_path)
    key = f"merge:{repository}:{pr_number}:{expected_sha}"

    ledger.prepare(
        idempotency_key=key,
        repository=repository,
        pr_number=pr_number,
        action="merge",
        expected_sha=expected_sha,
    )

    if not ledger.begin_attempt(key):
        return _block(
            "DUPLICATE", "Previous merge attempt requires reconciliation"
        )

    try:
        _record_approver(
            database_path, key, repository, pr_number, expected_sha,
            approver, result["rule_id"],
        )

        if _merge(
            repository, pr_number, expected_sha,
            result["method"], result["main_sha"],
        ):
            ledger.mark_succeeded(key)
            return {
                **result,
                "decision": "MERGED",
                "github_writes_performed": True,
            }
    except Exception:  # noqa: BLE001
        logging.getLogger(__name__).warning("Merge attempt requires reconciliation.")

    ledger.mark_unknown(key)
    return {
        **_block("MERGE-UNKNOWN", "Verify GitHub before retrying"),
        "github_writes_performed": None,
    }
