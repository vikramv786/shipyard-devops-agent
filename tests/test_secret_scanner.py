"""Tests for redacted, added-line-only secret scanning."""

import json

from shipyard_devops_agent.secret_scanner import scan_added_secrets


def test_detects_secret_without_returning_value():
    value = "synthetic_fixture_value_123456789"
    patch = (
        "@@ -0,0 +1,2 @@\n"
        '+SYNTHETIC_API_KEY = "' + value + '"\n'
        "+OTHER = 1\n"
    )

    findings = scan_added_secrets(patch)

    assert len(findings) == 1
    assert findings[0]["category"] == "secret_exposure"
    assert findings[0]["severity"] == "critical"
    assert findings[0]["line"] == 1
    assert findings[0]["redacted"] is True
    assert value not in json.dumps(findings)


def test_ignores_deleted_secret():
    patch = (
        "@@ -1,2 +1,1 @@\n"
        '-API_KEY = "deleted_synthetic_value_12345"\n'
        " unchanged = True\n"
    )

    assert scan_added_secrets(patch) == []


def test_ignores_non_sensitive_assignment():
    patch = (
        "@@ -0,0 +1 @@\n"
        '+DESCRIPTION = "ordinary_long_description_value"\n'
    )

    assert scan_added_secrets(patch) == []


def test_tracks_new_file_line_numbers():
    patch = (
        "@@ -3,2 +10,4 @@\n"
        " unchanged = True\n"
        '-OLD = "removed"\n'
        "+NEW = True\n"
        '+SERVICE_TOKEN = "synthetic_long_value_123456"\n'
        " another = 1\n"
    )

    findings = scan_added_secrets(patch)

    assert len(findings) == 1
    assert findings[0]["line"] == 12


def test_requires_quoted_literal():
    patch = (
        "@@ -0,0 +1 @@\n"
        "+API_KEY = os.environ.get('API_KEY')\n"
    )

    assert scan_added_secrets(patch) == []


def test_no_hunk_is_not_scanned():
    assert scan_added_secrets(
        '+API_KEY = "synthetic_long_value_123456"'
    ) == []
