from typing import Literal, TypedDict

FailureCategory = Literal[
    "code_bug",
    "flaky_test",
    "dependency",
    "lint",
    "infra_config",
    "unknown",
]


class TriageResult(TypedDict):
    category: FailureCategory
    confidence: float
    explanation: str


def classify_ci_failure(log_text: str) -> TriageResult:
    """Classify a CI failure using simple, deterministic rules."""
    log = log_text.lower()
    if "flaky test detected" in log or "passed on retry" in log:
        return {
            "category": "flaky_test",
            "confidence": 0.8,
            "explanation": "The logs indicate a test passed on retry or was identified as flaky.",
        }

    if "modulenotfounderror" in log or "no module named" in log:
        return {
            "category": "dependency",
            "confidence": 0.9,
            "explanation": "A required Python module could not be imported.",
        }

    if "ruff" in log and ("error" in log or "failed" in log):
        return {
            "category": "lint",
            "confidence": 0.85,
            "explanation": "Ruff reported a linting failure.",
        }

    if "assertionerror" in log:
        return {
            "category": "code_bug",
            "confidence": 0.75,
            "explanation": "A test assertion failed.",
        }

    if "runner unavailable" in log or "runner offline" in log:
        return {
            "category": "infra_config",
            "confidence": 0.85,
            "explanation": "The GitHub Actions runner appears unavailable.",
        }

    return {
        "category": "unknown",
        "confidence": 0.0,
        "explanation": "The failure could not be classified reliably.",
    }