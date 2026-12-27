import argparse
import json
import os
import sqlite3
from contextlib import closing
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from shipyard_devops_agent.approval_queue import ApprovalQueue
from shipyard_devops_agent.ci_evidence import run_gh, triage_pull_request
from shipyard_devops_agent.merge_gateway import preview_merge, run_merge
from shipyard_devops_agent.review_gateway import run_review
from shipyard_devops_agent.workflow_triage import triage_workflow_run


class State(TypedDict, total=False):
    repository: str
    pr: int
    sha: str
    event: str
    run_id: int
    live: bool
    database: str
    ci: dict
    review: dict
    policy: dict
    result: dict


def current_pr(repository, number):
    return json.loads(run_gh(
        "pr", "view", str(number),
        "--repo", repository,
        "--json", "headRefOid,state,isDraft",
    ))


def ci_node(state):
    if state["event"] == "workflow_run":
        result = triage_workflow_run(
            state["repository"], state["run_id"]
        )
    else:
        result = triage_pull_request(
            state["repository"], state["pr"]
        )

    if result["head_sha"] != state["sha"]:
        raise ValueError("Stale CI evidence")

    return {"ci": result}


def review_node(state):
    result = run_review(
        state["repository"],
        state["pr"],
        publish=state["live"],
    )

    if result["sha"] != state["sha"]:
        raise ValueError("Stale review evidence")

    return {"review": result}


def gate_node(state):
    repository = state["repository"]
    number = state["pr"]
    sha = state["sha"]

    current = current_pr(repository, number)

    if (
        current["headRefOid"] != sha
        or current["state"] != "OPEN"
        or current["isDraft"]
    ):
        return {"result": {
            "decision": "BLOCK",
            "reason": "PR changed or is no longer eligible",
        }}

    policy = preview_merge(repository, number, sha)
    result = policy

    review = state["review"]

    if (
        state["live"]
        and review["complete"]
        and review["verdict"] == "APPROVE"
    ):
        if policy["decision"] == "NEEDS_APPROVAL":
            ApprovalQueue(state["database"]).request(
                repository=repository,
                pr_number=number,
                expected_sha=sha,
            )

        elif policy["decision"] == "ALLOW":
            result = run_merge(
                repository=repository,
                pr_number=number,
                expected_sha=sha,
                database_path=state["database"],
                dry_run=False,
            )

    return {"policy": policy, "result": result}


def subgraph(name, node):
    graph = StateGraph(State)
    graph.add_node(name, node)
    graph.add_edge(START, name)
    graph.add_edge(name, END)
    return graph.compile()


def build_supervisor():
    graph = StateGraph(State)

    graph.add_node("ci", subgraph("triage", ci_node))
    graph.add_node("review", subgraph("review_pr", review_node))
    graph.add_node("gate", gate_node)

    graph.add_conditional_edges(
        START,
        lambda s: "ci" if s["event"] == "workflow_run" else "review",
        {"ci": "ci", "review": "review"},
    )

    graph.add_conditional_edges(
        "ci",
        lambda s: "review" if s["event"] == "workflow_run" else "gate",
        {"review": "review", "gate": "gate"},
    )

    graph.add_conditional_edges(
        "review",
        lambda s: "gate" if s["event"] == "workflow_run" else "ci",
        {"gate": "gate", "ci": "ci"},
    )

    graph.add_edge("gate", END)

    return graph.compile()


def save_state(state):
    summary = {
        "repository": state["repository"],
        "pr": state["pr"],
        "sha": state["sha"],
        "event": state["event"],
        "review_verdict": state["review"]["verdict"],
        "review_complete": state["review"]["complete"],
        "review_trace": state["review"]["trace"],
        "ci_status": state["ci"]["triage_status"],
        "policy": state.get("policy", {}),
        "result": state["result"],
    }

    with closing(sqlite3.connect(state["database"])) as db, db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS supervisor_state (
                repository TEXT NOT NULL,
                pr_number INTEGER NOT NULL,
                head_sha TEXT NOT NULL,
                summary TEXT NOT NULL,
                updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (repository, pr_number, head_sha)
            )
        """)

        db.execute("""
            INSERT INTO supervisor_state
                (repository, pr_number, head_sha, summary)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(repository, pr_number, head_sha)
            DO UPDATE SET
                summary = excluded.summary,
                updated_at = CURRENT_TIMESTAMP
        """, (
            state["repository"],
            state["pr"],
            state["sha"],
            json.dumps(summary),
        ))

    return summary


def handle_event(
    repository, number, *, run_id=0, live=False, expected_sha=None
):
    if repository != os.environ.get("SHIPYARD_ALLOWED_REPOSITORY"):
        raise ValueError("Repository not allowlisted")

    if live and os.environ.get("SHIPYARD_ENABLE_REVIEW_WRITES") != "YES":
        raise ValueError("Live review publication is disabled")

    current = current_pr(repository, number)

    if expected_sha is not None and current["headRefOid"] != expected_sha:
        return {"status": "ignored", "reason": "Stale event SHA"}

    if current["state"] != "OPEN" or current["isDraft"]:
        return {"status": "ignored"}

    state = build_supervisor().invoke({
        "repository": repository,
        "pr": number,
        "sha": current["headRefOid"],
        "event": "workflow_run" if run_id else "pull_request",
        "run_id": run_id,
        "live": live,
        "database": os.environ.get(
            "SHIPYARD_DATABASE_PATH", "shipyard.db"
        ),
    })

    return save_state(state)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", required=True)
    parser.add_argument("--pr", required=True, type=int)
    parser.add_argument("--run-id", type=int, default=0)

    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--live", action="store_true")

    args = parser.parse_args()

    print(json.dumps(handle_event(
        args.repo,
        args.pr,
        run_id=args.run_id,
        live=args.live,
    ), indent=2))


if __name__ == "__main__":
    main()
