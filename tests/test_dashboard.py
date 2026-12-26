"""Tests for the read-only Streamlit dashboard data layer."""

import pytest

from shipyard_devops_agent.action_audit import ActionAuditStore
from shipyard_devops_agent.dashboard import (
    activity_rows,
    authenticate,
    dashboard_config,
    pr_rows,
)

REPOSITORY = "owner/allowed"
OTHER_REPOSITORY = "owner/other"
SHA = "a" * 40


@pytest.fixture
def store(tmp_path):
    database = ActionAuditStore(tmp_path / "dashboard.db")

    for key, repository, number in [
        ("first", REPOSITORY, 7),
        ("second", REPOSITORY, 7),
        ("third", REPOSITORY, 8),
        ("hidden", OTHER_REPOSITORY, 7),
    ]:
        database.record_plan(
            idempotency_key=key,
            repository=repository,
            pr_number=number,
            action="post_comment",
            expected_sha=SHA,
            current_sha=SHA,
        )

    return database


def test_dashboard_configuration_requires_admin_token(monkeypatch):
    monkeypatch.delenv("SHIPYARD_ADMIN_TOKEN", raising=False)
    monkeypatch.setenv(
        "SHIPYARD_ALLOWED_REPOSITORY",
        REPOSITORY,
    )

    assert dashboard_config() is None


def test_dashboard_configuration_requires_repository(monkeypatch):
    monkeypatch.setenv("SHIPYARD_ADMIN_TOKEN", "test-token")
    monkeypatch.delenv(
        "SHIPYARD_ALLOWED_REPOSITORY",
        raising=False,
    )

    assert dashboard_config() is None


@pytest.mark.parametrize(
    "repository",
    [
        "",
        "owner",
        "/repo",
        "owner/",
        "owner/repo/extra",
        "../repo",
        "./repo",
        "owner/..",
        "owner/.",
    ],
)
def test_dashboard_rejects_invalid_repository(
    monkeypatch, repository
):
    monkeypatch.setenv("SHIPYARD_ADMIN_TOKEN", "test-token")
    monkeypatch.setenv(
        "SHIPYARD_ALLOWED_REPOSITORY",
        repository,
    )

    assert dashboard_config() is None


def test_dashboard_configuration_is_valid(monkeypatch, tmp_path):
    database_path = str(tmp_path / "dashboard.db")

    monkeypatch.setenv("SHIPYARD_ADMIN_TOKEN", "test-token")
    monkeypatch.setenv(
        "SHIPYARD_ALLOWED_REPOSITORY",
        REPOSITORY,
    )
    monkeypatch.setenv(
        "SHIPYARD_DATABASE_PATH",
        database_path,
    )

    assert dashboard_config() == (
        "test-token",
        REPOSITORY,
        database_path,
    )


@pytest.mark.parametrize(
    "supplied,expected,result",
    [
        ("correct", "correct", True),
        ("wrong", "correct", False),
        ("", "correct", False),
        ("correct", "", False),
        ("", "", False),
    ],
)
def test_dashboard_authentication(
    supplied, expected, result
):
    assert authenticate(supplied, expected) is result


def test_activity_is_repository_scoped(store):
    rows = activity_rows(store, REPOSITORY)

    assert len(rows) == 3
    assert all(row["repository"] == REPOSITORY for row in rows)


def test_activity_is_newest_first(store):
    rows = activity_rows(store, REPOSITORY)

    assert [row["pr_number"] for row in rows] == [8, 7, 7]
    assert rows[0]["id"] > rows[-1]["id"]


def test_activity_limit(store):
    rows = activity_rows(store, REPOSITORY, limit=1)

    assert len(rows) == 1
    assert rows[0]["pr_number"] == 8


def test_pr_history_is_scoped(store):
    rows = pr_rows(store, REPOSITORY, 7)

    assert len(rows) == 2
    assert all(row["pr_number"] == 7 for row in rows)
    assert all(row["repository"] == REPOSITORY for row in rows)


def test_pr_history_pagination(store):
    first = pr_rows(store, REPOSITORY, 7, limit=1, offset=0)
    second = pr_rows(store, REPOSITORY, 7, limit=1, offset=1)

    assert len(first) == 1
    assert len(second) == 1
    assert first[0]["id"] > second[0]["id"]


@pytest.mark.parametrize("number", [0, -1, True])
def test_pr_history_rejects_invalid_number(store, number):
    with pytest.raises(ValueError):
        pr_rows(store, REPOSITORY, number)


def test_dashboard_omits_internal_fields(store):
    rows = activity_rows(store, REPOSITORY)
    rows += pr_rows(store, REPOSITORY, 7)

    for row in rows:
        assert "idempotency_key" not in row
        assert "request_fingerprint" not in row


def test_dashboard_reads_do_not_change_audit(store):
    before = store.list_plans(REPOSITORY, 7)

    activity_rows(store, REPOSITORY)
    pr_rows(store, REPOSITORY, 7)

    assert store.list_plans(REPOSITORY, 7) == before
    assert all(
        row["github_writes_performed"] is False
        for row in before
    )
def test_streamlit_app_requires_configuration(monkeypatch):
    from pathlib import Path

    from streamlit.testing.v1 import AppTest

    monkeypatch.delenv("SHIPYARD_ADMIN_TOKEN", raising=False)
    monkeypatch.delenv(
        "SHIPYARD_ALLOWED_REPOSITORY",
        raising=False,
    )

    script = Path(__file__).resolve().parents[1] / (
        "src/shipyard_devops_agent/dashboard.py"
    )
    app = AppTest.from_file(str(script), default_timeout=20).run()

    assert not app.exception
    assert len(app.error) == 1
    assert "configuration" in app.error[0].value.lower()
    assert len(app.text_input) == 0


def test_streamlit_app_rejects_wrong_token(
    monkeypatch, tmp_path
):
    from pathlib import Path

    from streamlit.testing.v1 import AppTest

    monkeypatch.setenv("SHIPYARD_ADMIN_TOKEN", "test-admin-secret")
    monkeypatch.setenv(
        "SHIPYARD_ALLOWED_REPOSITORY",
        REPOSITORY,
    )
    monkeypatch.setenv(
        "SHIPYARD_DATABASE_PATH",
        str(tmp_path / "smoke.db"),
    )

    script = Path(__file__).resolve().parents[1] / (
        "src/shipyard_devops_agent/dashboard.py"
    )

    app = AppTest.from_file(str(script), default_timeout=20).run()

    assert not app.exception
    assert len(app.text_input) == 1
    assert len(app.success) == 0

    app.text_input[0].set_value("incorrect").run(timeout=20)

    assert not app.exception
    assert len(app.error) == 1
    assert "Unauthorized" in app.error[0].value
    assert len(app.success) == 0
    assert len(app.dataframe) == 0


def test_streamlit_app_authenticated_read_only(
    monkeypatch, tmp_path
):
    from pathlib import Path

    from streamlit.testing.v1 import AppTest

    database_path = tmp_path / "smoke.db"
    store = ActionAuditStore(database_path)

    store.record_plan(
        idempotency_key="smoke-visible",
        repository=REPOSITORY,
        pr_number=1,
        action="post_comment",
        expected_sha=SHA,
        current_sha=SHA,
    )
    store.record_plan(
        idempotency_key="smoke-hidden",
        repository=OTHER_REPOSITORY,
        pr_number=1,
        action="post_comment",
        expected_sha=SHA,
        current_sha=SHA,
    )

    before = store.list_plans(REPOSITORY, 1)

    monkeypatch.setenv("SHIPYARD_ADMIN_TOKEN", "test-admin-secret")
    monkeypatch.setenv(
        "SHIPYARD_ALLOWED_REPOSITORY",
        REPOSITORY,
    )
    monkeypatch.setenv(
        "SHIPYARD_DATABASE_PATH",
        str(database_path),
    )

    script = Path(__file__).resolve().parents[1] / (
        "src/shipyard_devops_agent/dashboard.py"
    )

    app = AppTest.from_file(str(script), default_timeout=20).run()

    assert not app.exception
    assert len(app.text_input) == 1
    assert len(app.dataframe) == 0

    app.text_input[0].set_value("test-admin-secret").run(timeout=20)

    assert not app.exception
    assert len(app.success) == 1
    assert "Authenticated" in app.success[0].value
    assert len(app.dataframe) == 2

    for table in app.dataframe:
        frame = table.value
        assert len(frame) == 1
        assert frame.iloc[0]["repository"] == REPOSITORY
        assert "idempotency_key" not in frame.columns
        assert "request_fingerprint" not in frame.columns

    assert store.list_plans(REPOSITORY, 1) == before