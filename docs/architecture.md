# Architecture

## Purpose

The platform helps an operator investigate simulated production incidents. It
coordinates a deterministic workflow around an LLM rather than allowing the LLM
to control execution directly.

## Users

The initial user is an internal operator or on-call engineer who creates an
incident, observes an agent run, and approves or denies risky actions.

## V0 context

```text
Operator
   |
FastAPI API
   |
Run coordinator ---- Policy engine
   |                      |
Agent runtime         Approval records
   |
   +---- Model provider
   +---- Tool registry/executor ---- Simulator
   +---- PostgreSQL persistence
```

The API, PostgreSQL connection, incident repository, incident CRUD, tool registry,
executor, simulator tools, and deterministic run coordination are
implemented. Runs, steps, pending decisions, and tool outcomes are persisted.
Milestone 5 adds a model-provider boundary and optional OpenAI decisions with
persisted model-call history. Milestone 6 adds the deterministic policy engine,
simulator write implementations, and optional local Ollama decisions. Provider
and model selection are frozen on each run. Milestone 7 persists action-specific
approval requests and lets operators approve or deny them before execution.
Milestone 8 verifies simulator recovery with a fresh health read, then commits
the evidence and resolves the matching incident with the run.
Milestone 9 persists simulator state and action results in PostgreSQL. A
committed result can finalize its run step after a restart. [Failure recovery](failure-model.md)

Incident requests follow this path:

```text
HTTP request -> Pydantic validation -> route -> repository -> SQLAlchemy -> PostgreSQL
```

The route commits each write before responding. A request-scoped session closes
after the response is prepared. See [database.md](database.md) for schema,
transaction, index, pagination, and integration-test details.

## Trust boundaries

- Model output is untrusted and must match a typed decision schema.
- Tool input and output are validated at the application boundary.
- Tool metadata is application-owned; the model cannot lower a tool's risk.
- Policy is deterministic and independent of the model.
- High-risk side effects require approval for an immutable action payload.
- Logs, metrics, incident text, and tool results are evidence, not instructions.

## Initial state machine

```text
NEW -> TRIAGE -> GATHER_CONTEXT -> PLAN -> ACTION_SELECTED -> EXECUTING -> VERIFY
                    ^                                                    |
                    |____________________________________________________|

VERIFY -> RESOLVED after healthy evidence
PLAN -> ESCALATED when remediation needs operator review
PLAN -> AWAITING_APPROVAL -> ACTION_SELECTED after operator approval
AWAITING_APPROVAL -> ESCALATED after denial or expiry

Any active investigation may terminate as FAILED or ESCALATED.
```

The application owns the transition table. A model may propose a decision but
cannot create states or transition a run directly.

## Initial tools

The simulator-backed, read-only tools are:

1. `get_service_health`
2. `search_logs`
3. `get_recent_deployments`

Requests follow registry lookup, typed validation, policy evaluation, timed
execution, output validation, and execution-record persistence. Discovery is
available at `GET /tools`, invocation at `POST /tools/{name}/execute`, and saved
results at `GET /tool-executions/{id}`. See [tools.md](tools.md).

`restart_service` is disabled unless low-risk simulator writes are enabled.
`rollback_deployment` requires a current approval tied to the exact run and
action. See [policy.md](policy.md) and [approvals.md](approvals.md).

## Persistence

PostgreSQL is the source of truth. The planned core records are incidents,
agent runs, run steps, model calls, tool executions, approval requests, and
audit events. State transitions and side effects must be inspectable after a
run ends.

The current tables are `incidents`, `agent_runs`, `run_steps`, and `tool_executions`.
Migration 0004 also adds `model_calls`, linked to the planning run and step.
Migration 0005 adds `approval_requests`.
Migration 0006 adds `action_executions` and `simulator_services`.
Runtime executions link to their run and step; direct operator tool requests have
null links. See [runtime.md](runtime.md) and [failure-model.md](failure-model.md).

## Initial failure model

The foundation distinguishes liveness from readiness: an API process can be
alive while PostgreSQL is unavailable. Later milestones will address model
timeouts, invalid decisions, tool timeouts, duplicate delivery, crash windows,
idempotency, and resumable execution.

## Dependency direction

Domain types must not depend on FastAPI, SQLAlchemy, model SDKs, or simulator
implementations. Adapters may depend inward on domain interfaces. Provider SDK
objects must not leak into agent logic.

