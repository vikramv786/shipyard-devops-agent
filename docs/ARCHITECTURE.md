# Shipyard DevOps Agent - Architecture

## Overview

Shipyard is a read-only GitHub DevOps agent.
It combines LangGraph routing, PR analysis, CI triage, authenticated webhooks, and a durable SQLite job queue.

The webhook receiver records events but does not execute external GitHub analysis inside HTTP requests.

## Main Components

### LangGraph Supervisor

The supervisor routes supported requests to PR review and CI triage agents.
Implementation: src/shipyard_devops_agent/agents/supervisor.py

### Pull Request Analysis

The GitHub reader retrieves PR metadata, changed files, and CI evidence.
The analysis pipeline evaluates security findings and policy decisions.

Important modules:
- github_reader.py
- pr_analysis.py
- secret_scanner.py
- protected_paths.py
- policy.py
- merge_safety.py

### CI Triage

CI triage inspects GitHub Actions evidence and classifies failures.
Workflow-run triage uses the exact run ID received from GitHub.

Important modules:
- ci_evidence.py
- workflow_triage.py

### Webhook Receiver

Implementation: webhook.py

The receiver performs these steps:
1. Enforce a 1 MiB request-body limit.
2. Verify the HMAC-SHA256 signature against raw bytes.
3. Validate the GitHub delivery UUID and event type.
4. Parse and validate the event payload.
5. Determine whether the action is supported.
6. Record the delivery and optional job in SQLite.

Supported events:
- pull_request
- workflow_run

### Durable Job Queue

Implementation: webhook_jobs.py

SQLite tables:
- deliveries: deduplicated delivery identifiers.
- webhook_jobs: queued work, status, attempts, and leases.
- webhook_job_results: sanitized result summaries.

Job states:
- pending
- processing
- completed
- failed

Failed jobs require an explicit local retry.
Expired processing leases may be reclaimed.
Stale attempts cannot overwrite newer completed results.

### Pull Request Worker

Implementation: webhook_worker.py

The worker claims only pull_request jobs.
It checks the repository allowlist before reading GitHub.
It stores bounded PR and policy metadata without raw patches.

### Workflow Worker

Implementation: workflow_worker.py

The worker claims only workflow_run jobs.
It checks the repository allowlist before triage.
It stores failure categories rather than raw CI logs.

## Data Flow

GitHub webhook
  -> HMAC authentication
  -> payload validation
  -> SQLite delivery deduplication
  -> durable pending job
  -> event-specific worker
  -> read-only GitHub evidence
  -> sanitized analysis summary
  -> atomic completion and persistence

## Security Boundaries

- GitHub access is read-only.
- No automated merge, approval, push, or workflow rerun.
- Webhook authentication precedes JSON parsing.
- Webhook bodies are limited to 1 MiB.
- Delivery UUIDs are validated.
- Workers enforce repository allowlisting.
- PR patches and CI logs are not persisted in job summaries.
- Exception messages are sanitized.
- SQLite leases and attempt checks protect job ownership.
- Human review remains required for merge decisions.

## Testing

The test suite includes unit, integration, and security tests.
Batch 16 completed with 188 passing tests.
Fourteen tests exercise the signed webhook-to-worker pipeline.

## Operational Limitations

- SQLite is intended for this local demonstration.
- Each worker invocation processes at most one job.
- There is no continuous worker scheduler.
- Production webhook hosting would require HTTPS and operational monitoring.
- Analysis results are advisory and do not replace human review.
