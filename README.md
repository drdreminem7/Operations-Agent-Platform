# Production AI Operations Agent Platform

A stateful AI operations platform for investigating and responding to simulated
software incidents. The project is designed to demonstrate safe tool use,
durable workflows, human approval for risky actions, evaluation, and production
engineering practices.

The system is deliberately built in layers. The current milestone establishes
the API and database foundation; it does not yet contain an LLM or agent logic.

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
cp .env.example .env
```

Run the API and PostgreSQL:

```bash
docker compose up --build
```

The API is available at `http://localhost:8000`.

```bash
curl http://localhost:8000/health
curl http://localhost:8000/ready
```

Run the checks locally:

```bash
uv run ruff check .
uv run ruff format --check .
uv run mypy src tests
uv run pytest
```

## Documentation

- [Architecture](docs/architecture.md)
- [Initial scope decision](docs/adr/0001-initial-scope.md)
- [Learning log](docs/learning-log.md)
- [Full engineering plan](production-ai-operations-agent-platform-plan.md)

## Explicit V0 non-goals

V0 does not include real infrastructure access, autonomous shell execution,
multiple agents, distributed execution, Kubernetes, LangGraph, Redis, a vector
database, or long-term memory.

