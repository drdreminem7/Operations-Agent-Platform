# Learning Log

## 2026-11-12 — Milestone 5

### Built

ModelProvider protocol, deterministic adapter, OpenAI Responses HTTP adapter,
strict decision schema and prompt construction, application decision checks,
model-call persistence and inspection, migration 0004, and per-run provider/model
selection. Extended the demo client and Docker configuration for opt-in cloud use.

### Design decision

Keep mock as default, validate returned decisions before selecting actions, and
retain executor checks. Pin provider/model/effort to runs. Use explicit deadlines,
bounded output, no automatic retries, and no fallback. Record usage only when
reported, without invented costs. Credentials are excluded from prompts/history.

### Verification

The initial full suite passed 221 tests, including real-adapter mocked HTTP tests
and PostgreSQL call history, invalid outputs, rate limits, transaction rollback,
provider pinning, and credential redaction. Ordinary test clients explicitly select
mock and no key, independent of local cloud settings.

The final full gate also passed 221 tests, Ruff, formatting, and strict mypy.
Docker migration 0004 is applied with no schema drift. The live mock demo ended
at sequence 19 with four saved planning records and null token counts. Explicit
cloud selection without a configured key returned 503 without creating a run.
Both containers are healthy. The prohibited-tool advertisement test was tightened
and its 26-test provider group passed afterward.

### Limitations

No cloud key is configured in the current environment, so a paid live OpenAI
request cannot be verified here. The adapter is tested against a mocked endpoint.
A failed local commit can lose a model-call record after external billing. No
automatic recovery, fallback, dollar-cost estimate, or spending controller yet.

### Next step

Configure a local API key for a live smoke test, then Milestone 6: dedicated
actor/context-aware policy engine and simulator side-effect tool contracts.

## 2026-11-12 — Milestone 4

### Built

Application-owned state machine, deterministic decision provider, incident
snapshots, persistent agent runs and ordered steps, linked tool executions, and
manual stepping endpoints. Added migration 0003 and a demonstration client.

### Design decision

Advance one transition per request. Lock the run and require the caller's expected
sequence number to reject duplicate or stale requests. Persist pending actions
and rebuild evidence from committed steps. Enforce a maximum transition budget.

### Verification

Tests cover every legal and illegal state pair, provider decisions, complete
investigations, healthy resolution, failed tools, budget escalation, restart
resume, original incident snapshots, concurrent steps, atomic rollback, and
provider failures. Existing migration checks verify schema consistency and reversal.

The full gate passed 188 tests, Ruff, formatting verification, and strict mypy.
Docker migration 0003 is applied with no schema drift. A live checkout run resumed
from EXECUTING after an API restart and escalated at sequence 19. Healthy-service,
unknown-service, and budget-limited demonstrations produced their expected terminal
states. Four clearly named demonstration incidents/runs were retained locally.

### Limitations

No automatic background worker or model integration. The run lock remains held
during a short read. A crash after the read and before commit can repeat that read
on retry. No side effects or exactly-once guarantee. Incident status remains an
operator-managed field independent of run status.

### Next step

Milestone 5: model-provider abstraction and real structured model decisions.

## 2026-11-12 — Milestone 3

### Built

Typed tool contracts, metadata, registry, executor, a fixed simulator, and three
read-only operational tools. Added discovery, manual invocation, persisted
execution-result lookup, migration 0002, tests, and a reproducible demo guide.

### Design decision

Application metadata owns permissions. Validate input before execution and output
afterward. Restrict execution to reads, apply cooperative timeouts, and record
both successes and handled failures. Retry metadata describes eligibility only;
no automatic retries are implemented yet.

### Bug / failure

An inherited strict validation setting initially rejected JSON timestamp strings.
The log schema now parses timezone-aware timestamp strings while keeping limits
strict. PostgreSQL needed starting before database tests could run.

### Limitations

No automatic investigation or remediation yet. Execution records are not linked
to agent runs. A crash after a read but before persistence can leave an unrecorded
invocation. The current READ guard will later be replaced by richer policy.

### Next step

Milestone 4: deterministic state machine, agent runs, persistent steps, and a fake
decision provider using the tool executor.

### Verification

The quality gate passed 63 tests with PostgreSQL integration enabled, Ruff,
format verification, and strict mypy. The Docker demo created one incident and
three successful tool executions plus an invalid-arguments failure. Migration
0002 is applied, and Alembic reports no schema drift. Saved results are inspected
through the execution lookup endpoint.

## 2026-11-12

### Built

Milestone 2: incident domain types, schema migration, repository, CRUD endpoints,
filtering and pagination, and PostgreSQL integration coverage. Added a repeatable
50-incident seed script and actual query-plan inspection.

### Design decision

Routes own transactions; repositories flush without committing. PATCH locks the
row while applying supplied fields. PostgreSQL constraints backstop API validation.

### Verification

Integration tests cover committed persistence through a new application instance,
partial updates, invalid requests, filters and pagination, concurrent updates,
database constraints, schema drift, migration reversal, and repeatable seeding.

### Limitations

Offset pagination can shift during inserts. Status changes are not yet governed
by a lifecycle policy. The service remains a local development API without auth.

### Next step

Milestone 3: typed tool contracts and deterministic simulator-backed read tools.

## 2026-11-07

### Built

Started the project charter and engineering baseline.

### What I understood today

The LLM is a decision-producing component, not the workflow runtime or security
boundary. Liveness only proves the API process is responding; readiness checks
whether it can serve requests that depend on PostgreSQL.

### Design decision

Use PostgreSQL from the beginning and introduce the model only after a
deterministic workflow exists.

### Bug / failure

None recorded yet.

### What Codex helped with

Repository scaffolding, documentation, configuration, API baseline, and tests.

### What I implemented myself

Project goals and the decision to use an implementation-led collaboration.

### What I still cannot explain

Crash consistency and idempotency semantics have not been designed yet.

### Next step

Complete and verify the engineering baseline, then design incident persistence.

