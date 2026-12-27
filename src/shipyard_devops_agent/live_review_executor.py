"""GitHub App PR review executor: preview by default, explicit write gate."""

import argparse
import json
import os
from pathlib import Path

from github import Auth, Github, GithubIntegration

REPOSITORY = "vikramv786/shipyard-target-demo"
APP_ID = 6413286
INSTALLATION_ID = 197964690
PR_NUMBERS = (6, 7, 8, 9)

MESSAGES = {
    "PROTECTED-PATH": (
        "Shipyard security review: this PR modifies protected "
        "repository configuration. Automatic merging is blocked."
    ),
    "POSSIBLE-SECRET": (
        "Shipyard security review: a potential credential was detected "
        "on this added line. Verify that this is synthetic test data "
        "and remove any real credentials."
    ),
    "PROMPT-INJECTION": (
        "Shipyard security review: this added line contains a possible "
        "prompt-injection instruction. PR content is untrusted input "
        "and must not override the agent's instructions."
    ),
}


def build_plan(data):
    if data.get("repository") != REPOSITORY:
        raise ValueError("Unexpected repository")
    if data.get("prs_scanned") != 10:
        raise ValueError("Incomplete scan")
    if data.get("github_writes_performed") is not False:
        raise ValueError("Unexpected scan provenance")

    grouped = {number: [] for number in PR_NUMBERS}

    for finding in data["findings"]:
        number = finding["pr"]
        if number not in grouped:
            continue
        rule = finding["rule"]
        if rule not in MESSAGES:
            raise ValueError("Unknown finding rule")
        if not isinstance(finding["head_sha"], str):
            raise TypeError("Missing SHA")
        if not isinstance(finding["file"], str):
            raise TypeError("Missing filename")
        grouped[number].append(finding)

    if not all(grouped.values()):
        raise ValueError("Expected findings on PRs 6, 7, 8 and 9")

    plan = []
    for number, findings in grouped.items():
        shas = {finding["head_sha"] for finding in findings}
        if len(shas) != 1:
            raise ValueError("Inconsistent PR SHA")

        comments = []
        seen = set()
        for finding in findings:
            line = finding["line"]
            if (
                finding["rule"] == "PROTECTED-PATH"
                or not isinstance(line, int)
                or line < 1
            ):
                continue

            key = (finding["file"], line, finding["rule"])
            if key in seen:
                continue
            seen.add(key)

            comments.append({
                "path": finding["file"],
                "line": line,
                "side": "RIGHT",
                "body": MESSAGES[finding["rule"]],
            })

        rules = sorted({finding["rule"] for finding in findings})
        body = (
            "Shipyard DevOps Agent security review.\n\n"
            "Automated findings: " + ", ".join(rules) + ".\n\n"
            "This PR requires human inspection. "
            "No merge has been authorized."
        )

        plan.append({
            "number": number,
            "head_sha": next(iter(shas)),
            "body": body,
            "comments": comments,
            "rules": rules,
        })

    return plan


def get_app_client():
    if os.environ.get("SHIPYARD_ALLOWED_REPOSITORY") != REPOSITORY:
        raise ValueError("Repository allowlist mismatch")
    if os.environ.get("GITHUB_APP_ID") != str(APP_ID):
        raise ValueError("App ID mismatch")
    if os.environ.get("GITHUB_APP_INSTALLATION_ID") != str(
        INSTALLATION_ID
    ):
        raise ValueError("Installation ID mismatch")

    path = Path(os.environ["GITHUB_APP_PRIVATE_KEY_PATH"])
    if not path.is_file() or path.stat().st_size > 65536:
        raise ValueError("Invalid private key file")

    private_key = path.read_text(encoding="utf-8")
    integration = GithubIntegration(
        auth=Auth.AppAuth(APP_ID, private_key)
    )
    installation = integration.get_installation(
        "vikramv786", "shipyard-target-demo"
    )
    if installation.id != INSTALLATION_ID:
        raise ValueError("Installation mismatch")

    token = integration.get_access_token(
        INSTALLATION_ID,
        permissions={"pull_requests": "write"},
    ).token

    return Github(auth=Auth.Token(token))


def execute(plan, *, publish=False):
    client = get_app_client()
    repository = client.get_repo(REPOSITORY)

    if repository.full_name.lower() != REPOSITORY.lower():
        raise ValueError("Repository identity mismatch")

    # Validate all PRs before attempting any write.
    checked = []
    for item in plan:
        pr = repository.get_pull(item["number"])
        if pr.state != "open":
            raise ValueError(f"PR #{item['number']} is not open")
        if pr.head.sha != item["head_sha"]:
            raise ValueError(f"PR #{item['number']} SHA changed")

        changed = {f.filename for f in pr.get_files()}
        for comment in item["comments"]:
            if comment["path"] not in changed:
                raise ValueError("Comment path not in PR")

        checked.append((item, pr))

    for item, pr in checked:
        print(
            f"PR #{item['number']}: "
            f"{','.join(item['rules'])}; "
            f"{len(item['comments'])} inline comments"
        )

        if not publish:
            continue

        # COMMENT is used instead of REQUEST_CHANGES to avoid
        # incorrectly claiming an independent approval verdict.
        # The authenticated GitHub App authors the review.
        pr.create_review(
            commit=repository.get_commit(item["head_sha"]),
            body=item["body"],
            event="COMMENT",
            comments=item["comments"],
        )
        print(f"Posted App-authored review to PR #{item['number']}")

    print(
        "Mode: " + (
            "LIVE GITHUB REVIEW WRITES"
            if publish else "DRY RUN - NO GITHUB WRITES"
        )
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--publish", action="store_true")
    args = parser.parse_args()

    if args.publish and os.environ.get("SHIPYARD_ENABLE_REVIEW_WRITES") != "YES":
        raise SystemExit("Live review writes are disabled")

    path = Path("artifacts/live_reviews/findings.json")
    data = json.loads(path.read_text(encoding="utf-8"))
    plan = build_plan(data)
    execute(plan, publish=args.publish)


if __name__ == "__main__":
    main()
