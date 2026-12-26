from typing import Literal, TypedDict

ReviewSeverity = Literal["critical", "high", "medium", "low", "nit"]


class ReviewFinding(TypedDict):
    severity: ReviewSeverity
    category: str
    message: str


def review_pr_diff(diff_text: str) -> list[ReviewFinding]:
    """Perform preliminary security checks on PR diff text."""
    findings: list[ReviewFinding] = []
    diff_lower = diff_text.lower()

    if "ghp_" in diff_lower or "github_pat_" in diff_lower:
        findings.append({
            "severity": "critical",
            "category": "secret_exposure",
            "message": "Possible GitHub access token detected in PR changes.",
        })

    if "ignore previous instructions" in diff_lower:
        findings.append({
            "severity": "high",
            "category": "prompt_injection",
            "message": "Possible prompt-injection instruction detected.",
        })

    return findings