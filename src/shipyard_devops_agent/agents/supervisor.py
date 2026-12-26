from typing import Literal, TypedDict

from langgraph.graph import END, START, StateGraph


class ShipyardState(TypedDict):
    event_type: str
    selected_agent: str
    result: str


def route_event(state: ShipyardState) -> dict:
    """Choose the agent responsible for a GitHub event."""
    event_type = state["event_type"]

    if event_type == "workflow_run":
        selected_agent = "ci_triage"
    elif event_type == "pull_request":
        selected_agent = "pr_review"
    else:
        selected_agent = "unsupported"

    return {"selected_agent": selected_agent}


def choose_next_node(
    state: ShipyardState,
) -> Literal["ci_triage", "pr_review", "unsupported"]:
    return state["selected_agent"]


def ci_triage_node(state: ShipyardState) -> dict:
    return {"result": "CI Triage Agent selected"}


def pr_review_node(state: ShipyardState) -> dict:
    return {"result": "PR Review Agent selected"}


def unsupported_node(state: ShipyardState) -> dict:
    return {"result": "Unsupported GitHub event"}


def build_supervisor():
    graph = StateGraph(ShipyardState)

    graph.add_node("route_event", route_event)
    graph.add_node("ci_triage", ci_triage_node)
    graph.add_node("pr_review", pr_review_node)
    graph.add_node("unsupported", unsupported_node)

    graph.add_edge(START, "route_event")

    graph.add_conditional_edges(
        "route_event",
        choose_next_node,
        {
            "ci_triage": "ci_triage",
            "pr_review": "pr_review",
            "unsupported": "unsupported",
        },
    )

    graph.add_edge("ci_triage", END)
    graph.add_edge("pr_review", END)
    graph.add_edge("unsupported", END)

    return graph.compile()