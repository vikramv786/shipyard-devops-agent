"""Read-only, authenticated GitHub webhook receiver."""

import json
import os

from fastapi import FastAPI, Header, HTTPException, Request

from shipyard_devops_agent.audit_api import router as audit_router
from shipyard_devops_agent.webhook_delivery import validate_delivery_id
from shipyard_devops_agent.webhook_events import validate_github_event
from shipyard_devops_agent.webhook_jobs import WebhookJobStore
from shipyard_devops_agent.webhook_payload import (
    is_action_supported,
    validate_event_payload,
)
from shipyard_devops_agent.webhook_security import verify_github_signature

app = FastAPI(title="Shipyard DevOps Agent")
app.include_router(audit_router)

MAX_WEBHOOK_BYTES = 1024 * 1024


@app.get("/health")
def health_check() -> dict[str, str]:
    """Check whether the Shipyard webhook service is running."""
    return {"status": "ok"}


@app.post("/webhook/github")
async def github_webhook(
    request: Request,
    x_hub_signature_256: str | None = Header(default=None),
    x_github_delivery: str | None = Header(default=None),
    x_github_event: str | None = Header(default=None),
) -> dict[str, str]:
    """Authenticate, validate, and record a GitHub webhook delivery."""
    content_length = request.headers.get("content-length")

    if content_length is not None:
        try:
            declared_length = int(content_length)
        except ValueError:
            raise HTTPException(
                status_code=400,
                detail="Invalid Content-Length",
            ) from None

        if declared_length < 0:
            raise HTTPException(
                status_code=400,
                detail="Invalid Content-Length",
            )

        if declared_length > MAX_WEBHOOK_BYTES:
            raise HTTPException(
                status_code=413,
                detail="Webhook payload too large",
            )

    # Bound the actual streamed bytes even if Content-Length is absent
    # or inaccurate. Never parse JSON before verifying the signature.
    chunks = []
    received_bytes = 0

    async for chunk in request.stream():
        received_bytes += len(chunk)
        if received_bytes > MAX_WEBHOOK_BYTES:
            raise HTTPException(
                status_code=413,
                detail="Webhook payload too large",
            )
        chunks.append(chunk)

    raw_body = b"".join(chunks)
    webhook_secret = os.environ.get("GITHUB_WEBHOOK_SECRET", "")

    if not verify_github_signature(
        raw_body,
        x_hub_signature_256,
        webhook_secret,
    ):
        raise HTTPException(
            status_code=401,
            detail="Invalid webhook signature",
        )

    if not validate_delivery_id(x_github_delivery):
        raise HTTPException(
            status_code=400,
            detail="Invalid webhook delivery ID",
        )

    if not validate_github_event(x_github_event):
        raise HTTPException(
            status_code=400,
            detail="Unsupported GitHub event",
        )

    try:
        payload = json.loads(raw_body)
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise HTTPException(
            status_code=400,
            detail="Invalid JSON payload",
        ) from None

    if not validate_event_payload(x_github_event, payload):
        raise HTTPException(
            status_code=400,
            detail="Invalid GitHub event payload",
        )

    database_path = os.environ.get(
        "SHIPYARD_DATABASE_PATH",
        "shipyard.db",
    )
    should_process = is_action_supported(
        x_github_event,
        payload["action"],
    )

    if x_github_event == "pull_request":
        subject_number = payload["number"]
    else:
        subject_number = payload["workflow_run"]["id"]

    store = WebhookJobStore(database_path)
    recorded = store.enqueue(
        delivery_id=x_github_delivery,
        event_name=x_github_event,
        action=payload["action"],
        repository=payload["repository"]["full_name"],
        subject_number=subject_number,
        should_process=should_process,
        raw_body=raw_body,
    )

    if not recorded:
        return {"status": "duplicate"}

    if not should_process:
        return {"status": "ignored"}

    # Queued only. No worker or GitHub writes are enabled.
    return {"status": "accepted"}
