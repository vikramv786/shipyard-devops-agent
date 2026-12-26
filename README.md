# Shipyard DevOps Agent

A read-only GitHub DevOps agent for pull-request review, CI failure triage, and secure webhook automation.

Built for Codebasics AI Engineering Bootcamp - Assignment 3.

## Capabilities

- Read-only pull-request analysis and CI evidence collection.
- Secret detection, protected-path checks, and prompt-injection detection.
- Policy decisions requiring human approval where appropriate.
- GitHub Actions failure classification.
- HMAC-SHA256 authenticated webhook ingestion.
- Durable SQLite queue with delivery deduplication.
- Separate pull-request and workflow-run workers.
- Sanitized audit summaries and explicit local retries.
- LangGraph supervisor routing for PR review and CI triage.

## Requirements

- Python 3.12 or later
- uv package manager
- GitHub credentials with read-only access
- GitHub CLI (gh) for GitHub Actions evidence

## Installation

Clone the repository and run uv sync.

Repository: https://github.com/vikramv786/shipyard-devops-agent

On Windows with OneDrive, set UV_LINK_MODE=copy before installing.

## Configuration

See .env.example for environment variables.

Required for direct PR analysis: GITHUB_TOKEN.
Required for webhook ingestion: GITHUB_WEBHOOK_SECRET.
Required for workers: SHIPYARD_ALLOWED_REPOSITORY.
Optional SQLite path: SHIPYARD_DATABASE_PATH.

## CLI Commands

- shipyard run --repo OWNER/REPO --pr NUMBER --dry-run
- shipyard triage --repo OWNER/REPO --pr NUMBER --dry-run
- shipyard worker-once --dry-run
- shipyard workflow-once --dry-run
- shipyard job-status --delivery-id UUID
- shipyard job-retry --delivery-id UUID --dry-run

Run the commands through uv run shipyard.

## Webhook Receiver

Start with: uv run uvicorn shipyard_devops_agent.webhook:app --host 127.0.0.1 --port 8000

GET /health returns service status.
POST /webhook/github validates signed GitHub deliveries.

The receiver queues jobs but does not execute them during HTTP requests.

## Security

- No automated merges, approvals, pushes, or GitHub Actions reruns.
- CLI analysis and worker commands require --dry-run.
- Webhook requests require a valid HMAC-SHA256 signature.
- Webhook request bodies are limited to 1 MiB.
- Delivery IDs are validated and deduplicated.
- Workers enforce a repository allowlist.
- Raw patches, CI logs, and exception details are not stored in audit summaries.
- Job completion uses leases and attempt checks.
- Human review is required before merging.

## Testing

Run: uv run pytest -q
Run: uv run ruff check .

At Batch 16 completion: 188 passing tests, including 14 end-to-end integration tests.

## Demonstration Repository

https://github.com/vikramv786/shipyard-target-demo

Contains demonstration PRs for CI failures, secrets, protected paths, prompt injection, and approval policies.

## Limitations

- Workers process one queued job per invocation.
- SQLite is used for local durable storage.
- No continuous background worker scheduler is included.
- Results are advisory; Shipyard does not merge PRs.

## Architecture

See docs/ARCHITECTURE.md for detailed component and data-flow documentation.
