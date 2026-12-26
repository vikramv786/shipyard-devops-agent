"""Shipyard command-line interface."""

import argparse
import json
import os
import sys

from github import GithubException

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

    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()

    if args.command == "run":
        if not args.repo or args.repo.count("/") != 1:
            parser.error(
                "Provide --repo OWNER/REPO or set GITHUB_REPOSITORY."
            )

        if args.pr < 1:
            parser.error("--pr must be a positive integer.")

        try:
            reader = GitHubReader.from_environment()
            report = analyze_pull_request(
                reader,
                args.repo,
                args.pr,
                required_checks=args.required_check,
            )
        except (ValueError, GithubException) as exc:
            print(f"Shipyard error: {exc}", file=sys.stderr)
            return 1

        print(json.dumps(report, indent=2))
        return 0

    return 1


if __name__ == "__main__":
    sys.exit(main())
