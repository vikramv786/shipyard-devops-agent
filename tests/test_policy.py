
from shipyard_devops_agent.policy import evaluate_action


def test_forbidden_action_is_denied():
    result = evaluate_action("force_push")
    assert result["decision"] == "deny"


def test_unknown_action_is_denied():
    result = evaluate_action("delete_repository")
    assert result["decision"] == "deny"


def test_allowlisted_action_is_allowed():
    result = evaluate_action("post_comment")
    assert result["decision"] == "allow"
