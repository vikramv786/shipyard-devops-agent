import os

from fastapi import FastAPI, Header, HTTPException, Request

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
) -> dict[str, str]:
    """Receive GitHub webhooks after verifying their signatures."""
    payload = await request.body()
    webhook_secret = os.environ.get("GITHUB_WEBHOOK_SECRET", "")

    if not verify_github_signature(
        payload,
        x_hub_signature_256,
        webhook_secret,
    ):
        raise HTTPException(status_code=401, detail="Invalid webhook signature")

    return {"status": "accepted"}