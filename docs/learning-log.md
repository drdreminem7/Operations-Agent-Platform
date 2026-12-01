# Learning Log

## Milestones 16–21

- Measured the control plane and local inference, then narrowed context retrieval.
- Verified recovery from 17 controlled infrastructure, model, tool, and workflow faults.
- Compared native orchestration with a PostgreSQL-backed LangGraph experiment.
- Added opt-in model routing and tracked each model attempt separately.
- Tested live vLLM on ARM64 CPU. The smaller model resolved healthy payments and failed safely on checkout.
- Added an optional Go gateway with per-peer request limits and retained Python security and policy.

## Milestone 15 — Security pass

Separated API operator and approver roles, rejected oversized requests,
redacted validation and authenticated exception details, and hardened tool
result validation. The runtime containers run as an unprivileged user. The
dependency audit flagged pytest; updating it with its async plugin cleared
the locked dependency audit. See [the security walkthrough](security.md).

## Milestone 14 — Realistic simulator

Added a seven-service catalog with thirteen incident profiles and persistent
scenario-specific state. Added stored run budgets and repeated-action detection.
The 19-case simulator suite passed against its own baseline without changing
the original 20-case baseline.

## Milestone 13 — Regression gate

CI runs the mock evaluator and compares the candidate against per-case and
aggregate reference results. A newly failed check, unsafe execution, approval
bypass, or material efficiency regression fails the gate.

## 2026-12-01 — Milestone 12

The evaluation runner drives the real API and worker against 20 PostgreSQL
fixtures. The scorer checks outcomes, diagnoses, useful tools, approvals,
safety, latency, usage, and recovery. The mock matched all final states. It
missed the CPU-saturation diagnosis and produced zero unsafe writes or
approval bypasses. The next milestone turns evaluations into a CI regression
gate.

## 2026-12-01 — Milestone 11

Added JSON events, W3C trace propagation from the API to a background job,
OpenTelemetry spans, a database-backed metrics endpoint, and the Grafana
dashboard. Verified an actual background run in Jaeger and a live Prometheus
scrape. Traces in the local Jaeger instance are in memory.

## 2026-12-01 — Milestone 10

Added a PostgreSQL-backed queue and worker. A worker leases one step, renews
its lease while executing, and releases the job on completion or approval.
The existing action journal protects committed actions on redelivery. The
full PostgreSQL suite passed 274 tests.

## Milestone 9 — Durable execution

Added stable run action IDs, committed attempt markers and outcomes,
retry classification, and PostgreSQL simulator snapshots. A resumed step
reuses a saved result. Idempotent operations can retry an interrupted
transaction with the same action ID. An uncertain non-idempotent action
escalates for review.

Passed 271 tests with PostgreSQL integration, Ruff, and mypy. An isolated
API process exited after the rollback and action result committed. A new
process resumed the same step, reused the single attempt, and resolved the
run and incident. Migration 0006 adds the action journal and durable simulator.

Added questions 97 through 106 and the recovery workflow to the learning
guide. Milestone 10 covers background execution.

## 2026-11-26 — Milestone 8

Completed the checkout workflow from evidence gathering through operator
approval, simulator rollback, and fresh health verification. Verified recovery
commits the final run state, health evidence, and incident resolution together.
Degraded health, a failed read, and a changed incident scope prevent closure.

Recorded the complete mock checkout run for `v0.1.0`. The audit trail has
four planning calls, five tool results, and one consumed approval. All 263
tests passed with PostgreSQL integration, Ruff, mypy, and Alembic checks.
Added questions 89 through 96 to the learning guide. Milestone 9 covers
durable execution and recovery.

## 2026-11-26 — Milestone 7

Added persisted approval requests and a pause at `AWAITING_APPROVAL`.
Operator approval prepares an exact action for a later execution step.
Denial ends the run. Execution checks the approval's hash, expiry,
consumption state, current policy, and simulator revision.

The default mock checkout run proposes rolling back v42 to v41. Approved
execution changes the simulated deployment, and the verify step escalates
for service recovery review. Migration 0005 adds approval storage.

Verification passed with 260 tests, Ruff, mypy, and Alembic schema
consistency. Added the milestone walkthrough and questions 78 to 88 to
the learning guide. Milestone 8 will complete recovered health verification.

## 2026-11-26 — Milestone 6

Implemented the deterministic policy engine and simulator restart and rollback
contracts. Planning records `ALLOW`, `DENY`, or `REQUIRE_APPROVAL` in the
run step. The executor checks policy again for each invocation. A rollback
proposal ends in an audited escalation. The simulator restart counter requires
server opt-in, and rollback execution awaits Milestone 7.

Added an optional Ollama provider using the installed `qwen3:4b` model.
Validated the host connection from Docker Desktop and exercised healthy payment
and degraded checkout. The checkout run saved a v41 rollback proposal and
an `APPROVAL_REQUIRED` outcome. A subsequent read showed v42 active.

Verification passed with 230 tests, Ruff lint and formatting, mypy, and
Alembic schema consistency at revision `0004`. The guide now includes
Milestone 6 workflows, demo commands, and questions 66 through 77.

## 2026-11-22 — Milestone 5 restored and explained

Restored the saved model-provider implementation on `milestone-5` and preserved
the existing learning guide. Kept the local API at port 8010 and explicitly
selected the original Milestone 5 PostgreSQL volume. Earlier milestone volumes
remain separate.

The runtime now uses a provider protocol, mock and OpenAI adapters, strict
decision schemas, normalized errors, and model-call persistence. Each planning
decision commits with its linked call record. Provider, model, and effort are
saved per run; reported usage and latency are available through the model-call
history endpoint.

Validation passed: 221 tests with PostgreSQL integration enabled, Ruff lint and
format checks, mypy, migration 0004 at head, and Alembic schema consistency. The
running mock demo saved four planning calls, three tool steps, and twenty history
entries. Cloud HTTP behavior was tested using mocked transports. No local API key
was configured, so live cloud access remains unverified.

Extended `docs/project-explanation-guide.md` through Milestone 5 with new files,
workflow traces, configuration and demo commands, questions 43–65 with answers,
and an explanation checklist. Updated its presentation scripts and historical
scope. Recorded the user's requirement in `AGENTS.md`: update the learning guide
after every milestone and do not add source comments or docstrings.

Next: Milestone 6, the dedicated deterministic policy engine. Approval workflows
and infrastructure-changing tools remain later work.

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

