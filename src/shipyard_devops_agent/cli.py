"""Shipyard command-line interface."""

import argparse
import json
import os
import sys

from github import GithubException

from shipyard_devops_agent.ci_evidence import load_retry_evidence, triage_pull_request
from shipyard_devops_agent.github_reader import GitHubReader
from shipyard_devops_agent.pr_analysis import analyze_pull_request
from shipyard_devops_agent.webhook_delivery import validate_delivery_id
from shipyard_devops_agent.webhook_jobs import WebhookJobStore
from shipyard_devops_agent.webhook_worker import process_one
from shipyard_devops_agent.workflow_worker import process_workflow_one


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="shipyard",
        description="Shipyard DevOps Agent",
    )
    subparsers = parser.add_subparsers(
        dest="command",
        required=True,
    )

    run_parser = subparsers.add_parser(
        "run",
        help="Analyze a GitHub pull request",
    )
    run_parser.add_argument(
        "--repo",
        default=os.environ.get("GITHUB_REPOSITORY"),
        help="GitHub repository in owner/name format",
    )
    run_parser.add_argument(
        "--pr",
        type=int,
        required=True,
        help="Pull request number",
    )
    run_parser.add_argument(
        "--required-check",
        action="append",
        default=[],
        metavar="NAME",
        help="Expected CI check name; repeat for multiple checks",
    )
    run_parser.add_argument(
        "--dry-run",
        action="store_true",
        required=True,
        help="Analyze without making GitHub changes",
    )

    triage_parser = subparsers.add_parser(
        "triage",
        help="Diagnose failed GitHub Actions jobs",
    )
    triage_parser.add_argument("--repo", required=True)
    triage_parser.add_argument("--pr", type=int, required=True)
    triage_parser.add_argument(
        "--retry-evidence",
        help="Optional JSON file containing a local retry observation",
    )
    triage_parser.add_argument(
        "--dry-run",
        action="store_true",
        required=True,
    )

    worker_parser = subparsers.add_parser(
        "worker-once",
        help="Process at most one queued pull-request job",
    )
    worker_parser.add_argument(
        "--dry-run",
        action="store_true",
        required=True,
        help="Run read-only analysis without GitHub writes",
    )
    worker_parser.add_argument(
        "--required-check",
        action="append",
        default=None,
        metavar="NAME",
        help="Expected CI check name; repeat for multiple checks",
    )

    workflow_parser = subparsers.add_parser(
        "workflow-once",
        help="Process at most one queued GitHub Actions workflow run",
    )
    workflow_parser.add_argument(
        "--dry-run",
        action="store_true",
        required=True,
        help="Read CI evidence without GitHub writes",
    )

    status_parser = subparsers.add_parser(
        "job-status",
        help="Inspect a queued webhook job",
    )
    status_parser.add_argument(
        "--delivery-id",
        required=True,
        help="GitHub webhook delivery UUID",
    )

    retry_parser = subparsers.add_parser(
        "job-retry",
        help="Explicitly requeue a failed webhook job",
    )
    retry_parser.add_argument(
        "--delivery-id",
        required=True,
        help="GitHub webhook delivery UUID",
    )
    retry_parser.add_argument(
        "--dry-run",
        action="store_true",
        required=True,
        help="Requeue locally without GitHub writes",
    )

    replay_parser = subparsers.add_parser(
        "event-replay",
        help="Inspect an archived webhook event offline",
    )
    replay_parser.add_argument(
        "--delivery-id",
        required=True,
        help="GitHub webhook delivery UUID",
    )
    replay_parser.add_argument(
        "--dry-run",
        action="store_true",
        required=True,
        help="Inspect only; do not process jobs or write to GitHub",
    )

    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()

    if args.command in {
        "worker-once", "workflow-once", "job-status",
        "job-retry", "event-replay"
    }:
        database_path = os.environ.get(
            "SHIPYARD_DATABASE_PATH", "shipyard.db"
        )

        if (
            args.command in {"job-status", "job-retry", "event-replay"}
            and not validate_delivery_id(args.delivery_id)
        ):
            parser.error("--delivery-id must be a valid UUID.")

        if args.command in {"worker-once", "workflow-once"}:
            allowed_repository = os.environ.get(
                "SHIPYARD_ALLOWED_REPOSITORY", ""
            )
            if (
                not allowed_repository
                or allowed_repository.count("/") != 1
            ):
                parser.error(
                    "Set SHIPYARD_ALLOWED_REPOSITORY to OWNER/REPO."
                )

        try:
            store = WebhookJobStore(database_path)

            if args.command == "worker-once":
                result = process_one(
                    store,
                    allowed_repository=allowed_repository,
                    required_checks=args.required_check,
                )
            elif args.command == "workflow-once":
                result = process_workflow_one(
                    store,
                    allowed_repository=allowed_repository,
                )
            elif args.command == "event-replay":
                inspection = store.inspect_replay(args.delivery_id)
                if inspection is None:
                    print(json.dumps({"status": "not_found"}, indent=2))
                    return 1

                result = {
                    "status": "inspected",
                    "event": inspection,
                }
            elif args.command == "job-status":
                job = store.get_job(args.delivery_id)
                if job is None:
                    print(
                        json.dumps({"status": "not_found"}, indent=2)
                    )
                    return 1

                result = {
                    "status": "found",
                    "job": job,
                    "result": store.get_result(args.delivery_id),
                }
            else:
                changed = store.retry_failed(args.delivery_id)
                result = {
                    "status": "requeued" if changed else "not_requeued",
                    "delivery_id": args.delivery_id,
                }

        except (ValueError, RuntimeError, OSError, TimeoutError) as exc:
            # Avoid printing SDK exception details or credential material.
            print(
                f"Shipyard worker error: {type(exc).__name__}",
                file=sys.stderr,
            )
            return 1

        print(json.dumps(result, indent=2))
        return 0

    if args.command in {"run", "triage"}:
        if not args.repo or args.repo.count("/") != 1:
            parser.error("Provide a repository in OWNER/REPO format.")

        if args.pr < 1:
            parser.error("--pr must be a positive integer.")

        try:
            if args.command == "run":
                reader = GitHubReader.from_environment()
                report = analyze_pull_request(
                    reader,
                    args.repo,
                    args.pr,
                    required_checks=args.required_check,
                )
            else:
                evidence = (
                    load_retry_evidence(args.retry_evidence)
                    if args.retry_evidence else None
                )
                report = triage_pull_request(
                    args.repo, args.pr, retry_evidence=evidence
                )
        except (
            ValueError,
            GithubException,
            RuntimeError,
            OSError,
            TimeoutError,
            json.JSONDecodeError,
        ) as exc:
            print(f"Shipyard error: {exc}", file=sys.stderr)
            return 1

        print(json.dumps(report, indent=2))
        return 0

    return 1


if __name__ == "__main__":
    sys.exit(main())
