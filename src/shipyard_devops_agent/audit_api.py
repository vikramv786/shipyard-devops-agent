"""Authenticated, read-only audit endpoints."""

import hmac
import os

from fastapi import APIRouter, Header, HTTPException, Path, Query

from shipyard_devops_agent.action_audit import ActionAuditStore

router = APIRouter(prefix="/api", tags=["audit"])


def _authorized_store(
    supplied_token: str | None,
) -> tuple[ActionAuditStore, str]:
    """Fail closed unless the admin token and repository are configured."""
    expected_token = os.environ.get("SHIPYARD_ADMIN_TOKEN", "")
    repository = os.environ.get("SHIPYARD_ALLOWED_REPOSITORY", "")

    if not expected_token or not repository or repository.count("/") != 1:
        raise HTTPException(
            status_code=503,
            detail="Audit API is not configured",
        )

    if supplied_token is None or not hmac.compare_digest(
        supplied_token, expected_token
    ):
        raise HTTPException(
            status_code=401,
            detail="Unauthorized",
        )

    database_path = os.environ.get(
        "SHIPYARD_DATABASE_PATH",
        "shipyard.db",
    )
    return ActionAuditStore(database_path), repository


@router.get("/activity")
def get_activity(
    limit: int = Query(default=20, ge=1, le=100),
    x_shipyard_admin_token: str | None = Header(default=None),
) -> dict:
    """List recent dry-run action plans for the allowed repository."""
    store, repository = _authorized_store(x_shipyard_admin_token)
    return {
        "repository": repository,
        "activity": store.list_recent(repository, limit),
    }


@router.get("/prs/{number}")
def get_pr_activity(
    number: int = Path(ge=1),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    x_shipyard_admin_token: str | None = Header(default=None),
) -> dict:
    """List bounded dry-run action history for one pull request."""
    store, repository = _authorized_store(x_shipyard_admin_token)
    return {
        "repository": repository,
        "pr_number": number,
        "limit": limit,
        "offset": offset,
        "actions": store.list_pr_page(repository, number, limit, offset),
    }