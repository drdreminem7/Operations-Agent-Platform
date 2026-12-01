# Incident persistence

## Schema

`incidents` stores UUID primary keys, title, service, severity, description,
status, and timezone-aware `started_at`, `created_at`, and `updated_at` values.
All fields are required in storage. A new incident starts as `OPEN`.

Severity is one of `SEV1`, `SEV2`, `SEV3`, and `SEV4`. Status is one of `OPEN`,
`INVESTIGATING`, `MITIGATED`, and `RESOLVED`. PostgreSQL check constraints enforce
these values even for writes that bypass the API. Titles are not unique:
different incidents can have identical symptoms and names.

## Boundaries and transactions

Pydantic request schemas validate HTTP input. The SQLAlchemy model defines the
stored representation. Repository methods execute queries and flush changes;
the API owns the transaction and commits before returning success. Exceptions
roll back the write. Sessions close at the end of every request.

PATCH updates only explicitly supplied fields. Empty patches, explicit nulls,
unknown fields, blank text, and timestamps without a timezone are rejected.
The update locks the selected row until commit, so concurrent updates to distinct
fields preserve both changes. Updates to the same field use the last writer.
Status transitions are unrestricted in this milestone; the agent state machine
will have its own transition rules later.

`updated_at` is maintained by SQLAlchemy when it issues an update. Direct SQL
writers must maintain it themselves; there is no database timestamp trigger.

## Listing and indexes

Lists sort newest first by `created_at`, then UUID for deterministic ties.
`limit` defaults to 20 and accepts 1–100. `offset` defaults to zero and must be
nonnegative. Service, status, and severity filters combine with AND.

The primary key supports direct lookups. Composite indexes on `(created_at, id)`
and `(service, created_at, id)` support the global and service-specific list
queries, including backward scans for descending order. Status and severity
indexes are postponed until measurements justify them.

Offset pagination is sufficient for local development. Inserts between requests
can shift pages, and large offsets become expensive. Cursor pagination is a
future improvement if those problems matter.

## Migrations and testing

Run `uv run alembic upgrade head` to apply migrations through `0006`. Docker Compose runs
it before the API starts. `uv run alembic check` detects model/schema drift.
The integration suite also verifies downgrade and upgrade on an isolated
database. Never downgrade a database containing incident data you need.

Set `AI_OPS_TEST_DATABASE_URL` to a PostgreSQL connection with CREATEDB permission.
Tests create uniquely named `ai_ops_test_<uuid>` databases, migrate them, and
remove only those temporary databases afterward. Without that environment
variable, database integration tests are skipped. CI always sets it.

## Query investigation

After migrations, run:

```bash
uv run python scripts/seed_incidents.py --explain
```

This ensures 50 deterministic sample incidents exist without overwriting
existing records. It prints PostgreSQL's actual query plan for the
service-filtered list query with `EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON)`.
The integration suite runs the same command twice and verifies that there are
still exactly 50 sample records and 17 checkout incidents.

PostgreSQL may choose an index scan or a sequential scan for this small dataset.
Neither is inherently a failure. Compare actual rows, execution time, buffer
usage, and sort behavior before introducing more indexes.

On 2026-11-12, the isolated 50-row dataset produced a backward index scan using
`ix_incidents_service_created_id`. It returned 17 rows, used four shared buffer
hits with no reads, and reported 0.023 ms execution time and 0.268 ms planning
time. These are a single warm local run, not a production performance baseline.

## Tool executions

Migration `0002` adds `tool_executions` with UUID ID, tool name, status,
timezone-aware start/finish timestamps, JSONB arguments, and a JSONB result
envelope containing validated output or a structured failure. Its primary key
supports execution lookup. Migration 0003 adds optional run/step associations.
Each API invocation records the outcome in a transaction
after tool execution. See [tools.md](tools.md) for the execution and crash model.

## Agent runs and steps

Migration 0003 creates agent_runs and run_steps. Runs reference incidents, copy
their original input into an immutable snapshot, and store state, status, sequence,
budget, pending decision, and terminal summary. Steps reference a run and have a
unique sequence within it, before/after states, reason, type, and JSONB payload.

Tool executions can reference both run and step. Both links must be null or both
present, and a step can have only one execution record. Direct tool calls remain
compatible. Run state/status and step budgets are constrained in PostgreSQL.
The application owns the transition table. See [runtime.md](runtime.md).

## Model calls

Migration 0004 adds model_provider, model_name, and reasoning_effort to runs,
backfilling existing runs as mock/deterministic-v1/none. It creates model_calls
with run/step foreign keys, status, normalized request/response JSONB, validated
decision/error JSONB, optional reported token counts, latency, and creation time.
One call belongs to each planning transition; its step ID is unique. Calls sort
by creation time and UUID for inspection. No credentials or raw HTTP error bodies
are stored. See [models.md](models.md).

## Approval requests

Migration `0005` adds `approval_requests` and permits `AWAITING_APPROVAL` on
agent runs. Each approval links to the run and the requesting step, with a
unique partial index covering `PENDING` and `APPROVED` per run. The request
stores the action hash, original tool arguments, simulator revision, and
timestamps. The run row serializes updates to both run state and approval state.

## Action executions and simulator snapshots

Migration `0006` creates `action_executions` and `simulator_services`.
The former stores one action per run and target step, including a stable ID,
retry policy, arguments, optional approval hash, attempts, status, and result.
The latter stores each service's JSONB snapshot and durable generation ID.
The simulator seeds an initial snapshot on first use. The action transaction
commits a simulator mutation and its result together. The run transaction
links the result to the run's history afterward. [Failure recovery details](failure-model.md)
