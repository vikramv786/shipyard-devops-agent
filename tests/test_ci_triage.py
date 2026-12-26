
import pytest

from shipyard_devops_agent.agents.ci_triage import classify_ci_failure


@pytest.mark.parametrize(
    ("log_text", "expected_category"),
    [
        ("AssertionError: expected 200 but got 500", "code_bug"),
        ("ModuleNotFoundError: No module named 'requests'", "dependency"),
        ("Ruff reported an error", "lint"),
        ("GitHub Actions runner unavailable", "infra_config"),
        ("Flaky test detected in checkout tests", "flaky_test"),
        ("Unexpected failure without details", "unknown"),
    ],
)
def test_classify_ci_failure(log_text, expected_category):
    result = classify_ci_failure(log_text)

    assert result["category"] == expected_category
    assert 0.0 <= result["confidence"] <= 1.0
    assert result["explanation"]
