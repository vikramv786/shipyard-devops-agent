"""Read-only Streamlit dashboard for Shipyard audit activity."""

import hmac
import os
import re

from shipyard_devops_agent.action_audit import ActionAuditStore

REPOSITORY_PATTERN = re.compile(
    r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+\Z"
)


def dashboard_config() -> tuple[str, str, str] | None:
    """Return configuration only when all required values are valid."""
    token = os.environ.get("SHIPYARD_ADMIN_TOKEN", "")
    repository = os.environ.get("SHIPYARD_ALLOWED_REPOSITORY", "")
    database_path = os.environ.get(
        "SHIPYARD_DATABASE_PATH",
        "shipyard.db",
    )

    if (
        not token
        or not REPOSITORY_PATTERN.fullmatch(repository)
        or not database_path
    ):
        return None

    owner, name = repository.split("/")
    if owner in {".", ".."} or name in {".", ".."}:
        return None

    return token, repository, database_path


def authenticate(supplied_token: str, expected_token: str) -> bool:
    """Compare admin credentials without ordinary string equality."""
    if not supplied_token or not expected_token:
        return False
    return hmac.compare_digest(supplied_token, expected_token)


def activity_rows(
    store: ActionAuditStore,
    repository: str,
    limit: int = 20,
) -> list[dict]:
    """Read bounded, sanitized repository activity."""
    return store.list_recent(repository, limit)


def pr_rows(
    store: ActionAuditStore,
    repository: str,
    number: int,
    limit: int = 20,
    offset: int = 0,
) -> list[dict]:
    """Read bounded, sanitized PR activity."""
    if type(number) is not int or number < 1:
        raise ValueError("PR number must be positive.")
    return store.list_pr_page(repository, number, limit, offset)


def main() -> None:
    """Render the dashboard after explicit admin authentication."""
    import streamlit as st

    st.set_page_config(
        page_title="Shipyard DevOps Agent",
        page_icon="Ã°Å¸Å¡Â¢",
        layout="wide",
    )

    st.title("Shipyard DevOps Agent")
    st.caption("Read-only audit dashboard")

    config = dashboard_config()
    if config is None:
        st.error(
            "Dashboard configuration is missing or invalid. "
            "Set SHIPYARD_ADMIN_TOKEN and "
            "SHIPYARD_ALLOWED_REPOSITORY."
        )
        st.stop()
        return

    expected_token, repository, database_path = config

    supplied_token = st.text_input(
        "Admin token",
        type="password",
        help="Enter the configured SHIPYARD_ADMIN_TOKEN.",
    )

    if not authenticate(supplied_token, expected_token):
        if supplied_token:
            st.error("Unauthorized")
        else:
            st.info("Enter the admin token to view audit activity.")
        st.stop()
        return

    st.success("Authenticated")
    st.subheader("Repository")
    st.code(repository)

    store = ActionAuditStore(database_path)

    st.subheader("Recent activity")
    activity_limit = st.selectbox(
        "Activity records",
        options=[10, 20, 50, 100],
        index=1,
    )

    activity = activity_rows(
        store,
        repository,
        limit=activity_limit,
    )

    if activity:
        st.dataframe(
            activity,
            width="stretch",
            hide_index=True,
        )
    else:
        st.info("No recorded action plans for this repository.")

    st.subheader("Pull request history")

    number = st.number_input(
        "Pull request number",
        min_value=1,
        value=1,
        step=1,
    )

    page = st.number_input(
        "Page",
        min_value=1,
        value=1,
        step=1,
    )

    page_size = st.selectbox(
        "Records per page",
        options=[10, 20, 50, 100],
        index=1,
    )

    history = pr_rows(
        store,
        repository,
        number=int(number),
        limit=page_size,
        offset=(int(page) - 1) * page_size,
    )

    if history:
        st.dataframe(
            history,
            width="stretch",
            hide_index=True,
        )
    else:
        st.info("No action plans found on this page.")

    st.subheader("Approval requests")
    st.caption(
        "Operator confirmations are not verified GitHub approvals "
        "and never authorize a merge."
    )
    from shipyard_devops_agent.approval_queue import ApprovalQueue

    approval_queue = ApprovalQueue(database_path)
    approval_rows = approval_queue.list_repository(repository)
    if approval_rows:
        st.dataframe(
            approval_rows,
            width="stretch",
            hide_index=True,
        )
    else:
        st.info("No approval requests recorded.")
    st.subheader("R5 operator confirmation")
    st.caption(
        "This is an operator acknowledgment only. "
        "It is not GitHub-authenticated approval and cannot merge a PR."
    )
    expected_r5_sha = (
        "28ac4e2e255cfb7e8c9795edd06c0205c1072265"
    )
    r5_record = approval_queue.get(
        repository=repository,
        pr_number=10,
        expected_sha=expected_r5_sha,
    )

    if r5_record is not None:
        st.write("PR #10 approval request:", r5_record["state"])
        typed_sha = st.text_input(
            "Enter the full R5 commit SHA to acknowledge",
            key="r5_confirmation_sha",
        )
        acknowledge = st.checkbox(
            "I understand this is not a GitHub approval "
            "and does not authorize merging.",
            key="r5_confirmation_acknowledge",
        )
        if st.button(
            "Record operator confirmation",
            disabled=not acknowledge or typed_sha != expected_r5_sha,
        ):
            if approval_queue.confirm_operator(
                repository=repository,
                pr_number=10,
                expected_sha=expected_r5_sha,
                current_sha=typed_sha,
            ):
                st.success(
                    "Operator confirmation recorded. "
                    "GitHub approval and merge remain disabled."
                )
                st.rerun()
            else:
                st.warning(
                    "Confirmation not recorded. "
                    "The request may already be confirmed."
                )
    st.divider()
    st.caption(
        "Safety: audit display only. "
        "No GitHub writes, merges, or action execution."
    )


if __name__ == "__main__":
    main()
