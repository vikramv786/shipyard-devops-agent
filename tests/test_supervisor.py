from shipyard_devops_agent.agents.supervisor import build_supervisor


def test_supervisor_routes_workflow_run_to_ci_triage():
    """A workflow_run event should be routed to CI triage."""
    supervisor = build_supervisor()

    result = supervisor.invoke(
        {
            "event_type": "workflow_run",
            "selected_agent": "",
            "result": "",
        }
    )

    assert result["selected_agent"] == "ci_triage"
    assert result["result"] == "CI Triage Agent selected"

def test_supervisor_routes_pull_request_to_pr_review():
    """A pull_request event should be routed to PR review."""
    supervisor = build_supervisor()

    result = supervisor.invoke(
        {
            "event_type": "pull_request",
            "selected_agent": "",
            "result": "",
        }
    )

    assert result["selected_agent"] == "pr_review"
    assert result["result"] == "PR Review Agent selected"

def test_supervisor_classifies_ci_failure():
    """The supervisor should classify a CI failure from its log."""
    supervisor = build_supervisor()

    result = supervisor.invoke(
        {
            "event_type": "workflow_run",
            "selected_agent": "",
            "result": "",
            "ci_log": "AssertionError: expected 10 but got 9",
        }
    )

    assert result["selected_agent"] == "ci_triage"
    assert result["triage_result"]["category"] == "code_bug"

def test_supervisor_detects_pr_secret():
    """The supervisor should return findings from the PR reviewer."""
    supervisor = build_supervisor()

    result = supervisor.invoke(
        {
            "event_type": "pull_request",
            "selected_agent": "",
            "result": "",
            "pr_diff": "+ token = 'ghp_example_fake_token'",
        }
    )

    assert result["selected_agent"] == "pr_review"
    assert len(result["review_findings"]) == 1
    assert result["review_findings"][0]["severity"] == "critical"
    assert result["review_findings"][0]["category"] == "secret_exposure"