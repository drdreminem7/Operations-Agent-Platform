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

Only the API and PostgreSQL connection are implemented in the engineering
baseline. The remaining components are introduced in dependency order.

## Trust boundaries

- Model output is untrusted and must match a typed decision schema.
- Tool input and output are validated at the application boundary.
- Tool metadata is application-owned; the model cannot lower a tool's risk.
- Policy is deterministic and independent of the model.
- High-risk side effects require approval for an immutable action payload.
- Logs, metrics, incident text, and tool results are evidence, not instructions.

## Initial state machine

```text
NEW -> TRIAGE -> GATHER_CONTEXT -> PLAN -> ACTION_SELECTED
                                      |          |
                                      |          +-> AWAITING_APPROVAL
                                      |                       |
                                      |                       v
                                      +-----------------> EXECUTING
                                                              |
                                                              v
                                                           VERIFY
                                                         /        \
                                                 RESOLVED          GATHER_CONTEXT

Any active investigation may terminate as FAILED or ESCALATED.
```

The application owns the transition table. A model may propose a decision but
cannot create states or transition a run directly.

## Initial tools

The first simulator-backed, read-only tools will be:

1. `get_service_health`
2. `search_logs`
3. `get_recent_deployments`

The first side-effect tools will be `restart_service` and
`rollback_deployment`. Both require approval.

## Persistence

PostgreSQL is the source of truth. The planned core records are incidents,
agent runs, run steps, model calls, tool executions, approval requests, and
audit events. State transitions and side effects must be inspectable after a
run ends.

## Initial failure model

The foundation distinguishes liveness from readiness: an API process can be
alive while PostgreSQL is unavailable. Later milestones will address model
timeouts, invalid decisions, tool timeouts, duplicate delivery, crash windows,
idempotency, and resumable execution.

## Dependency direction

Domain types must not depend on FastAPI, SQLAlchemy, model SDKs, or simulator
implementations. Adapters may depend inward on domain interfaces. Provider SDK
objects must not leak into agent logic.

