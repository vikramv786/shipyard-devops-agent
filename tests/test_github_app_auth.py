"""Tests for GitHub App installation authentication."""

from unittest.mock import MagicMock, patch

import pytest

from shipyard_devops_agent.github_app_auth import (
    app_auth_configured,
    get_installation_token,
)
from shipyard_devops_agent.github_reader import GitHubReader

APP_VARIABLES = (
    "GITHUB_APP_ID",
    "GITHUB_APP_INSTALLATION_ID",
    "GITHUB_APP_PRIVATE_KEY_PATH",
)


def clear_app(monkeypatch):
    for name in APP_VARIABLES:
        monkeypatch.delenv(name, raising=False)


def configure_app(monkeypatch, tmp_path):
    key = tmp_path / "test-app.pem"
    key.write_text(
        "-----BEGIN RSA PRIVATE KEY-----\\n"
        "fake-test-key\\n"
        "-----END RSA PRIVATE KEY-----\\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("GITHUB_APP_ID", "12345")
    monkeypatch.setenv("GITHUB_APP_INSTALLATION_ID", "67890")
    monkeypatch.setenv("GITHUB_APP_PRIVATE_KEY_PATH", str(key))
    monkeypatch.setenv(
        "SHIPYARD_ALLOWED_REPOSITORY",
        "vikramv786/shipyard-target-demo",
    )
    return key


def test_unconfigured_app_is_detected(monkeypatch):
    clear_app(monkeypatch)
    assert app_auth_configured() is False


def test_partial_app_configuration_is_detected(monkeypatch):
    clear_app(monkeypatch)
    monkeypatch.setenv("GITHUB_APP_ID", "12345")
    assert app_auth_configured() is True


def test_reader_uses_existing_token_fallback(monkeypatch):
    clear_app(monkeypatch)
    monkeypatch.setenv("GITHUB_TOKEN", "fake-local-token")

    with patch("shipyard_devops_agent.github_reader.Github") as client:
        reader = GitHubReader.from_environment()

    assert reader.client is client.return_value
    client.assert_called_once()


def test_app_credentials_take_priority(monkeypatch, tmp_path):
    configure_app(monkeypatch, tmp_path)
    monkeypatch.setenv("GITHUB_TOKEN", "fallback-token")

    with (
        patch(
            "shipyard_devops_agent.github_reader.get_installation_token",
            return_value="fake-installation-token",
        ) as token_factory,
        patch("shipyard_devops_agent.github_reader.Github") as client,
    ):
        reader = GitHubReader.from_environment()

    assert reader.client is client.return_value
    token_factory.assert_called_once_with()
    client.assert_called_once()


def test_installation_token_exchange_is_mocked(
    monkeypatch, tmp_path
):
    configure_app(monkeypatch, tmp_path)

    with (
        patch(
            "shipyard_devops_agent.github_app_auth.GithubIntegration"
        ) as integration_class,
        patch(
            "shipyard_devops_agent.github_app_auth.Auth.AppAuth"
        ) as app_auth_class,
    ):
        integration = integration_class.return_value
        integration.get_installation.return_value.id = 67890
        integration.get_access_token.return_value = MagicMock(
            token="mocked-installation-token"
        )

        token = get_installation_token()

    assert token == "mocked-installation-token"
    app_auth_class.assert_called_once()
    integration_class.assert_called_once()
    integration.get_installation.assert_called_once_with(
        "vikramv786", "shipyard-target-demo"
    )
    integration.get_access_token.assert_called_once_with(
        67890,
        permissions={
            "contents": "read",
            "pull_requests": "read",
            "checks": "read",
        },
    )


@pytest.mark.parametrize(
    "app_id,installation_id",
    [
        ("", "67890"),
        ("0", "67890"),
        ("abc", "67890"),
        ("12345", ""),
        ("12345", "-1"),
        ("12345", "abc"),
    ],
)
def test_invalid_app_ids_fail_before_network(
    monkeypatch, tmp_path, app_id, installation_id
):
    configure_app(monkeypatch, tmp_path)
    monkeypatch.setenv("GITHUB_APP_ID", app_id)
    monkeypatch.setenv(
        "GITHUB_APP_INSTALLATION_ID", installation_id
    )

    with patch(
        "shipyard_devops_agent.github_app_auth.GithubIntegration"
    ) as integration, pytest.raises(ValueError):
        get_installation_token()

    integration.assert_not_called()


def test_missing_private_key_fails_closed(monkeypatch, tmp_path):
    configure_app(monkeypatch, tmp_path)
    monkeypatch.setenv(
        "GITHUB_APP_PRIVATE_KEY_PATH",
        str(tmp_path / "missing.pem"),
    )

    with patch(
        "shipyard_devops_agent.github_app_auth.GithubIntegration"
    ) as integration, pytest.raises(ValueError, match="unavailable"):
        get_installation_token()

    integration.assert_not_called()


def test_partial_configuration_does_not_use_token_fallback(
    monkeypatch
):
    clear_app(monkeypatch)
    monkeypatch.setenv("GITHUB_APP_ID", "12345")
    monkeypatch.setenv("GITHUB_TOKEN", "fallback-token")

    with (
        patch("shipyard_devops_agent.github_reader.Github") as client,
        pytest.raises(ValueError),
    ):
        GitHubReader.from_environment()

    client.assert_not_called()


def test_missing_token_and_app_fails_closed(monkeypatch):
    clear_app(monkeypatch)
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)

    with pytest.raises(ValueError, match="access token"):
        GitHubReader.from_environment()


def test_invalid_private_key_is_rejected(monkeypatch, tmp_path):
    key = configure_app(monkeypatch, tmp_path)
    key.write_text("not-a-private-key", encoding="utf-8")

    with patch(
        "shipyard_devops_agent.github_app_auth.GithubIntegration"
    ) as integration, pytest.raises(ValueError, match="PEM"):
        get_installation_token()

    integration.assert_not_called()


def test_wrong_installation_is_rejected_before_token(
    monkeypatch, tmp_path
):
    configure_app(monkeypatch, tmp_path)

    with patch(
        "shipyard_devops_agent.github_app_auth.GithubIntegration"
    ) as integration_class:
        integration = integration_class.return_value
        integration.get_installation.return_value.id = 99999

        with pytest.raises(ValueError, match="does not match"):
            get_installation_token()

    integration.get_access_token.assert_not_called()


@pytest.mark.parametrize(
    "repository",
    [
        "",
        "owner",
        "owner/repo/extra",
        "/repo",
        "owner/",
        "owner/../repo",
        "owner/repo name",
    ],
)
def test_invalid_repository_fails_before_network(
    monkeypatch, tmp_path, repository
):
    configure_app(monkeypatch, tmp_path)
    monkeypatch.setenv(
        "SHIPYARD_ALLOWED_REPOSITORY", repository
    )

    with patch(
        "shipyard_devops_agent.github_app_auth.GithubIntegration"
    ) as integration, pytest.raises(ValueError, match="OWNER/REPO"):
        get_installation_token()

    integration.assert_not_called()


def test_missing_repository_fails_closed(
    monkeypatch, tmp_path
):
    configure_app(monkeypatch, tmp_path)
    monkeypatch.delenv(
        "SHIPYARD_ALLOWED_REPOSITORY", raising=False
    )

    with patch(
        "shipyard_devops_agent.github_app_auth.GithubIntegration"
    ) as integration, pytest.raises(ValueError, match="OWNER/REPO"):
        get_installation_token()

    integration.assert_not_called()


def test_installation_id_must_be_exact_integer(
    monkeypatch, tmp_path
):
    configure_app(monkeypatch, tmp_path)

    with patch(
        "shipyard_devops_agent.github_app_auth.GithubIntegration"
    ) as integration_class:
        integration = integration_class.return_value
        integration.get_installation.return_value.id = "67890"

        with pytest.raises(ValueError, match="does not match"):
            get_installation_token()

    integration.get_access_token.assert_not_called()


def test_repository_verification_does_not_use_token_fallback(
    monkeypatch, tmp_path
):
    configure_app(monkeypatch, tmp_path)
    monkeypatch.setenv("GITHUB_TOKEN", "fallback-token")

    with (
        patch(
            "shipyard_devops_agent.github_app_auth.GithubIntegration"
        ) as integration_class,
        patch(
            "shipyard_devops_agent.github_reader.Github"
        ) as github_client,
    ):
        integration = integration_class.return_value
        integration.get_installation.return_value.id = 99999

        with pytest.raises(ValueError, match="does not match"):
            GitHubReader.from_environment()

    integration.get_access_token.assert_not_called()
    github_client.assert_not_called()
