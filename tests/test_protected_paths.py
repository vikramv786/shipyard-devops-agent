
import pytest

from shipyard_devops_agent.protected_paths import find_protected_paths


def test_detects_exact_protected_file():
    result = find_protected_paths(
        ["docs/README.md", "src/payments.py"],
        ["src/payments.py"],
    )
    assert result == ["src/payments.py"]


def test_detects_protected_workflow():
    result = find_protected_paths(
        [".github/workflows/ci.yml"],
        [".github/workflows/**"],
    )
    assert result == [".github/workflows/ci.yml"]


def test_ignores_unprotected_files():
    result = find_protected_paths(
        ["docs/README.md", "tests/test_payments.py"],
        ["src/payments.py"],
    )
    assert result == []


def test_does_not_match_outside_protected_directory():
    result = find_protected_paths(
        [".github/workflows-backup/ci.yml"],
        [".github/workflows/**"],
    )
    assert result == []


def test_single_star_does_not_cross_directories():
    result = find_protected_paths(
        ["src/security/nested/secrets.py"],
        ["src/security/*.py"],
    )

    assert result == []

def test_double_star_matches_zero_or_more_directories():
    result = find_protected_paths(
        [
            "src/security/secrets.py",
            "src/security/nested/secrets.py",
        ],
        ["src/**/secrets.py"],
    )
    assert result == [
        "src/security/secrets.py",
        "src/security/nested/secrets.py",
    ]

def test_path_traversal_cannot_bypass_protection():
    result = find_protected_paths(
        ["docs/../src/payments.py"],
        ["src/payments.py"],
    )
    assert result == ["docs/../src/payments.py"]

def test_rejects_path_escaping_repository():
    with pytest.raises(ValueError):
        find_protected_paths(
            ["../../outside/secrets.py"],
            ["src/security/**"],
        )

def test_rejects_windows_absolute_path():
    with pytest.raises(ValueError):
        find_protected_paths(
            [r"C:\Windows\secret.txt"],
            ["src/security/**"],
        )