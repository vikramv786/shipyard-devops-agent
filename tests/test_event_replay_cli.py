"""Read-only CLI inspection of archived GitHub webhook deliveries."""

import hashlib
import json
import sqlite3
import sys
from uuid import uuid4

import pytest

from shipyard_devops_agent import cli
from shipyard_devops_agent.webhook_jobs import WebhookJobStore

REPOSITORY = "vikramv786/shipyard-target-demo"


def make_archive(tmp_path):
    database = tmp_path / "replay-cli.db"
    store = WebhookJobStore(database)
    delivery = str(uuid4())
    raw_body = json.dumps(
        {
            "action": "opened",
            "number": 10,
            "repository": {"full_name": REPOSITORY},
            "pull_request": {"number": 10},
        }
    ).encode("utf-8")

    assert store.enqueue(
        delivery_id=delivery,
        event_name="pull_request",
        action="opened",
        repository=REPOSITORY,
        subject_number=10,
        raw_body=raw_body,
    )
    return database, store, delivery, raw_body


def invoke(monkeypatch, database, *arguments):
    monkeypatch.setenv("SHIPYARD_DATABASE_PATH", str(database))
    monkeypatch.setattr(
        sys,
        "argv",
        ["shipyard", "event-replay", *arguments],
    )
    return cli.main()


def test_replay_cli_inspects_without_mutating_job(
    monkeypatch, tmp_path, capsys
):
    database, store, delivery, raw_body = make_archive(tmp_path)
    before = store.get_job(delivery)

    code = invoke(
        monkeypatch,
        database,
        "--delivery-id",
        delivery,
        "--dry-run",
    )

    output = json.loads(capsys.readouterr().out)
    assert code == 0
    assert output["status"] == "inspected"
    assert output["event"]["delivery_id"] == delivery
    assert output["event"]["body_sha256"] == (
        hashlib.sha256(raw_body).hexdigest()
    )
    assert output["event"]["dry_run"] is True
    assert output["event"]["github_writes_performed"] is False
    assert "raw_body" not in str(output)
    assert store.get_job(delivery) == before


def test_replay_cli_missing_delivery(
    monkeypatch, tmp_path, capsys
):
    database = tmp_path / "missing.db"
    delivery = str(uuid4())

    code = invoke(
        monkeypatch,
        database,
        "--delivery-id",
        delivery,
        "--dry-run",
    )

    assert code == 1
    assert json.loads(capsys.readouterr().out) == {
        "status": "not_found"
    }


def test_replay_cli_rejects_invalid_uuid(
    monkeypatch, tmp_path, capsys
):
    database = tmp_path / "invalid-id.db"

    with pytest.raises(SystemExit) as error:
        invoke(
            monkeypatch,
            database,
            "--delivery-id",
            "not-a-uuid",
            "--dry-run",
        )

    assert error.value.code == 2
    assert "valid UUID" in capsys.readouterr().err
    assert not database.exists()


def test_replay_cli_requires_dry_run(
    monkeypatch, tmp_path, capsys
):
    database = tmp_path / "requires-dry-run.db"

    with pytest.raises(SystemExit) as error:
        invoke(
            monkeypatch,
            database,
            "--delivery-id",
            str(uuid4()),
        )

    assert error.value.code == 2
    assert "--dry-run" in capsys.readouterr().err
    assert not database.exists()


def test_replay_cli_detects_tampered_archive(
    monkeypatch, tmp_path, capsys
):
    database, store, delivery, _ = make_archive(tmp_path)
    before = store.get_job(delivery)

    with sqlite3.connect(database) as connection:
        connection.execute(
            """
            UPDATE webhook_event_archive
            SET raw_body = ?
            WHERE delivery_id = ?
            """,
            (b'{"action":"tampered"}', delivery),
        )

    code = invoke(
        monkeypatch,
        database,
        "--delivery-id",
        delivery,
        "--dry-run",
    )

    captured = capsys.readouterr()
    assert code == 1
    assert captured.out == ""
    assert "ValueError" in captured.err
    assert "tampered" not in captured.err
    assert store.get_job(delivery) == before


def test_replay_cli_legacy_delivery_without_archive(
    monkeypatch, tmp_path, capsys
):
    database = tmp_path / "legacy.db"
    store = WebhookJobStore(database)
    delivery = str(uuid4())

    assert store.enqueue(
        delivery_id=delivery,
        event_name="pull_request",
        action="opened",
        repository=REPOSITORY,
        subject_number=10,
    )

    before = store.get_job(delivery)
    code = invoke(
        monkeypatch,
        database,
        "--delivery-id",
        delivery,
        "--dry-run",
    )

    assert code == 1
    assert json.loads(capsys.readouterr().out) == {
        "status": "not_found"
    }
    assert store.get_job(delivery) == before
