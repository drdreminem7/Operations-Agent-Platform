# ADR 0005: Model Provider Boundary and Structured Decisions

- Status: accepted
- Date: 2026-11-12

## Context

The runtime is deterministic and independently tested. Real model decisions must
not couple workflows to provider response objects or give the model control over
permissions, execution, or state transitions.

## Decision

Define a ModelProvider protocol and normalized request/response types. Keep mock
as default and add one OpenAI Responses adapter over HTTPX. Reuse the original
Python rules inside the mock adapter. Freeze provider/model selection per run and
audit every planning call, including handled failures.

Use strict JSON Schema derived from registered tools. Validate JSON, arguments,
registration, read-only restrictions, and incident service scope in application
code. Decisions remain CALL_TOOL or ESCALATE; the engine verifies healthy resolution.

Use a total deadline, bounded output tokens, no automatic retry, and no silent
fallback. Record reported tokens and latency without speculative prices. Commit
the model call and state transition together.

## Alternatives

Provider SDK objects in the runtime would spread vendor details across modules.
An SDK could be used inside the adapter later; existing HTTPX enables direct
transport fault tests. JSON mode alone cannot enforce a decision contract.
Multi-provider routing, frameworks, and response repair loops are deferred.

## Consequences

Normal development stays credential-free. Cloud mode requires an API key and
model access. The run lock remains held during a call, an acknowledged V0
tradeoff. A crash or timeout can leave a billed request without a committed
record; exactly-once billing and durable call recovery are not claimed.
