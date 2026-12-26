"""Shipyard command-line interface."""

import argparse
import json
import os
import sys

from github import GithubException

from shipyard_devops_agent.ci_evidence import load_retry_evidence, triage_pull_request
from shipyard_devops_agent.github_reader import GitHubReader
from shipyard_devops_agent.pr_analysis import analyze_pull_request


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

    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()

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

