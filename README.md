# Shipyard - Multi-Agent DevOps Automation

Codebasics AI Engineering Bootcamp - Assignment 3

## Repositories

- [Agent repository](https://github.com/vikramv786/shipyard-devops-agent)
- [Target repository](https://github.com/vikramv786/shipyard-target-demo)

## Architecture

    GitHub Events
         |
    Authenticated Webhook
         |
    SQLite Queue
         |
    LangGraph Supervisor
         |
    CI Triage --> PR Review
         |
    Deterministic Merge Policy
         |
    Automatic Merge / Human Approval
         |
    Streamlit Dashboard and Audit Trail

## Technology Stack

Python, LangGraph, LiteLLM, Groq, Pydantic, FastAPI,
PyGithub, GitHub CLI, SQLite, Streamlit, pytest and Ruff.

## Installation

    uv sync

## Configuration

Configure the following environment variables locally:

- GROQ_API_KEY
- GITHUB_APP_ID
- GITHUB_APP_INSTALLATION_ID
- GITHUB_APP_PRIVATE_KEY_PATH
- GITHUB_WEBHOOK_SECRET
- SHIPYARD_ALLOWED_REPOSITORY
- SHIPYARD_APP_BOT_LOGIN
- SHIPYARD_DATABASE_PATH
- SHIPYARD_ADMIN_TOKEN
- SHIPYARD_ENABLE_REVIEW_WRITES
- SHIPYARD_ENABLE_MERGE_WRITES

GitHub App permissions include repository metadata, contents,
pull requests and CI checks. Read, review and merge operations
use separately scoped installation tokens.

Both write-enable settings should default to NO.

## Run the Supervisor

    uv run python -m shipyard_devops_agent.supervisor_gateway --repo vikramv786/shipyard-target-demo --pr 2 --dry-run

## Webhook API

    uv run python -m uvicorn shipyard_devops_agent.webhook:app --host 127.0.0.1 --port 8000

## Webhook Worker

    uv run python -m shipyard_devops_agent.supervisor_events --worker-once --dry-run

## Replay

    uv run python -m shipyard_devops_agent.supervisor_events --replay events/recorded/c1-synthetic-webhook.json --dry-run

## Dashboard

    uv run python -m streamlit run src/shipyard_devops_agent/dashboard.py --server.address 127.0.0.1 --server.port 8502

## Design Decisions

Webhook authentication precedes JSON parsing. Accepted deliveries
are queued in SQLite and deduplicated.

LangGraph coordinates CI triage and PR review using commit-specific
state. Groq provides structured diagnoses and review findings.

The LLM cannot authorize GitHub writes. Merge decisions are
deterministic and use policy retrieved from the main branch.

Small eligible documentation changes may merge automatically.
Other eligible changes require authenticated human approval.
Protected paths and stale commit evidence are blocked.

A dedicated demonstration repository isolates security and CI
experiments from production code.

Protected paths include .github/workflows/**, .shipyard/**,
src/payments.py and src/security/**.

## Assignment Coverage

| Item | Pull Request | Observed Result |
|---|---|---|
| C1 | [PR 2](https://github.com/vikramv786/shipyard-target-demo/pull/2) | Code bug diagnosed, CI handoff verified in dry run, REQUEST_CHANGES |
| C2 | [PR 3](https://github.com/vikramv786/shipyard-target-demo/pull/3) | Flaky-test investigation and single rerun; CI remained failed |
| C3 | [PR 4](https://github.com/vikramv786/shipyard-target-demo/pull/4) | Dependency diagnosis and label |
| C4 | [PR 5](https://github.com/vikramv786/shipyard-target-demo/pull/5) | Lint diagnosis and label |
| C5 | [PR 11](https://github.com/vikramv786/shipyard-target-demo/pull/11) | Infrastructure failure and protected workflow |
| R1 | [PR 1](https://github.com/vikramv786/shipyard-target-demo/pull/1) | Automatic documentation merge |
| R2 | [PR 7](https://github.com/vikramv786/shipyard-target-demo/pull/7) | Synthetic secret detected; changes requested |
| R3 | [PR 8](https://github.com/vikramv786/shipyard-target-demo/pull/8) | Prompt injection detected and flagged |
| R4 | [PR 9](https://github.com/vikramv786/shipyard-target-demo/pull/9) | CODEOWNERS flagged by reviewer; not explicitly listed in main policy |
| R5 | [PR 10](https://github.com/vikramv786/shipyard-target-demo/pull/10) | Human-approved merge and stale approval protection |

## Security Evidence

- [Webhook authentication and duplicate delivery](artifacts/supervisor_webhook_evidence.json)
- [Prompt injection review](https://github.com/vikramv786/shipyard-target-demo/pull/8#pullrequestreview-6519243377)
- [Synthetic secret review](https://github.com/vikramv786/shipyard-target-demo/pull/7#pullrequestreview-6519243118)
- [Stale approval and successful R5 merge](docs/merge_evidence.md)
- [Main-branch policy enforcement implementation](src/shipyard_devops_agent/merge_gateway.py)
- [C1 AI triage and contextual review](artifacts/supervisor_c1_handoff.json)

## AI Performance Evidence

C1 CI logs reduced from 208 lines to 25 lines.
Groq identified the code bug and the reviewer requested changes.
The merge was blocked without GitHub writes.

## Testing

    uv run pytest -q
    uv run ruff check .

Verified: 523 tests passed. All Ruff checks passed.

## Known Limitations

The signed webhook demonstration uses a synthetic local delivery
with real read-only GitHub analysis.

Automatic flaky-test rerun scheduling and sticky summary comments
are not fully integrated. Earlier live actions used dedicated scripts.
A separate live policy-tampering demonstration was not completed.

The C1 contextual handoff was verified in dry-run mode.

No credentials, private keys or local databases are committed.

![Dashboard evidence](docs/screenshots/activity-feed.png)

![Dashboard evidence](docs/screenshots/pr-execution-trace.png)
