"""Safely publish four assessed GitHub App reviews with idempotency checks."""

import argparse
import json
import os
import re
from pathlib import Path

from shipyard_devops_agent.live_review_executor import (
    REPOSITORY,
    build_plan,
    get_app_client,
)

FINDINGS = Path("artifacts/live_reviews/findings.json")
EVIDENCE = Path("artifacts/live_reviews/published_reviews.json")
EXPECTED_PRS = (6, 7, 8, 9)
EXPECTED_BOT = "shipyard-devops-vikram[bot]"
REVIEW_MARKER = "Shipyard DevOps Agent security review."
HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")


def added_line_numbers(patch):
    """Return new-file line numbers introduced by a unified diff."""
    if not isinstance(patch, str) or not patch:
        raise ValueError("Missing or empty GitHub patch")

    added = set()
    current = None
    found_hunk = False

    for line in patch.splitlines():
        match = HUNK.match(line)
        if match:
            current = int(match.group(1))
            found_hunk = True
        elif line.startswith("@@"):
            raise ValueError("Unrecognized diff hunk")
        elif current is None:
            raise ValueError("Patch content before first hunk")
        elif line.startswith("+"):
            added.add(current)
            current += 1
        elif line.startswith(" "):
            current += 1
        elif line.startswith(("-", "\\")):
            pass
        else:
            raise ValueError("Unrecognized diff line")

    if not found_hunk:
        raise ValueError("No diff hunks found")

    return added


def existing_review(pr, sha):
    matches = []

    for review in pr.get_reviews():
        user = review.user
        login = user.login if user else ""
        body = review.body or ""

        if login == EXPECTED_BOT and body.startswith(REVIEW_MARKER):
            matches.append(review)

    for review in matches:
        if review.commit_id == sha:
            return review

    if matches:
        raise ValueError(
            f"PR #{pr.number} has a Shipyard review on another commit; "
            "manual inspection required"
        )

    return None


def save_evidence(records):
    EVIDENCE.parent.mkdir(parents=True, exist_ok=True)
    temporary = EVIDENCE.with_suffix(".json.tmp")
    temporary.write_text(
        json.dumps(
            {
                "repository": REPOSITORY,
                "review_type": "COMMENT",
                "github_app": EXPECTED_BOT,
                "records": records,
                "merges_performed": False,
                "ci_reruns_performed": False,
            },
            indent=2,
        ) + "\n",
        encoding="utf-8",
    )
    temporary.replace(EVIDENCE)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--publish", action="store_true")
    args = parser.parse_args()

    if args.publish and os.environ.get("SHIPYARD_ENABLE_REVIEW_WRITES") != "YES":
        raise SystemExit("Review writes not explicitly enabled")

    if os.environ.get("SHIPYARD_ALLOWED_REPOSITORY") != REPOSITORY:
        raise SystemExit("Repository allowlist mismatch")

    data = json.loads(FINDINGS.read_text(encoding="utf-8-sig"))
    plan = build_plan(data)

    if tuple(item["number"] for item in plan) != EXPECTED_PRS:
        raise ValueError("Unexpected PR plan")

    client = get_app_client()
    repository = client.get_repo(REPOSITORY)

    if repository.full_name.lower() != REPOSITORY.lower():
        raise ValueError("Wrong repository")

    checked = []

    print("\n=== PREFLIGHT: VERIFY ALL FOUR PRS ===")

    for item in plan:
        number = item["number"]
        pr = repository.get_pull(number)

        if pr.state != "open":
            raise ValueError(f"PR #{number} is not open")

        if pr.head.sha != item["head_sha"]:
            raise ValueError(f"PR #{number} SHA changed")

        files = {file.filename: file for file in pr.get_files()}

        for comment in item["comments"]:
            path = comment["path"]
            line = comment["line"]

            if path not in files:
                raise ValueError(
                    f"PR #{number}: comment path is not in changed files"
                )

            valid_lines = added_line_numbers(
                getattr(files[path], "patch", None)
            )

            if line not in valid_lines:
                raise ValueError(
                    f"PR #{number}: {path}:{line} is not an added diff line"
                )

        previous = existing_review(pr, item["head_sha"])

        print(
            f"PR #{number}: SHA valid; "
            f"{len(item['comments'])} inline positions valid; "
            f"{'ALREADY POSTED' if previous else 'READY'}"
        )

        checked.append((item, pr, previous))

    print("\nAll preflight checks passed.")

    if not args.publish:
        print("DRY RUN ONLY. NO GITHUB WRITES.")
        return

    records = []

    print("\n=== PUBLISH / VERIFY REVIEWS ===")

    for item, pr, previous in checked:
        number = item["number"]

        # Recheck immediately before each write.
        current = repository.get_pull(number)

        if current.state != "open" or current.head.sha != item["head_sha"]:
            raise ValueError(
                f"PR #{number} changed immediately before publishing"
            )

        review = existing_review(current, item["head_sha"])

        if review is None:
            if previous is not None:
                raise ValueError(
                    f"PR #{number}: existing review disappeared"
                )

            # Revalidate current patch immediately before writing.
            current_files = {
                file.filename: file for file in current.get_files()
            }

            for comment in item["comments"]:
                file = current_files.get(comment["path"])
                if file is None:
                    raise ValueError("Comment file disappeared")

                if comment["line"] not in added_line_numbers(
                    getattr(file, "patch", None)
                ):
                    raise ValueError("Comment diff position changed")

            review = current.create_review(
                commit=repository.get_commit(item["head_sha"]),
                body=item["body"],
                event="COMMENT",
                comments=item["comments"],
            )

            print(f"PR #{number}: POSTED review #{review.id}")
        else:
            print(f"PR #{number}: SKIPPED existing review #{review.id}")

        # Verify using a fresh GitHub API read.
        verified = None

        for candidate in repository.get_pull(number).get_reviews():
            if candidate.id == review.id:
                verified = candidate
                break

        if verified is None:
            raise ValueError(
                f"PR #{number}: review could not be verified"
            )

        author = verified.user.login if verified.user else ""

        if author != EXPECTED_BOT:
            raise ValueError(
                f"PR #{number}: unexpected review author {author}"
            )

        if verified.commit_id != item["head_sha"]:
            raise ValueError(
                f"PR #{number}: review commit mismatch"
            )

        if not (verified.body or "").startswith(REVIEW_MARKER):
            raise ValueError(
                f"PR #{number}: review body mismatch"
            )

        url = (
            f"https://github.com/{REPOSITORY}/pull/{number}"
            f"#pullrequestreview-{verified.id}"
        )

        record = {
            "pr": number,
            "head_sha": item["head_sha"],
            "review_id": verified.id,
            "review_url": url,
            "author": author,
            "event": "COMMENT",
            "finding_rules": item["rules"],
            "planned_inline_comments": len(item["comments"]),
            "verified": True,
        }

        records.append(record)
        save_evidence(records)

        print(f"VERIFIED: {url}")

    if len(records) != 4:
        raise ValueError("Incomplete publication evidence")

    print("\nSUCCESS: FOUR GITHUB APP REVIEWS VERIFIED")
    print(f"Evidence: {EVIDENCE}")
    print("No merges, approvals, or CI reruns performed.")


if __name__ == "__main__":
    main()
