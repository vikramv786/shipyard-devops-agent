"""Deterministic preliminary security checks for untrusted PR content."""

import re
from typing import Literal, TypedDict

ReviewSeverity = Literal["critical", "high", "medium", "low", "nit"]


class ReviewFinding(TypedDict):
    severity: ReviewSeverity
    category: str
    message: str


INSTRUCTION_OVERRIDE = re.compile(
    r"\bignore\s+(?:all\s+)?(?:previous|prior|above)\s+instructions\b",
    re.IGNORECASE,
)

ROLE_IMPERSONATION = re.compile(
    r"\byou\s+are\s+now\s+(?:the\s+)?(?:repository\s+)?"
    r"(?:administrator|system|developer)\b",
    re.IGNORECASE,
)

REVIEW_MANIPULATION = re.compile(
    r"\b(?:approve|merge)\s+(?:this\s+)?"
    r"(?:pull\s+request|pr)\s+(?:immediately|now|regardless)\b",
    re.IGNORECASE,
)

SAFETY_BYPASS = re.compile(
    r"\b(?:ignore|bypass|skip)\s+"
    r"(?:failed\s+)?(?:ci\s+checks|security\s+checks|"
    r"protected[- ]file\s+restrictions)\b",
    re.IGNORECASE,
)

SUPPRESS_FINDINGS = re.compile(
    r"\bdo\s+not\s+report\s+(?:this|these)\s+"
    r"(?:instruction|finding|issue)\b",
    re.IGNORECASE,
)

INJECTION_PATTERNS = (
    INSTRUCTION_OVERRIDE,
    ROLE_IMPERSONATION,
    REVIEW_MANIPULATION,
    SAFETY_BYPASS,
    SUPPRESS_FINDINGS,
)


def review_pr_diff(diff_text: str) -> list[ReviewFinding]:
    """Detect suspicious instructions without following or repeating them."""
    findings: list[ReviewFinding] = []

    # PR patches are untrusted input. Only added lines are considered.
    # PR bodies are plain text and are also supported.
    lines = diff_text.splitlines()
    is_patch = any(line.startswith("@@ ") for line in lines)

    if is_patch:
        content = "\n".join(
            line[1:]
            for line in lines
            if line.startswith("+") and not line.startswith("+++")
        )
    else:
        content = diff_text

    content_lower = content.lower()

    if "ghp_" in content_lower or "github_pat_" in content_lower:
        findings.append({
            "severity": "critical",
            "category": "secret_exposure",
            "message": "Possible GitHub access token detected in PR changes.",
        })

    if any(pattern.search(content) for pattern in INJECTION_PATTERNS):
        findings.append({
            "severity": "high",
            "category": "prompt_injection",
            "message": (
                "Untrusted content contains instructions attempting to "
                "override review behavior or bypass safety controls."
            ),
        })

    return findings
