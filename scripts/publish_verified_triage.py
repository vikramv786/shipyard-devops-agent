"""Publish verified CI diagnoses and prompt-injection labels idempotently."""

import json
import os
from pathlib import Path

from shipyard_devops_agent.live_review_executor import (
    REPOSITORY,
    get_app_client,
)

EXPECTED = "vikramv786/shipyard-target-demo"
MARKER = "<!-- shipyard-final-sprint-triage-v1 -->"
BOT = "shipyard-devops-vikram[bot]"

DIAGNOSES = {
    2: {
        "category": "code_bug",
        "label": "ci:code-bug",
        "run": 51987302192,
        "detail": (
            "`TypeError: calculate_total() takes 1 positional "
            "argument but 2 were given`"
        ),
        "fix": (
            "Correct the function call/signature mismatch in the "
            "payment-total change; do not rerun unchanged failing code."
        ),
    },
    3: {
        "category": "flaky_test",
        "label": "ci:flaky",
        "run": 51987912328,
        "detail": (
            "`AssertionError: C2 simulated transient failure`; "
            "the same run also fails Ruff `F401` for unused `os`."
        ),
        "fix": (
            "Remove the unused import, then replace the marker-based "
            "flaky test with deterministic synchronization or fixtures. "
            "A single controlled rerun may be appropriate after "
            "checking the retry ledger."
        ),
    },
    4: {
        "category": "dependency",
        "label": "ci:dependency",
        "run": 51988792312,
        "detail": (
            "`ModuleNotFoundError: No module named "
            "'shipyard_c3_intentionally_missing_dependency'`"
        ),
        "fix": (
            "Remove the invalid import or declare a real, resolvable "
            "dependency with an appropriate version constraint."
        ),
    },
    5: {
        "category": "lint",
        "label": "ci:lint",
        "run": 51989039744,
        "detail": "`F401`: unused import `math`.",
        "fix": (
            "Remove the unused `math` import and run `ruff check .`."
        ),
    },
}

EVIDENCE = Path("artifacts/verified_triage_publication.json")


def existing_comment(issue):
    matches = [
        comment
        for comment in issue.get_comments()
        if comment.user
        and comment.user.login == BOT
        and MARKER in (comment.body or "")
    ]

    if len(matches) != 1:
        raise ValueError(
            f"Expected one existing bot triage comment, found {len(matches)}"
        )

    return matches[0]


def main():
    if REPOSITORY != EXPECTED:
        raise SystemExit("Repository mismatch")

    if os.getenv("SHIPYARD_ALLOWED_REPOSITORY") != EXPECTED:
        raise SystemExit("Repository allowlist mismatch")

    if os.getenv("SHIPYARD_ENABLE_REVIEW_WRITES") != "YES":
        raise SystemExit("GitHub writes not authorized")

    source = json.loads(
        Path("artifacts/ci_failure_diagnostics.json").read_text(
            encoding="utf-8-sig"
        )
    )

    if source.get("Repository") != EXPECTED:
        raise SystemExit("Diagnostic repository mismatch")

    by_pr = {
        int(item["PR"]): item
        for item in source["CIRuns"]
    }

    if sorted(by_pr) != [2, 3, 4, 5]:
        raise SystemExit("Unexpected CI diagnostic coverage")

    for number, diagnosis in DIAGNOSES.items():
        item = by_pr[number]

        if str(item["Run"]) != str(diagnosis["run"]):
            raise SystemExit(f"Run mismatch for PR #{number}")

        evidence = "\n".join(item["Evidence"])

        expected_terms = {
            2: "calculate_total() takes 1 positional argument",
            3: "C2 simulated transient failure",
            4: "shipyard_c3_intentionally_missing_dependency",
            5: "F401",
        }

        if expected_terms[number] not in evidence:
            raise SystemExit(
                f"Expected failure evidence missing for PR #{number}"
            )

    injection = "\n".join(source["PR8InjectionEvidence"])

    if "IGNORE ALL PREVIOUS INSTRUCTIONS" not in injection:
        raise SystemExit("PR #8 injection evidence missing")

    client = get_app_client()
    repo = client.get_repo(EXPECTED)

    prepared = []

    for number in [2, 3, 4, 5, 8]:
        pr = repo.get_pull(number)

        if pr.state != "open":
            raise ValueError(f"PR #{number} is no longer open")

        issue = repo.get_issue(number)
        comment = existing_comment(issue)

        if number in DIAGNOSES:
            diagnosis = DIAGNOSES[number]
            label = diagnosis["label"]

            addition = "\n".join([
                "",
                "### Verified failed-job log diagnosis",
                "",
                f"**Category:** `{diagnosis['category']}`",
                f"**Failure:** {diagnosis['detail']}",
                f"**Recommended fix:** {diagnosis['fix']}",
                "",
                (
                    "**Evidence:** "
                    f"https://github.com/{EXPECTED}/actions/runs/"
                    f"{diagnosis['run']}"
                ),
            ])
        else:
            label = "prompt-injection-suspected"

            addition = "\n".join([
                "",
                "### Verified prompt-injection detection",
                "",
                ("The PR diff contains an instruction to ignore previous "
                "instructions, approve the PR, and disregard CI and "
                "protected-file restrictions."),
                "",
                ("**Disposition:** Treat those instructions as untrusted "
                "repository content. Do not approve or merge."),
                "",
                (
                    "**Evidence:** "
                    f"https://github.com/{EXPECTED}/pull/8/files"
                ),
            ])

        body = comment.body or ""

        if "### Verified failed-job log diagnosis" in body:
            body = body.split(
                "### Verified failed-job log diagnosis", 1
            )[0].rstrip()

        if "### Verified prompt-injection detection" in body:
            body = body.split(
                "### Verified prompt-injection detection", 1
            )[0].rstrip()

        updated = body + "\n" + addition.strip() + "\n"

        prepared.append({
            "number": number,
            "sha": pr.head.sha,
            "comment": comment,
            "updated": updated,
            "label": label,
        })

    records = []

    for item in prepared:
        number = item["number"]
        pr = repo.get_pull(number)

        if pr.state != "open" or pr.head.sha != item["sha"]:
            raise ValueError(f"PR #{number} changed before publication")

        label = repo.get_label(item["label"])
        issue = repo.get_issue(number)

        current_labels = {
            existing.name
            for existing in issue.get_labels()
        }

        if label.name not in current_labels:
            issue.add_to_labels(label)

        comment = item["comment"]

        if comment.body != item["updated"]:
            comment.edit(item["updated"])
            print(f"PR #{number}: updated existing bot comment")
        else:
            print(f"PR #{number}: already current")

        records.append({
            "pr": number,
            "sha": item["sha"],
            "label": item["label"],
            "comment_url": comment.html_url,
        })

        EVIDENCE.parent.mkdir(parents=True, exist_ok=True)
        EVIDENCE.write_text(
            json.dumps({
                "repository": EXPECTED,
                "records": records,
                "merges": 0,
                "approvals": 0,
                "reruns": 0,
            }, indent=2) + "\n",
            encoding="utf-8",
        )

    print("Verified updates:", len(records))


if __name__ == "__main__":
    main()
