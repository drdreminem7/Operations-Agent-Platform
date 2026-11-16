# Deterministic Agent Runtime

## Responsibilities

The application owns legal states, transitions, persistence, and tool execution.
`domain/runs.py` defines states, statuses, incident snapshots, evidence context,
and typed decisions. `agent/transitions.py` is the explicit transition table.
`agent/decisions.py` chooses read requests from saved evidence.
`agent/engine.py` coordinates one state transition per HTTP step request.

The default mock provider uses Python rules. Milestone 5 adds an optional OpenAI
provider behind the same interface. Each PLAN invokes the run's saved provider
and stores a model-call record. See models.md for configuration and error behavior.

## State flow

```text
NEW -> TRIAGE -> GATHER_CONTEXT -> PLAN -> ACTION_SELECTED -> EXECUTING -> VERIFY
                    ^                                                    |
                    |____________________________________________________|

VERIFY -> RESOLVED when service health is healthy
PLAN -> ESCALATED after evidence gathering cannot safely resolve the incident
Any active state -> ESCALATED when the step budget is exhausted
Any active state -> FAILED for a controlled failure
```

Terminal states have no outgoing transitions. A transition not in the table raises
IllegalTransitionError. Clients submit an expected sequence number, never a desired
state. Status is derived from state: ACTIVE, SUCCEEDED, ESCALATED, or FAILED.

## Persistence

Migration 0003 creates agent_runs and run_steps and adds optional run/step links
to tool_executions. An incident can have multiple independent runs. Run creation
copies title, service, severity, description, and started_at into a snapshot.
Later incident edits do not change an existing run's investigation.

Creation records step zero, from no prior state to NEW. Every transition adds
the next unique sequence number and updates the run in the same transaction.
Pending tool decisions are saved before execution. Context is rebuilt from the
snapshot and TOOL_EXECUTED step payloads instead of process memory.

An execution step saves the state transition, full tool-result payload, and the
linked tool_executions record in one commit. Direct tool invocations remain
supported with null run/step links. Run state/status consistency, step numbering,
foreign keys, and one execution per step are backed by database constraints.

Run completion does not automatically change incident status. The operator can
update the incident separately until the lifecycle relationship is designed.

## Manual API

```text
POST /incidents/{id}/runs       body: {"max_steps":30}
GET  /runs/{id}
POST /runs/{id}/step            body: {"expected_sequence_number":0}
GET  /runs/{id}/steps
```

Run creation returns 201 and a Location header. Each successful step returns the
updated run. Use its sequence_number for the next request. Missing records return
404. Terminal, stale, or duplicate step requests return 409. Invalid inputs return
422. Unexpected database failures roll back the transaction and do not report
successful progress.

The max_steps range is 1–100, default 30. It counts transitions after creation.
The final allowed transition is reserved for escalation if more progress would
otherwise be attempted. The run cannot exceed its configured step budget.

Run creation also accepts optional model_provider (mock or openai). Responses
include the frozen provider, model_name, and reasoning_effort. Inspect planning
calls at GET /runs/{id}/model-calls. Unconfigured cloud access returns 503; handled
model failures commit a FAILED transition and model-call audit record.

## Decision rules and example outcomes

In mock mode, first inspect service health. If that returns healthy, VERIFY ends the run as
RESOLVED: the current snapshot needs no remediation. Otherwise inspect recent
deployments, then logs from ten minutes before to ten minutes after incident start.
After those reads, PLAN escalates. A deployment within 30 minutes before incident
start plus later error logs yields a recommendation for operator rollback review.
Other evidence yields an insufficient-evidence escalation. Correlation is a simple
heuristic and is not proof of causation.

With incident start `2026-11-12T08:00:00Z`:

- checkout-api: three tools, 19 transitions, ESCALATED with a v42 review recommendation.
- payment-service: one health read, 7 transitions, RESOLVED.
- unknown-service: failed health read, 7 transitions, FAILED.
- max_steps=3: budget escalation at sequence 3 before a tool executes.

All operational data remains the fixed simulator snapshot from Milestone 3.

## Concurrency and crashes

Each step locks the run row with SELECT FOR UPDATE. After acquiring the lock,
the engine checks expected_sequence_number. Two concurrent requests carrying the
same number produce one successful transition and one 409. The unique run/sequence
constraint additionally prevents duplicate history entries.

The transaction and row lock remain open during tool calls and model requests,
each bounded by its configured deadline.
This is an intentional single-process V0 tradeoff: it serializes a run and avoids
introducing worker leases before background execution is needed. Tool execution
is bounded by the existing cooperative timeout.

A crash after the tool returns but before commit can cause the read to run again
when the same step is retried. There is no exactly-once claim. Writes remain
blocked by the tool executor. See failure-model.md for recovery boundaries.

## Demonstrate

```bash
docker compose up --build -d --wait
uv run python scripts/demo_run.py
uv run python scripts/demo_run.py --service payment-service
uv run python scripts/demo_run.py --service unknown-service
uv run python scripts/demo_run.py --max-steps 3
```

Each command creates a clearly named demonstration incident and a new run, then
prints every state transition. To continue an existing run instead, substitute
its UUID:

```bash
uv run python scripts/demo_run.py --run-id RUN_ID
```

The script is a client repeatedly calling the manual-step API. There is no
background worker; runs stay at their committed state until another step request.
