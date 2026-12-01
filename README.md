# Production AI Operations Agent Platform

A stateful AI operations platform for investigating and responding to simulated
software incidents. The project is designed to demonstrate safe tool use,
durable workflows, human approval for risky actions, evaluation, and production
engineering practices.

Release `v0.1.0` supports an end-to-end checkout investigation. An operator
reviews a proposed simulator rollback, then the run verifies recovery and
resolves the incident. The decision provider can be mock, OpenAI, or local Ollama for that release.

The current implementation extends that release through Milestone 21 with
background work, evaluation, fault recovery, configurable model routing,
self-hosted vLLM, and an optional Go gateway.
[Project walkthrough](docs/project-explanation-guide.md)

## Original V0 requirements

The first complete workflow lets an operator create an incident, start an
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

The platform provides the following capabilities.

- a FastAPI application;
- incident creation, retrieval, filtering, pagination, and partial updates;
- discovery of three read tools and two simulator remediation tools;
- deterministic policy outcomes, with high-risk actions held for approval;
- persisted approval requests, operator decisions, and single-use execution checks;
- post-rollback health verification and audited incident resolution;
- persisted tool outcomes, bounded retries, and explicit review of uncertain executions;
- deterministic service health, logs, and deployment evidence;
- persistent tool execution results, including structured failures;
- manual and worker-driven runs with saved decisions and ordered history;
- PostgreSQL job leasing, heartbeat, retry, and approval wake-up;
- JSON events, OpenTelemetry traces, Prometheus metrics, and a Grafana dashboard;
- a 39-case evaluation harness across two gated suites for outcomes, safety, and recovery;
- thirteen simulator profiles and persisted run budgets;
- separate operator and approver credentials and bounded API requests;
- deterministic tool selection, verification, escalation, and step budgets;
- structured mock, cloud, and local decisions with model-call history and usage;
- liveness and readiness endpoints;
- PostgreSQL connectivity through async SQLAlchemy;
- Alembic migration infrastructure;
- validated environment-based configuration;
- linting, type checking, tests, containers, and CI.

## Investigation workflow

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

Run the API, worker, and PostgreSQL.

```bash
docker compose up --build -d --wait
```

The API is available at `http://localhost:8010`.

```bash
curl http://localhost:8010/health
curl http://localhost:8010/ready
```

Queue a healthy-service demo and run the evaluation suite.

```bash
uv run python scripts/demo_run.py --provider mock --service payment-service --background
uv run python -m ai_ops.evaluation.cli --output /tmp/ai-ops-eval.json
```

The [observability walkthrough](docs/observability.md) shows how to start
Grafana, Prometheus, and Jaeger.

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
- [Background worker](docs/worker.md)
- [Observability](docs/observability.md)
- [Evaluation framework and mock baselines](docs/evaluation.md)
- [Incident simulator and run limits](docs/simulator.md)
- [Security and authentication](docs/security.md)
- [Performance baseline](docs/performance.md)
- [Fault injection suite](docs/fault-injection.md)
- [LangGraph comparison](docs/langgraph-comparison.md)
- [Model routing](docs/model-routing.md)
- [Self-hosted vLLM](docs/vllm.md)
- [Go gateway](docs/gateway.md)
- [Tool contract decision](docs/adr/0003-tool-contract.md)
- [Runtime decision](docs/adr/0004-deterministic-runtime.md)
- [Model provider decision](docs/adr/0005-model-provider.md)
- [Initial scope decision](docs/adr/0001-initial-scope.md)
- [Learning log](docs/learning-log.md)
- [Full engineering plan](production-ai-operations-agent-platform-plan.md)

## Runtime scope and experiments

- **LangGraph** runs in a separate PostgreSQL-backed experiment that compares
  checkpointing, approval, and recovery with the native runtime.
  [LangGraph comparison](docs/langgraph-comparison.md)
- **Redis** is a simulated dependency in incident fixtures. PostgreSQL stores
  operational data and backs the worker queue.
  [Incident simulator](docs/simulator.md)
- **Background execution** supports concurrent runs and database-backed job
  leasing. The documented deployment runs the API, worker, and PostgreSQL on
  one machine through Docker Compose. [Worker walkthrough](docs/worker.md)

Tool actions target the simulator. The agent runs one decision loop per
investigation, and PostgreSQL retains incident history, evidence, and audit
records. The project keeps live infrastructure access, autonomous shell
execution, multi-agent coordination, Kubernetes, vector search, and long-term
agent memory outside its current scope.

