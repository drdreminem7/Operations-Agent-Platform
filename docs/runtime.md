# Deterministic Agent Runtime

## Responsibilities

The application owns legal states, transitions, persistence, and tool execution.
`domain/runs.py` defines states, statuses, incident snapshots, evidence context,
and typed decisions. `agent/transitions.py` is the explicit transition table.
`agent/decisions.py` chooses read requests from saved evidence.
`agent/engine.py` coordinates one state transition per HTTP step request.

The default mock provider uses Python rules. OpenAI and Ollama use the same
provider interface. Each PLAN invokes the run's saved provider and stores a
model-call record. The policy engine checks proposed tool calls before selection
and before execution. See [models.md](models.md) and [policy.md](policy.md).

## State flow

```text
NEW -> TRIAGE -> GATHER_CONTEXT -> PLAN -> ACTION_SELECTED -> EXECUTING -> VERIFY
                    ^                                                    |
                    |____________________________________________________|

VERIFY -> RESOLVED when service health is healthy
PLAN -> ESCALATED after evidence gathering cannot safely resolve the incident
PLAN -> AWAITING_APPROVAL -> ACTION_SELECTED after operator approval
AWAITING_APPROVAL -> ESCALATED after denial or expiry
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

A healthy post-rollback read resolves the incident in the same transaction as
the run transition and verification result. The incident must still match the
run's service and start time. A routine healthy read without rollback resolves
only the run.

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

Run creation also accepts optional model_provider (mock, openai, or ollama). Responses
include the frozen provider, model_name, and reasoning_effort. Inspect planning
calls at GET /runs/{id}/model-calls. Unconfigured cloud access returns 503; handled
model failures commit a FAILED transition and model-call audit record.

## Decision rules and example outcomes

In mock mode, first inspect service health. If that returns healthy, VERIFY ends the run as
RESOLVED: the current snapshot needs no remediation. Otherwise inspect recent
deployments, then logs from ten minutes before to ten minutes after incident start.
After those reads, a deployment within 30 minutes before incident start plus
later error logs can produce a rollback proposal for a previous version.
Other evidence yields an insufficient-evidence escalation. Correlation is a simple
heuristic and is not proof of causation.

With incident start `2026-11-12T08:00:00Z`:

- checkout-api: three reads and AWAITING_APPROVAL at sequence 19 with a v41 proposal.
- payment-service: one health read, 7 transitions, RESOLVED.
- unknown-service: failed health read, 7 transitions, FAILED.
- max_steps=3: budget escalation at sequence 3 before a tool executes.

With operator approval, checkout switches to the healthy v41 simulator profile.
In the next `VERIFY` step, application code calls `get_service_health` for the
incident's service without another provider call. The fresh result is saved as
`RECOVERY_CHECKED` with a link to the rollback execution. A healthy reading
resolves the run and incident, an unhealthy service escalates, and a failed
health tool fails the run. If an operator changed the incident's service or start
time since the run began, the run escalates for review.

The simulator starts with its fixed incident fixture. Runtime changes remain
in PostgreSQL across API restarts. The first release recording used an earlier
simulator implementation. [Recorded checkout demo](demo-v0.1.0.md)

## Concurrency and crashes

Each step locks the run row with SELECT FOR UPDATE. After acquiring the lock,
the engine checks expected_sequence_number. Two concurrent requests carrying the
same number produce one successful transition and one 409. The unique run/sequence
constraint additionally prevents duplicate history entries.

The transaction and row lock remain open during tool calls and model requests,
each bounded by its configured deadline.
This serializes a run without worker leases. Tool execution
is bounded by the existing cooperative timeout.

Run tool actions use a durable journal. If the action result commits before a
run step is finalized, stepping again reuses the result. A replayable action
with an interrupted transaction can run again under the same action ID.
An uncertain non-idempotent action escalates. Fetch the current run sequence
before resuming. [Failure recovery details](failure-model.md)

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
