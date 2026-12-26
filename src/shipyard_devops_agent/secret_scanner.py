"""Detect credential-like literals in added diff lines without exposing values."""

import re

HUNK_HEADER = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")
ASSIGNMENT = re.compile(
    r"""(?<!\w)([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(["'])([^"'\r\n]+)\2"""
)

SENSITIVE_SUFFIXES = (
    "API_KEY",
    "ACCESS_KEY",
    "SECRET_KEY",
    "PRIVATE_KEY",
    "PASSWORD",
    "TOKEN",
    "SECRET",
    "CREDENTIAL",
)


def is_sensitive_name(name: str) -> bool:
    """Recognize conventional credential variable names."""
    upper = name.upper()
    return any(
        upper == suffix or upper.endswith("_" + suffix)
        for suffix in SENSITIVE_SUFFIXES
    )


def scan_added_secrets(patch: str) -> list[dict]:
    """Scan unified-diff additions; return metadata, never credential values."""
    findings = []
    new_line = None

    for line in patch.splitlines():
        header = HUNK_HEADER.match(line)
        if header:
            new_line = int(header.group(1))
            continue

        if new_line is None:
            continue

        if line.startswith("\\ No newline"):
            continue

        if line.startswith("+++"):
            continue

        if line.startswith("---"):
            continue

        if line.startswith("+"):
            content = line[1:]

            for match in ASSIGNMENT.finditer(content):
                variable_name = match.group(1)
                literal = match.group(3)

                if not is_sensitive_name(variable_name):
                    continue

                if len(literal) < 12:
                    continue

                findings.append({
                    "category": "secret_exposure",
                    "severity": "critical",
                    "line": new_line,
                    "message": (
                        "Credential-like literal introduced in an added line. "
                        "Remove the hardcoded value and use a secure secret store."
                    ),
                    "redacted": True,
                })

            new_line += 1

        elif line.startswith(" "):
            new_line += 1

        elif line.startswith("-"):
            # Removed lines do not advance the new-file line number.
            continue

    return findings
