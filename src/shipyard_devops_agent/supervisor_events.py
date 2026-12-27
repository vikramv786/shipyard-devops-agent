import argparse
import hashlib
import json
import os
import re
import sqlite3
from contextlib import closing
from pathlib import Path

from shipyard_devops_agent.ci_evidence import run_gh
from shipyard_devops_agent.supervisor_gateway import handle_event
from shipyard_devops_agent.webhook_delivery import validate_delivery_id
from shipyard_devops_agent.webhook_jobs import WebhookJobStore
from shipyard_devops_agent.webhook_payload import (
    is_action_supported,
    validate_event_payload,
)


def dispatch(event_name, payload, *, live=False):
    if not validate_event_payload(event_name, payload):
        raise ValueError("Invalid event payload")

    repository = payload["repository"]["full_name"]

    if repository != os.environ.get("SHIPYARD_ALLOWED_REPOSITORY"):
        return {"status": "ignored", "reason": "Repository not allowed"}

    if not is_action_supported(event_name, payload["action"]):
        return {"status": "ignored", "reason": "Unsupported action"}

    sender = payload.get("sender", {}).get("login", "")

    if sender and sender.endswith("[bot]"):
        return {"status": "ignored", "reason": "Bot event"}

    if event_name == "pull_request":
        pr = payload["pull_request"]

        if pr.get("draft"):
            return {"status": "ignored", "reason": "Draft PR"}

        sha = pr.get("head", {}).get("sha", "")

        if not re.fullmatch(r"[0-9a-f]{40}", sha):
            raise ValueError("Missing PR head SHA")

        return handle_event(
            repository,
            payload["number"],
            expected_sha=sha,
            live=live,
        )

    run = payload["workflow_run"]
    sha = run.get("head_sha", "")

    if not re.fullmatch(r"[0-9a-f]{40}", sha):
        raise ValueError("Missing workflow head SHA")

    pulls = run.get("pull_requests", [])

    if not pulls:
        pulls = json.loads(run_gh(
            "api",
            f"repos/{repository}/commits/{sha}/pulls",
        ))

    numbers = sorted({
        pr["number"]
        for pr in pulls
        if type(pr.get("number")) is int and pr["number"] > 0
    })

    return {
        "workflow_run": run["id"],
        "results": [
            handle_event(
                repository,
                number,
                run_id=run["id"],
                expected_sha=sha,
                live=live,
            )
            for number in numbers
        ],
    }


def archived_event(store, delivery_id):
    if not validate_delivery_id(delivery_id):
        raise ValueError("Invalid delivery ID")

    metadata = store.inspect_replay(delivery_id)

    if metadata is None:
        raise ValueError("Archived event not found")

    with closing(sqlite3.connect(store.database_path)) as db:
        row = db.execute(
            """
            SELECT raw_body FROM webhook_event_archive
            WHERE delivery_id = ?
            """,
            (delivery_id,),
        ).fetchone()

    raw = bytes(row[0])

    if hashlib.sha256(raw).hexdigest() != metadata["body_sha256"]:
        raise ValueError("Event integrity check failed")

    return {
        "delivery_id": delivery_id,
        "event_name": metadata["event_name"],
        "body_sha256": metadata["body_sha256"],
        "raw_body": raw.decode("utf-8"),
    }


def replay(record, *, live=False):
    raw = record["raw_body"]

    if hashlib.sha256(raw.encode("utf-8")).hexdigest() != record["body_sha256"]:
        raise ValueError("Replay integrity check failed")

    return dispatch(
        record["event_name"],
        json.loads(raw),
        live=live,
    )


def worker_once(store, *, live=False):
    job = store.claim_next(lease_seconds=900)

    if job is None:
        return {"status": "idle"}

    delivery = job["delivery_id"]
    attempt = job["attempts"]

    try:
        result = replay(
            archived_event(store, delivery),
            live=live,
        )

        saved = store.save_result_and_complete(
            delivery,
            expected_attempt=attempt,
            summary=result,
        )

        return {
            "status": "completed" if saved else "lease_lost",
            "delivery_id": delivery,
            "result": result,
        }

    except Exception:  # noqa: BLE001
        store.fail(
            delivery,
            expected_attempt=attempt,
            reason="Supervisor event processing failed",
        )
        return {"status": "failed", "delivery_id": delivery}


def main():
    parser = argparse.ArgumentParser()
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--worker-once", action="store_true")
    source.add_argument("--delivery-id")
    source.add_argument("--replay")
    source.add_argument("--replay-dir")

    parser.add_argument("--live", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    if args.live and (args.dry_run or not args.worker_once):
        parser.error("Live execution is only permitted for queued events")

    store = WebhookJobStore(
        os.environ.get("SHIPYARD_DATABASE_PATH", "shipyard.db")
    )

    if args.worker_once:
        result = worker_once(store, live=args.live)

    elif args.delivery_id:
        result = replay(archived_event(store, args.delivery_id))

    elif args.replay:
        result = replay(json.loads(
            Path(args.replay).read_text(encoding="utf-8-sig")
        ))

    else:
        result = [
            replay(json.loads(path.read_text(encoding="utf-8-sig")))
            for path in sorted(Path(args.replay_dir).glob("*.json"))
        ]

    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
