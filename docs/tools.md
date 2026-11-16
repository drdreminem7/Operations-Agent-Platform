# Tool System

## Components

`tools/base.py` defines the tool interface, immutable metadata, permission levels,
execution results, and stable failure codes. Each tool declares a Pydantic input
model and output model. `validate_input()` constructs the typed input before
execution; the executor validates the output after execution.

`tools/registry.py` registers application-provided tools, rejects duplicate names,
resolves a tool by name, and publishes JSON schemas for discovery. Request input
cannot register a tool or modify its permission metadata.

`tools/executor.py` owns invocation: lookup, input validation, read-only guard,
timeout, execution, and output validation. It records wall-clock timestamps and
uses a monotonic clock for duration. Unexpected exceptions return a generic
message, without the exception text. External task cancellation propagates.

`tools/bootstrap.py` assembles the three tools with one simulator per application
instance. The API uses this same executor that the future agent runtime will use.

## Current tools

| Name | Required arguments | Optional arguments | Output |
| --- | --- | --- | --- |
| `get_service_health` | `service_name` | None | Status, instances, error rate, p95 latency, CPU, memory, observation time |
| `search_logs` | `service_name`, `start_time`, `end_time` | `query` (empty), `limit` (50) | Entries, returned count, truncated flag |
| `get_recent_deployments` | `service_name` | `limit` (5) | Deployments, newest first |

All tools require READ permission, declare no side effects, and have a two-second
execution timeout. They declare read-only idempotency and retry eligibility, but
the executor deliberately performs exactly one attempt. Retry implementation is
deferred to the reliability milestone.

Log queries use case-insensitive literal message substring matching, not regex
or SQL. Start/end times must include timezone information and form a valid range.
Both boundaries are inclusive. Results sort newest first; the count is the number
returned after limiting. `truncated` means matching rows were omitted. Limits are
1–200 for logs and 1–50 for deployments. Unknown argument fields are rejected.

## Simulator

The fixed scenario is observed at `2026-11-12T08:10:00Z`. It contains:

- `checkout-api`: degraded, 1,800 ms p95 latency and a 12% error rate.
- `payment-service`: healthy.
- `worker-service`: healthy.

Checkout deployment v42 occurred at 07:52 UTC. Checkout logs contain database
query timeouts at 08:02 and 08:05 UTC, after a normal observation at 07:55 UTC.
The previous deployment is v41. Read evidence supports investigating the recent
deployment; the system does not yet choose a root cause or perform remediation.

Snapshots are immutable Pydantic records with tuple collections. Reading does
not change them. Tool execution IDs and timing vary, but evidence is identical
between calls and application restarts. Creating or changing an incident does
not currently change the simulator. The seed script only populates incident
records, independently of this scenario.

## HTTP workflow

```text
GET /tools
  -> registry definitions, permissions, input/output JSON schemas

POST /tools/{tool_name}/execute
  -> request-envelope validation
  -> executor lookup and argument validation
  -> read-only guard
  -> timeout-bounded simulator call
  -> output validation or structured failure
  -> transaction inserts execution record
  -> commit
  -> response with execution_id and Location header

GET /tool-executions/{execution_id}
  -> PostgreSQL lookup
  -> persisted execution result
```

The request body is `{"arguments": {...}}`. A valid invocation envelope is
required. Envelope validation failures are rejected before execution and do not
create records. Failures handled by the executor are recorded, including unknown
tools, invalid arguments, denied permissions, timeouts, and malformed outputs.

Every execution response contains execution ID, tool name, status, output or
error, timestamps, and duration. The Location header identifies the saved result.
Input arguments are also retained in PostgreSQL for audit. They are untrusted
data and must not contain credentials. There is no execution-list endpoint yet.

| Failure code | HTTP status |
| --- | --- |
| `UNKNOWN_TOOL` / `SERVICE_NOT_FOUND` | 404 |
| `INVALID_ARGUMENTS` | 422 |
| `PERMISSION_DENIED` | 403 |
| `TIMEOUT` | 504 |
| `INVALID_OUTPUT` / `INTERNAL_ERROR` | 502 |

## Persistence and limits

Migration `0002` creates `tool_executions`, storing typed status and timestamps
alongside JSONB arguments and the complete result envelope. Incidents are
unchanged by this migration. Migration 0003 adds optional run/step foreign keys:
runtime tools link to their run and transition, while direct tool requests keep
null links. The runtime reuses this executor without HTTP requests to itself.

For direct tool requests, the transaction begins after execution, so a database
connection is not held during a tool call. The deterministic runtime holds a
transaction and run lock during its short read, then saves the transition and
tool record together. If persistence fails, the API must not report success.
A crash or cancellation between execution and commit can leave an unrecorded
read. This milestone does not promise durable invocation or automatic resume.
Side-effecting tools cannot execute through the current guard.

The guard is a minimal READ-only restriction, not the actor/context-aware policy
engine or approval system planned for later milestones. Timeouts are cooperative
async cancellation; blocking Python or uncooperative tools need a stronger
execution boundary before they can be supported. Only bundled application tools
are registered. There is no arbitrary code, shell, or infrastructure access.

## Verification

Unit tests cover executor success, argument/output validation, unknown tools,
timeouts, sanitized exceptions, duplicate registration, permission metadata,
cancellation, deterministic evidence, log boundaries, truncation, and limits.
PostgreSQL integration tests cover HTTP contracts, every failure status, saved
successes/failures, retrieval from a new application instance, and schema migration
consistency. Existing incident tests remain part of the same gate.
