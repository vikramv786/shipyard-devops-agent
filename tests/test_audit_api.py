"""Tests for authenticated, read-only audit endpoints."""

import pytest
from fastapi.testclient import TestClient

from shipyard_devops_agent.action_audit import ActionAuditStore
from shipyard_devops_agent.webhook import app

REPOSITORY = "owner/allowed"
OTHER_REPOSITORY = "owner/other"
TOKEN = "test-admin-token-not-for-production"
SHA = "a" * 40


@pytest.fixture
def environment(tmp_path, monkeypatch):
    database = tmp_path / "audit-api.db"
    monkeypatch.setenv("SHIPYARD_DATABASE_PATH", str(database))
    monkeypatch.setenv("SHIPYARD_ADMIN_TOKEN", TOKEN)
    monkeypatch.setenv("SHIPYARD_ALLOWED_REPOSITORY", REPOSITORY)

    store = ActionAuditStore(database)
    for key, repository, pr_number in [
        ("first", REPOSITORY, 7),
        ("second", REPOSITORY, 8),
        ("hidden", OTHER_REPOSITORY, 7),
    ]:
        store.record_plan(
            idempotency_key=key,
            repository=repository,
            pr_number=pr_number,
            action="post_comment",
            expected_sha=SHA,
            current_sha=SHA,
        )
    return database


def headers(token=TOKEN):
    return {"X-Shipyard-Admin-Token": token}


def test_activity_requires_token(environment):
    with TestClient(app) as client:
        response = client.get("/api/activity")
    assert response.status_code == 401


def test_activity_rejects_wrong_token(environment):
    with TestClient(app) as client:
        response = client.get(
            "/api/activity",
            headers=headers("incorrect"),
        )
    assert response.status_code == 401


def test_activity_scoped_to_allowed_repository(environment):
    with TestClient(app) as client:
        response = client.get("/api/activity", headers=headers())
    assert response.status_code == 200
    body = response.json()
    assert body["repository"] == REPOSITORY
    assert len(body["activity"]) == 2
    assert all(
        row["repository"] == REPOSITORY
        for row in body["activity"]
    )


def test_activity_newest_first_and_limited(environment):
    with TestClient(app) as client:
        response = client.get(
            "/api/activity?limit=1",
            headers=headers(),
        )
    assert response.status_code == 200
    assert len(response.json()["activity"]) == 1
    assert response.json()["activity"][0]["pr_number"] == 8


@pytest.mark.parametrize("limit", ["0", "101", "invalid"])
def test_activity_rejects_invalid_limit(environment, limit):
    with TestClient(app) as client:
        response = client.get(
            f"/api/activity?limit={limit}",
            headers=headers(),
        )
    assert response.status_code == 422


def test_pr_history_is_scoped(environment):
    with TestClient(app) as client:
        response = client.get("/api/prs/7", headers=headers())
    assert response.status_code == 200
    body = response.json()
    assert body["pr_number"] == 7
    assert len(body["actions"]) == 1
    assert body["actions"][0]["repository"] == REPOSITORY


def test_missing_pr_returns_empty_history(environment):
    with TestClient(app) as client:
        response = client.get("/api/prs/999", headers=headers())
    assert response.status_code == 200
    assert response.json()["actions"] == []


def test_pr_history_requires_authentication(environment):
    with TestClient(app) as client:
        response = client.get("/api/prs/7")
    assert response.status_code == 401


def test_missing_admin_configuration_fails_closed(
    environment, monkeypatch
):
    monkeypatch.delenv("SHIPYARD_ADMIN_TOKEN")
    with TestClient(app) as client:
        response = client.get("/api/activity", headers=headers())
    assert response.status_code == 503


def test_missing_repository_configuration_fails_closed(
    environment, monkeypatch
):
    monkeypatch.delenv("SHIPYARD_ALLOWED_REPOSITORY")
    with TestClient(app) as client:
        response = client.get("/api/activity", headers=headers())
    assert response.status_code == 503


def test_api_reads_do_not_modify_audit_rows(environment):
    store = ActionAuditStore(environment)
    before = store.list_recent(REPOSITORY)

    with TestClient(app) as client:
        client.get("/api/activity", headers=headers())
        client.get("/api/prs/7", headers=headers())

    assert store.list_recent(REPOSITORY) == before
    assert all(
        row["github_writes_performed"] is False
        for row in before
    )


def test_activity_omits_idempotency_fingerprint(environment):
    with TestClient(app) as client:
        response = client.get("/api/activity", headers=headers())
    for row in response.json()["activity"]:
        assert "request_fingerprint" not in row
        assert "idempotency_key" not in row

def test_pr_history_omits_internal_fingerprint(environment):
    with TestClient(app) as client:
        response = client.get("/api/prs/7", headers=headers())
    assert response.status_code == 200
    for row in response.json()["actions"]:
        assert "request_fingerprint" not in row
        assert "idempotency_key" not in row


def test_pr_history_pagination(environment):
    with TestClient(app) as client:
        first = client.get(
            "/api/prs/7?limit=1&offset=0",
            headers=headers(),
        )
        second = client.get(
            "/api/prs/7?limit=1&offset=1",
            headers=headers(),
        )
    assert first.status_code == 200
    assert len(first.json()["actions"]) == 1
    assert second.status_code == 200
    assert second.json()["actions"] == []


@pytest.mark.parametrize(
    "query",
    ["limit=0", "limit=101", "offset=-1", "offset=invalid"],
)
def test_pr_history_rejects_invalid_pagination(environment, query):
    with TestClient(app) as client:
        response = client.get(
            f"/api/prs/7?{query}",
            headers=headers(),
        )
    assert response.status_code == 422
def test_complete_export_survives_api_pagination(
    tmp_path,
):
    import json

    store = ActionAuditStore(tmp_path / "complete-export.db")

    for index in range(25):
        store.record_plan(
            idempotency_key=f"export-{index}",
            repository=REPOSITORY,
            pr_number=55,
            action="post_comment",
            expected_sha=SHA,
            current_sha=SHA,
        )

    history = store.list_plans(REPOSITORY, 55)
    exported = json.loads(store.export_plans(REPOSITORY, 55))
    first_page = store.list_pr_page(REPOSITORY, 55, limit=10)
    second_page = store.list_pr_page(
        REPOSITORY,
        55,
        limit=10,
        offset=10,
    )

    assert len(history) == 25
    assert len(exported) == 25
    assert exported == history
    assert history[0]["id"] < history[-1]["id"]

    assert len(first_page) == 10
    assert len(second_page) == 10
    assert first_page[0]["id"] > first_page[-1]["id"]
    assert first_page[-1]["id"] > second_page[0]["id"]

    for row in first_page + second_page:
        assert "idempotency_key" not in row
        assert "request_fingerprint" not in row
        assert row["github_writes_performed"] is False


@pytest.mark.parametrize(
    "limit,offset",
    [(0, 0), (101, 0), (20, -1), (True, 0), (20, True)],
)
def test_store_rejects_invalid_pr_page_arguments(
    tmp_path, limit, offset
):
    store = ActionAuditStore(tmp_path / "invalid-page.db")

    with pytest.raises(ValueError):
        store.list_pr_page(
            REPOSITORY,
            55,
            limit=limit,
            offset=offset,
        )