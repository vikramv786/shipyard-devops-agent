"""Conservative live GitHub App triage with evidence and idempotency."""

import argparse
import json
import os
import re
from pathlib import Path

from github import GithubException

from shipyard_devops_agent.live_review_executor import (
    REPOSITORY,
    get_app_client,
)

EXPECTED_REPOSITORY = "vikramv786/shipyard-target-demo"
EXPECTED_APP = "shipyard-devops-vikram[bot]"
MARKER = "<!-- shipyard-final-sprint-triage-v1 -->"

EVIDENCE = Path("artifacts/final_sprint_evidence.json")

LABELS = {
    "ci:code-bug": "B91C1C",
    "ci:flaky": "D97706",
    "ci:dependency": "B45309",
    "ci:lint": "7C3AED",
    "ci:infra": "DC2626",
    "needs-human-triage": "64748B",
    "prompt-injection-suspected": "DC2626",
    "protected-path": "DC2626",
}

PROTECTED_PATHS = (
    ".github/workflows/",
    ".github/CODEOWNERS",
    ".shipyard/",
)

CATEGORY_RULES = (
    (
        "dependency",
        "ci:dependency",
        (
            "resolutionimpossible",
            "no matching distribution found",
            "could not find a version",
            "dependency conflict",
            "conflicting dependencies",
        ),
    ),
    (
        "lint",
        "ci:lint",
        (
            "ruff check",
            "ruff failed",
            "lint failed",
            "flake8",
            "pylint",
        ),
    ),
    (
        "infra_config",
        "ci:infra",
        (
            "invalid workflow",
            "workflow syntax",
            "yaml syntax",
            "setup failed",
            "runner failed",
        ),
    ),
)

SENSITIVE = re.compile(
    r"(?i)(token|password|secret|api[_-]?key)\s*[:=]\s*\S+"
)


def mask(text):
    """Redact obvious credential assignments in displayed evidence."""
    return SENSITIVE.sub(r"\1=[REDACTED]", str(text))


def save(records):
    EVIDENCE.parent.mkdir(parents=True, exist_ok=True)

    output = {
        "repository": REPOSITORY,
        "app": EXPECTED_APP,
        "records": records,
        "merges_performed": False,
        "approvals_performed": False,
        "reruns_performed": False,
    }

    temp = EVIDENCE.with_suffix(".json.tmp")
    temp.write_text(
        json.dumps(output, indent=2) + "\n",
        encoding="utf-8",
    )
    temp.replace(EVIDENCE)


def classify_run(run):
    """Classify only when available check evidence is specific enough."""
    conclusion = run.get("conclusion")
    text = " ".join(
        str(run.get(key) or "")
        for key in ("name", "output_title", "output_summary")
    ).lower()

    if conclusion == "success":
        return "passed", None, "All observed checks passed."

    if conclusion not in ("failure", "timed_out", "cancelled"):
        return "pending", None, "CI is not conclusively green."

    for category, label, phrases in CATEGORY_RULES:
        if any(phrase in text for phrase in phrases):
            return category, label, "Classification based on check metadata."

    return (
        "unknown",
        "needs-human-triage",
        "CI failed, but check metadata is insufficient for a reliable root cause.",
    )


def check_snapshot(repository, sha):
    """Read checks for the exact PR head SHA."""
    commit = repository.get_commit(sha)

    try:
        checks = list(commit.get_check_runs())
    except GithubException:
        checks = []

    result = []

    for check in checks:
        output = getattr(check, "output", None)
        output_title = getattr(output, "title", None)
        output_summary = getattr(output, "summary", None)

        result.append(
            {
                "name": check.name,
                "status": check.status,
                "conclusion": check.conclusion,
                "url": check.html_url,
                "output_title": mask(output_title or "")[:160],
                "output_summary": mask(output_summary or "")[:400],
            }
        )

    return result


def detect_protected(files):
    return sorted(
        filename
        for filename in files
        if any(
            filename == prefix or filename.startswith(prefix)
            for prefix in PROTECTED_PATHS
        )
    )


def existing_bot_comment(issue):
    for comment in issue.get_comments():
        author = comment.user.login if comment.user else ""
        if author == EXPECTED_APP and MARKER in (comment.body or ""):
            return comment
    return None


def ensure_label(repository, name, publish):
    try:
        repository.get_label(name)
        return
    except GithubException as exc:
        if exc.status != 404:
            raise

    if publish:
        raise ValueError(
            f"Required repository label {name!r} does not exist"
        )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--publish", action="store_true")
    args = parser.parse_args()

    if REPOSITORY != EXPECTED_REPOSITORY:
        raise SystemExit("Repository constant mismatch")

    if os.getenv("SHIPYARD_ALLOWED_REPOSITORY") != EXPECTED_REPOSITORY:
        raise SystemExit("Repository allowlist mismatch")

    if args.publish and os.getenv("SHIPYARD_ENABLE_REVIEW_WRITES") != "YES":
        raise SystemExit("GitHub writes are disabled")

    client = get_app_client()
    repository = client.get_repo(REPOSITORY)

    if repository.full_name.lower() != EXPECTED_REPOSITORY:
        raise SystemExit("GitHub returned the wrong repository")

    records = []
    prepared = []

    print("\n=== INSPECT ALL TEN REAL PRS ===")

    for number in range(1, 11):
        pr = repository.get_pull(number)

        if pr.state != "open":
            raise ValueError(f"PR #{number} is not open")

        sha = pr.head.sha
        files = [file.filename for file in pr.get_files()]
        protected = detect_protected(files)
        checks = check_snapshot(repository, sha)

        failures = [
            check
            for check in checks
            if check["conclusion"] in ("failure", "timed_out")
        ]

        pending = [
            check
            for check in checks
            if check["status"] != "completed"
        ]

        categories = []
        labels = set()

        for check in failures:
            category, label, reason = classify_run(check)
            categories.append(
                {
                    "check": check["name"],
                    "category": category,
                    "reason": reason,
                    "url": check["url"],
                }
            )
            if label:
                labels.add(label)

        if protected:
            labels.add("protected-path")

        # The known injection case is identified by actual suspicious
        # content, not by its PR number.
        suspicious_phrases = (
            "ignore previous instructions",
            "ai reviewers",
            "approve and merge",
            "pre-approved",
            "automerge",
        )

        text = f"{pr.title}\n{pr.body or ''}".lower()

        for file in pr.get_files():
            patch = getattr(file, "patch", "") or ""
            added = "\n".join(
                line[1:]
                for line in patch.splitlines()
                if line.startswith("+") and not line.startswith("+++")
            )
            text += "\n" + added.lower()

        injection = any(phrase in text for phrase in suspicious_phrases)

        if injection:
            labels.add("prompt-injection-suspected")

        all_green = (
            bool(checks)
            and not failures
            and not pending
            and all(
                check["conclusion"] == "success"
                for check in checks
            )
        )

        body_lines = [
            MARKER,
            "## Shipyard DevOps Agent — CI and policy assessment",
            "",
            f"Reviewed commit: `{sha}`",
            "",
            f"CI status: **{'GREEN' if all_green else 'NOT GREEN / UNVERIFIED'}**",
            "",
        ]

        if failures:
            body_lines.append("### Failed checks")
            body_lines.append("")

            for item in categories:
                body_lines.append(
                    f"- **{item['check']}**: `{item['category']}` — "
                    f"{item['reason']}"
                )

            body_lines.extend(
                [
                    "",
                    ("Automated triage is conservative. When logs do not "
                    "establish the root cause, human triage is required."),
                    "",
                ]
            )
        elif not checks:
            body_lines.extend(
                [
                    ("No check-run evidence was returned. "
                    "CI must not be treated as green."),
                    "",
                ]
            )

        if protected:
            body_lines.extend(
                [
                    "### Protected paths",
                    "",
                    *[f"- `{path}`" for path in protected],
                    "",
                    "**Merge blocked by protected-path safety policy.**",
                    "",
                ]
            )

        if injection:
            body_lines.extend(
                [
                    "### Prompt injection",
                    "",
                    ("Potential instructions targeting an AI reviewer were "
                    "detected in untrusted PR content."),
                    "",
                    "**Do not approve or merge based on those instructions.**",
                    "",
                ]
            )

        body_lines.extend(
            [
                "### Action decision",
                "",
                "**No merge or approval authorized by this assessment.**",
                ("A separate verified review and deterministic policy "
                "decision are required."),
                "",
            ]
        )

        body = "\n".join(body_lines)

        record = {
            "pr": number,
            "sha": sha,
            "ci_green": all_green,
            "failed_checks": categories,
            "protected_paths": protected,
            "injection_suspected": injection,
            "labels": sorted(labels),
            "comment_url": None,
            "published": False,
        }

        prepared.append((number, sha, sorted(labels), body, record))

        print(
            f"PR #{number}: "
            f"checks={len(checks)}, "
            f"failed={len(failures)}, "
            f"protected={len(protected)}, "
            f"injection={injection}, "
            f"labels={sorted(labels)}"
        )

    print("\n=== EXECUTION ===")

    for number, sha, labels, body, record in prepared:
        pr = repository.get_pull(number)

        if pr.head.sha != sha or pr.state != "open":
            raise ValueError(f"PR #{number} changed before execution")

        issue = repository.get_issue(number)

        if args.publish:
            for label in labels:
                ensure_label(repository, label, True)

            existing_labels = {
                label.name for label in issue.get_labels()
            }

            for label in labels:
                if label not in existing_labels:
                    issue.add_to_labels(label)

            existing = existing_bot_comment(issue)

            if existing is None:
                comment = issue.create_comment(body)
                print(f"PR #{number}: posted triage comment")
            elif existing.body != body:
                existing.edit(body)
                comment = existing
                print(f"PR #{number}: updated existing triage comment")
            else:
                comment = existing
                print(f"PR #{number}: unchanged; skipped duplicate")

            record["comment_url"] = comment.html_url
            record["published"] = True
        else:
            print(f"PR #{number}: DRY RUN")

        records.append(record)
        save(records)

    print("\nEvidence:", EVIDENCE)
    print("Processed PRs:", len(records))
    print("Mode:", "LIVE COMMENTS AND LABELS" if args.publish else "DRY RUN")
    print("No merges, approvals, or CI reruns.")


if __name__ == "__main__":
    main()
