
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
