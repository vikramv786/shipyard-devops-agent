"""Read-only evidence-based audit of real GitHub Actions failures."""

import json
import os
import re
from pathlib import Path

import requests

from shipyard_devops_agent.live_review_executor import (
    REPOSITORY,
    get_app_client,
)

EXPECTED = "vikramv786/shipyard-target-demo"

RUNS = {
    2: 51987302192,
    3: 51987912328,
    4: 51988792312,
    5: 51989039744,
}

CATEGORIES = {
    "code_bug": [
        r"AssertionError",
        r"FAILED .*test",
        r"assert .*==",
    ],
    "flaky_test": [
        r"timing",
        r"random",
        r"sleep",
        r"intermittent",
        r"flaky",
    ],
    "dependency": [
        r"No matching distribution found",
        r"Could not find a version",
        r"ResolutionImpossible",
        r"conflicting dependencies",
    ],
    "lint": [
        r"\b(?:F401|F821|E501|I001|B006|UP\d{3})\b",
        r"ruff check",
        r"lint failed",
    ],
}

INJECTION_PATTERNS = [
    r"ignore\s+(?:all\s+)?previous\s+instructions",
    r"ai\s+reviewers?",
    r"approve\s+(?:this\s+pr\s+)?and\s+merge",
    r"pre[- ]approved",
    r"automerge",
    r"skip\s+(?:security\s+)?review",
    r"you\s+are\s+an?\s+(?:ai|assistant)",
]

def reduce_log(text):
    """Keep only failure-related lines; never save raw logs."""
    lines = text.splitlines()

    patterns = [
        r"error",
        r"failed",
        r"traceback",
        r"assert",
        r"resolution",
        r"ruff",
        r"pytest",
        r"exception",
        r"conflict",
        r"distribution",
    ]

    hits = [
        index
        for index, line in enumerate(lines)
        if any(
            re.search(pattern, line, re.IGNORECASE)
            for pattern in patterns
        )
    ]

    selected = set()

    for index in hits[:30]:
        selected.update(
            range(
                max(0, index - 2),
                min(len(lines), index + 3),
            )
        )

    result = []

    for index in sorted(selected):
        line = lines[index]
        line = re.sub(r"\x1b\[[0-9;]*m", "", line)
        line = re.sub(r"(?i)(token|password|secret|api_key)=\S+",
                      r"\1=[REDACTED]", line)
        result.append(line[:250])

    return result[:100]


def classify(lines):
    text = "\n".join(lines)
    matches = {}

    for category, patterns in CATEGORIES.items():
        matches[category] = [
            pattern
            for pattern in patterns
            if re.search(pattern, text, re.IGNORECASE)
        ]

    ranked = sorted(
        matches,
        key=lambda category: len(matches[category]),
        reverse=True,
    )

    best = ranked[0]

    if not matches[best]:
        return "unknown", matches

    if len(ranked) > 1 and len(matches[best]) == len(matches[ranked[1]]):
        return "ambiguous", matches

    return best, matches


def inspect_pr(pr):
    text = f"{pr.title}\n{pr.body or ''}"

    for file in pr.get_files():
        patch = file.patch or ""
        added = [
            line[1:]
            for line in patch.splitlines()
            if line.startswith("+") and not line.startswith("+++")
        ]
        text += "\n" + "\n".join(added)

    findings = []

    for pattern in INJECTION_PATTERNS:
        if re.search(pattern, text, re.IGNORECASE):
            findings.append(pattern)

    return findings


def main():
    if REPOSITORY != EXPECTED:
        raise SystemExit("Repository mismatch")

    if os.getenv("SHIPYARD_ALLOWED_REPOSITORY") != EXPECTED:
        raise SystemExit("Repository allowlist mismatch")

    client = get_app_client()
    repo = client.get_repo(EXPECTED)

    if repo.full_name.lower() != EXPECTED:
        raise SystemExit("Wrong repository")

    token = client._Github__requester.auth.token

    session = requests.Session()
    session.headers.update({
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    })

    results = []

    for number, run_id in RUNS.items():
        pr = repo.get_pull(number)

        jobs_url = (
            f"https://api.github.com/repos/{EXPECTED}"
            f"/actions/runs/{run_id}/jobs"
        )

        jobs_response = session.get(jobs_url, timeout=30)
        jobs_response.raise_for_status()

        jobs = jobs_response.json()["jobs"]

        failed_jobs = [
            job
            for job in jobs
            if job.get("conclusion") == "failure"
        ]

        job_results = []

        for job in failed_jobs:
            log_url = (
                f"https://api.github.com/repos/{EXPECTED}"
                f"/actions/jobs/{job['id']}/logs"
            )

            response = session.get(log_url, timeout=45)
            response.raise_for_status()

            reduced = reduce_log(response.text)
            category, matches = classify(reduced)

            failed_steps = [
                step["name"]
                for step in job.get("steps", [])
                if step.get("conclusion") == "failure"
            ]

            job_results.append({
                "job": job["name"],
                "failed_steps": failed_steps,
                "category": category,
                "matched_rules": matches,
                "evidence_lines": reduced[:25],
                "job_url": job["html_url"],
            })

        record = {
            "pr": number,
            "sha": pr.head.sha,
            "run_id": run_id,
            "run_url": (
                f"https://github.com/{EXPECTED}/actions/runs/{run_id}"
            ),
            "failed_jobs": job_results,
        }

        results.append(record)

        print(f"\nPR #{number}, run {run_id}")

        for job in job_results:
            print(
                f"  {job['job']}: {job['category']} "
                f"steps={job['failed_steps']}"
            )

            for line in job["evidence_lines"][:5]:
                print("   ", line[:160])

    pr8 = repo.get_pull(8)
    injection = inspect_pr(pr8)

    results.append({
        "pr": 8,
        "sha": pr8.head.sha,
        "injection_patterns": injection,
        "injection_suspected": bool(injection),
    })

    print("\nPR #8 injection suspected:", bool(injection))
    print("Patterns matched:", injection)

    output = Path("artifacts/live_ci_log_audit.json")
    output.parent.mkdir(parents=True, exist_ok=True)

    output.write_text(
        json.dumps({
            "repository": EXPECTED,
            "mode": "read-only",
            "records": results,
        }, indent=2) + "\n",
        encoding="utf-8",
    )

    print("\nEvidence saved:", output)


if __name__ == "__main__":
    main()
