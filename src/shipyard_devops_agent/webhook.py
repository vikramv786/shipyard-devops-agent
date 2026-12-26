import json
import os

from fastapi import FastAPI, Header, HTTPException, Request

from shipyard_devops_agent.delivery_store import DeliveryStore
from shipyard_devops_agent.webhook_delivery import validate_delivery_id
from shipyard_devops_agent.webhook_events import validate_github_event
from shipyard_devops_agent.webhook_security import verify_github_signature

app = FastAPI(title="Shipyard DevOps Agent")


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
    """Receive GitHub webhooks after validating their signatures and IDs."""
    payload = await request.body()
    webhook_secret = os.environ.get("GITHUB_WEBHOOK_SECRET", "")

    if not verify_github_signature(
        payload,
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
        json.loads(payload)
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise HTTPException(
            status_code=400,
            detail="Invalid JSON payload",
        ) from None

    database_path = os.environ.get(
        "SHIPYARD_DATABASE_PATH",
        "shipyard.db",
    )

    store = DeliveryStore(database_path)

    if not store.record_delivery(x_github_delivery):
        return {"status": "duplicate"}

    return {"status": "accepted"}