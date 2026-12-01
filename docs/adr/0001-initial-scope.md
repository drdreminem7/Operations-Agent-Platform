# ADR 0001: Initial Scope and Build Order

- Status: accepted
- Date: 2026-11-07

## Context

The final platform includes model calls, tools, policy, approval, persistence,
durability, observability, and evaluation. Building these simultaneously would
make behavior difficult to test and architectural mistakes difficult to locate.

## Decision

Build a single-service, single-tenant V0 in dependency order:

1. FastAPI and PostgreSQL engineering baseline.
2. Incident persistence and API.
3. Typed simulator-backed tools.
4. Explicit state machine and deterministic decision provider.
5. Real model provider with structured decisions.
6. Policy engine and action-specific human approval.
7. Durability, background work, observability, and evaluation.

PostgreSQL is the source of truth. The first workflow runs against a simulator.
The application owns state transitions, authorization, and execution. A model
may propose actions but cannot authorize them.

## Alternatives considered

### Start with an LLM framework

Rejected for V0 because it would obscure state, checkpointing, and approval
semantics before those concepts are understood and tested.

### Use SQLite during development

Rejected for integration behavior because it does not reproduce important
PostgreSQL transaction, type, locking, and concurrency semantics.

### Start with distributed workers and a message broker

Rejected until synchronous and database-backed execution reveal a concrete
scaling or reliability need.

## Consequences

- Early demonstrations are less visually impressive but more testable.
- Agent behavior can be exercised without spending model tokens.
- PostgreSQL is required for integration and end-to-end testing.
- Advanced infrastructure is postponed and must be justified by measurements or
  a demonstrated failure mode.

