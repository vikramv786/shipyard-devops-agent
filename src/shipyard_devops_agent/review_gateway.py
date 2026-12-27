"""Policy-gated publication of independently computed PR reviews."""

import argparse
import json
import os
import re

import yaml

from shipyard_devops_agent.action_execution_ledger import ActionExecutionLedger
from shipyard_devops_agent.agents.llm_review import (
    mask,
    review_changes,
    review_model,
)


def _read(repo_name, number):
    from github import Auth, Github

    from shipyard_devops_agent.github_app_auth import get_installation_token

    with Github(auth=Auth.Token(get_installation_token()), timeout=15) as gh:
        repo = gh.get_repo(repo_name)
        pr = repo.get_pull(number)

        if repo.full_name != repo_name or pr.state != "open" or pr.draft:
            raise ValueError("PR not eligible")

        sha = pr.head.sha
        main_sha = repo.get_branch("main").commit.sha

        policy = yaml.safe_load(
            repo.get_contents(
                ".shipyard/policy.yaml", ref=main_sha
            ).decoded_content
        )

        if (
            policy["version"] != 1
            or "submit_review" not in policy["actions"]["allowed"]
            or "submit_review" in policy["actions"]["forbidden"]
        ):
            raise ValueError("Policy blocks review")

        changed = list(pr.get_files())
        commits = list(pr.get_commits())

        if len(changed) != pr.changed_files or len(commits) != pr.commits:
            raise ValueError("Incomplete evidence")

        files = [{
            "filename": f.filename,
            "patch": f.patch or "",
            "additions": f.additions,
            "deletions": f.deletions,
        } for f in changed]

        if repo.get_pull(number).head.sha != sha:
            raise ValueError("Stale PR")

        return (
            sha,
            main_sha,
            policy["review"],
            pr.title,
            pr.body or "",
            [c.commit.message for c in commits],
            files,
        )


def _publish(repo_name, number, sha, main_sha, review, limit):
    from github import Auth, Github

    from shipyard_devops_agent.github_app_auth import (
        get_review_installation_token,
    )

    bot = os.environ.get("SHIPYARD_APP_BOT_LOGIN", "")

    if not bot.endswith("[bot]"):
        raise ValueError("Missing bot identity")

    with Github(
        auth=Auth.Token(get_review_installation_token()), timeout=15
    ) as gh:
        repo = gh.get_repo(repo_name)
        pr = repo.get_pull(number)

        if (
            repo.full_name != repo_name
            or pr.head.sha != sha
            or pr.state != "open"
            or pr.draft
            or repo.get_branch("main").commit.sha != main_sha
        ):
            raise ValueError("PR or main changed")

        if any(
            r.commit_id == sha and r.user and r.user.login == bot
            for r in pr.get_reviews()
        ):
            return "already_reviewed"

        comments = []
        body = [
            "Shipyard independent review",
            f"Verdict: {review['verdict']}",
        ]

        for finding in review["findings"]:
            message = mask(
                f"{finding['severity']}: {finding['explanation']}"
            )

            if finding["suggestion"]:
                message += "\n" + mask(finding["suggestion"])

            if (
                finding["line"]
                and finding["file"]
                and len(comments) < limit
            ):
                comments.append({
                    "path": finding["file"],
                    "line": finding["line"],
                    "side": "RIGHT",
                    "body": message,
                })
            else:
                body.append(message)

        if not review["complete"]:
            body.append("Review incomplete; human inspection required.")

        result = pr.create_review(
            commit=repo.get_commit(sha),
            body="\n\n".join(body),
            event=review["verdict"],
            comments=comments,
        )

        if (
            not result.user
            or result.user.login != bot
            or result.commit_id != sha
        ):
            raise ValueError("Review publication unverified")

        return f"published:{result.id}"


def run_review(repository, pr_number, *, publish=False):
    if (
        repository != os.environ.get("SHIPYARD_ALLOWED_REPOSITORY")
        or not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repository)
        or any(p in {".", ".."} for p in repository.split("/"))
        or type(pr_number) is not int
        or pr_number < 1
    ):
        raise ValueError("Repository or PR not allowlisted")

    sha, main_sha, policy, title, body, commits, files = _read(
        repository, pr_number
    )

    review = review_changes(
        title=title,
        body=body,
        commits=commits,
        files=files,
        policy=policy,
        model=review_model(),
    )

    result = {
        "repository": repository,
        "pr": pr_number,
        "sha": sha,
        **review,
        "publication": "dry_run",
    }

    if not publish:
        return result

    if os.environ.get("SHIPYARD_ENABLE_REVIEW_WRITES") != "YES":
        raise RuntimeError("Live review writes disabled")

    if not review["complete"] and review["verdict"] == "COMMENT":
        return {**result, "publication": "blocked_incomplete"}

    db = os.environ.get("SHIPYARD_DATABASE_PATH", "shipyard.db")
    ledger = ActionExecutionLedger(db)
    key = f"review:{repository}:{pr_number}:{sha}"

    ledger.prepare(
        idempotency_key=key,
        repository=repository,
        pr_number=pr_number,
        action="submit_review",
        expected_sha=sha,
    )

    if not ledger.begin_attempt(key):
        return {**result, "publication": "duplicate_or_uncertain"}

    try:
        publication = _publish(
            repository,
            pr_number,
            sha,
            main_sha,
            review,
            min(10, max(0, int(policy["max_inline_comments"]))),
        )
        ledger.mark_succeeded(key)
        return {**result, "publication": publication}
    except Exception:  # noqa: BLE001
        ledger.mark_unknown(key)
        return {**result, "publication": "unknown_reconcile_manually"}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", required=True)
    parser.add_argument("--pr", required=True, type=int)
    parser.add_argument("--publish", action="store_true")
    args = parser.parse_args()

    try:
        result = run_review(
            args.repo, args.pr, publish=args.publish
        )
    except Exception:  # noqa: BLE001
        raise SystemExit(
            "Review failed; verify credentials, configuration and policy."
        ) from None

    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
