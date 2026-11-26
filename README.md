# Production AI Operations Agent Platform

A stateful AI operations platform for investigating and responding to simulated
software incidents. The project is designed to demonstrate safe tool use,
durable workflows, human approval for risky actions, evaluation, and production
engineering practices.

Release `v0.1.0` supports an end-to-end checkout investigation. An operator
reviews a proposed simulator rollback, then the run verifies recovery and
resolves the incident. The decision provider can be mock, OpenAI, or local Ollama.

## V0 requirements

The first complete workflow will let an operator create an incident, start an
agent run, gather simulated evidence through tools, select a next action, pause
for approval before a dangerous action, execute an approved action, verify its
effect, and inspect the complete history afterward.

The initial engineering guarantees are:

- deterministic behavior remains testable without a real model;
- dangerous actions cannot execute without policy approval;
- state transitions and tool calls are persisted and auditable;
- model output is validated before it affects the workflow;
- failures do not silently corrupt run state.

## Current scope

The engineering baseline provides:

- a FastAPI application;
- incident creation, retrieval, filtering, pagination, and partial updates;
- discovery of three read tools and two simulator remediation tools;
- deterministic policy outcomes, with high-risk actions held for approval;
- persisted approval requests, operator decisions, and single-use execution checks;
- post-rollback health verification and audited incident resolution;
- deterministic service health, logs, and deployment evidence;
- persistent tool execution results, including structured failures;
- manual-step agent runs with legal transitions, saved decisions, and ordered history;
- deterministic tool selection, verification, escalation, and step budgets;
- structured mock, cloud, and local decisions with model-call history and usage;
- liveness and readiness endpoints;
- PostgreSQL connectivity through async SQLAlchemy;
- Alembic migration infrastructure;
- validated environment-based configuration;
- linting, type checking, tests, containers, and CI.

## Planned workflow

```text
incident
  -> agent run
  -> evidence gathering through typed tools
  -> structured decision
  -> policy decision
  -> human approval when required
  -> action execution
  -> verification
  -> resolution or escalation
```

The application, not the language model, owns legal state transitions,
authorization, approval requirements, and tool execution.

## Quick start

Requirements:

- Python 3.12
- [uv](https://docs.astral.sh/uv/)
- Docker with Docker Compose

Create the local environment:

```bash
uv sync
```

Local settings default to PostgreSQL on `localhost:55432`. Override them through
environment variables or an optional `.env` file using the `AI_OPS_` prefix.

Run the API and PostgreSQL:

```bash
docker compose up --build
```

The API is available at `http://localhost:8010`.

```bash
curl http://localhost:8010/health
curl http://localhost:8010/ready
```

Run the checks locally:

```bash
uv run ruff check .
uv run ruff format --check .
uv run mypy src tests scripts
uv run pytest
```

To include the PostgreSQL integration suite against the local Compose server:

```bash
AI_OPS_TEST_DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:55432/ai_ops uv run pytest
```

The test database user needs CREATEDB permission. Each integration test creates
and removes its own temporary database. CI runs this suite automatically.

## Incident API

Explore the endpoints at `http://localhost:8010/docs`.

```bash
curl -i http://localhost:8010/incidents \
  -H 'Content-Type: application/json' \
  -d '{"title":"Checkout latency increased","service":"checkout-api","severity":"SEV2","description":"p95 latency increased after deployment","started_at":"2026-11-12T08:00:00Z"}'
```

Creation returns HTTP 201 and a Location header. Retrieve or update the incident
using the returned UUID:

```text
GET   /incidents/{id}
PATCH /incidents/{id}       body: {"status":"INVESTIGATING"}
GET   /incidents?service=checkout-api&status=OPEN&limit=20&offset=0
```

Missing incidents return 404. Invalid inputs return 422. UUIDs and audit timestamps
are server-managed; `started_at` must include a timezone. PATCH accepts only
supplied, non-null fields and must contain at least one field.

Seed 50 repeatable sample incidents and inspect a real database query plan:

```bash
uv run python scripts/seed_incidents.py --explain
```

## Documentation

- [Project explanation, workflows, and learning questions](docs/project-explanation-guide.md)
- [Saved milestone versions](docs/versions.md)
- [Architecture](docs/architecture.md)
- [Database and transactions](docs/database.md)
- [Tool system and simulator](docs/tools.md)
- [Start, demonstrate, and verify the project](docs/demo.md)
- [Deterministic runtime](docs/runtime.md)
- [Model providers and cloud setup](docs/models.md)
- [Policy engine and simulator writes](docs/policy.md)
- [Human approvals and walkthrough](docs/approvals.md)
- [Recorded v0.1.0 checkout demo](docs/demo-v0.1.0.md)
- [Failure and recovery model](docs/failure-model.md)
- [Tool contract decision](docs/adr/0003-tool-contract.md)
- [Runtime decision](docs/adr/0004-deterministic-runtime.md)
- [Model provider decision](docs/adr/0005-model-provider.md)
- [Initial scope decision](docs/adr/0001-initial-scope.md)
- [Learning log](docs/learning-log.md)
- [Full engineering plan](production-ai-operations-agent-platform-plan.md)

## Explicit V0 non-goals

V0 does not include real infrastructure access, autonomous shell execution,
multiple agents, distributed execution, Kubernetes, LangGraph, Redis, a vector
database, or long-term memory.

