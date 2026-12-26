
import pytest

from shipyard_devops_agent.policy_loader import load_policy


def test_load_valid_policy(tmp_path):
    policy_file = tmp_path / "policy.yaml"
    policy_file.write_text(
        """
version: 1
merge:
  protected_paths:
    - ".github/workflows/**"
    - "src/payments.py"
ci_triage: {}
review: {}
actions:
  allowed:
    - post_comment
  forbidden:
    - force_push
""",
        encoding="utf-8",
    )

    policy = load_policy(policy_file)

    assert policy["version"] == 1
    assert "src/payments.py" in policy["merge"]["protected_paths"]


def test_reject_invalid_policy_version(tmp_path):
    policy_file = tmp_path / "policy.yaml"
    policy_file.write_text(
        "version: 99\nmerge: {}\nci_triage: {}\nreview: {}\nactions: {}\n",
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="Unsupported Shipyard policy version"):
        load_policy(policy_file)


def test_reject_missing_policy_section(tmp_path):
    policy_file = tmp_path / "policy.yaml"
    policy_file.write_text(
        "version: 1\nmerge: {}\nci_triage: {}\nreview: {}\n",
        encoding="utf-8",
    )

    with pytest.raises(TypeError, match="Missing or invalid policy section: actions"):
        load_policy(policy_file)


def test_reject_non_mapping_policy(tmp_path):
    policy_file = tmp_path / "policy.yaml"
    policy_file.write_text("- item1\n- item2\n", encoding="utf-8")

    with pytest.raises(TypeError, match="Shipyard policy must be a YAML mapping"):
        load_policy(policy_file)
