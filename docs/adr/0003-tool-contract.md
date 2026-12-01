# ADR 0003: Typed Read-Only Tools and Execution Records

- Status: accepted
- Date: 2026-11-12

## Context

The future runtime needs a controlled way to request operational evidence. Tool
contracts must exist before a model is allowed to select tools. The current
system also needs a reproducible demonstration of tool behavior and failures.

## Decision

Use an abstract Tool interface with application-owned metadata, Pydantic input and
output models, a registry, and an async executor. Expose discovery and manual
execution endpoints. Enforce a read-only guard outside the tool implementation.
Validate both arguments and results, bound execution time, and return typed error
codes with safe messages. Do not retry automatically yet.

Build three tools against an immutable, fixed incident snapshot. Persist results
and supplied arguments in a standalone tool_executions table after execution.
The same executor will later serve the deterministic runtime and model decisions.

## Alternatives

Direct function dispatch is simpler but scatters validation, permissions, timeout,
and error handling. An orchestration framework is unnecessary before a state
machine exists. Real infrastructure adapters would make early tests less
repeatable and introduce credentials and operational risks. Persisting only in
memory would prevent execution review after restarting the API.

## Consequences

Tools can be tested without model tokens or real infrastructure. Discovery
publishes machine-readable contracts. Failures are inspectable after a request.
The READ guard is intentionally smaller than the later policy engine. Execution
records are not yet associated with agent runs or steps. There is an acknowledged
crash window between execution and audit persistence; recovery work remains for
the durability milestone.
