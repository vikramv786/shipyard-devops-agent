
import re


def _matches_pattern(filename: str, pattern: str) -> bool:
    """Match GitHub paths using directory-aware wildcards."""
    parts = pattern.split("/")
    regex_parts = []

    for index, part in enumerate(parts):
        if part == "**":
            if index == len(parts) - 1:
                regex_parts.append("(?:.*)")
            else:
                regex_parts.append("(?:[^/]+/)*")
            continue

        escaped = re.escape(part)
        escaped = escaped.replace(r"\*", "[^/]*")
        escaped = escaped.replace(r"\?", "[^/]")
        regex_parts.append(escaped)

        if index < len(parts) - 1:
            regex_parts.append("/")

    regex = "".join(regex_parts)
    return re.fullmatch(regex, filename) is not None


def find_protected_paths(
    changed_files: list[str],
    protected_patterns: list[str],
) -> list[str]:
    """Return PR files matching protected repository paths."""
    protected_files = []

    for filename in changed_files:
        for pattern in protected_patterns:
            if _matches_pattern(filename, pattern):
                protected_files.append(filename)
                break

    return protected_files
