# ADR 0004: Persisted Deterministic Runtime Before Model Integration

- Status: accepted
- Date: 2026-11-12

## Context

Tools and incidents are independently persisted. The next layer must coordinate
them while making state changes, failure cases, and restart behavior explicit.

## Decision

Use an application-owned state transition table, a deterministic decision provider,
agent_runs, and ordered run_steps. Advance one state per HTTP request. Snapshot the
incident at creation, persist pending tool actions, and reconstruct evidence from
committed steps. Reuse the existing read-only executor.

Lock the run row during a step and require the caller's expected sequence number.
Commit the transition, step, and any tool execution together. Bound transitions
with a max_steps budget. Terminal runs reject further steps. Keep incident status
independent of run completion for now.

## Alternatives

An in-memory loop would lose progress and pending decisions on restart. A fully
automatic loop would obscure intermediate states during early development.
Framework orchestration, job queues, and worker leases are deferred until this
runtime's semantics are understood and tested. Model integration is next, after
the workflow can be verified without model output variability.

## Consequences

The full workflow is inspectable and resumable by manual requests. Row locking
serializes a run, with stale requests receiving 409. The transaction stays open
during short reads; this needs redesign before long-running distributed work.
Crash windows around external effects are documented rather than described as
exactly-once execution. Only read tools are enabled.
