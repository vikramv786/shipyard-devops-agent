
from pathlib import Path

import yaml


def load_policy(file_path: str | Path) -> dict:
    """Load and validate the basic structure of a Shipyard policy file."""
    path = Path(file_path)

    with path.open("r", encoding="utf-8") as file:
        policy = yaml.safe_load(file)

    if not isinstance(policy, dict):
        raise TypeError("Shipyard policy must be a YAML mapping.")

    if policy.get("version") != 1:
        raise ValueError("Unsupported Shipyard policy version.")

    required_sections = ("merge", "ci_triage", "review", "actions")

    for section in required_sections:
        if not isinstance(policy.get(section), dict):
            raise TypeError(f"Missing or invalid policy section: {section}")

    return policy
