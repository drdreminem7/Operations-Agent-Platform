# Durable execution and failure recovery

Milestone 9 persists each invoked run action under an ID derived from the run
UUID and the step it is trying to finish. The journal binds that ID to the
tool, arguments, and approval hash. The regular step endpoint resumes an
interrupted run with its current `expected_sequence_number`.

## Transaction boundaries

1. The request locks the run row and checks the expected sequence. It
   commits a `STARTED` action row on a separate connection before dispatch.
2. An action transaction invokes the tool. For bundled simulator writes,
   the simulator change and journal result commit together. A failed tool
   result rolls back its savepoint, then the journal saves the failure.
3. The run transaction consumes any approval, links the saved tool result
   to the run's step, and advances the state. For a healthy recovery check
   it also resolves the incident.

The run uses PostgreSQL `FOR NO KEY UPDATE`. That serializes advancing and
deciding the run while permitting the journal's foreign key reference to the
run. An independent connection pool serves the action transactions. Each
simulator write locks its service row and checks the approved revision again.

## Crash windows

| Interruption | Durable state | Next request |
| --- | --- | --- |
| Before the action marker commits | The run still points to the pending step. | Create the marker and dispatch. |
| After the marker, before tool invocation | `STARTED`, with no result. | The same action ID may replay under its retry policy. |
| During the tool or before its outcome commits | `STARTED`. A PostgreSQL simulator write in that transaction rolls back. | Replay permitted operations. Escalate uncertain ones. |
| After the action transaction commits, during the run transition or tool history write | The journal has the final result. The run still needs to advance. | Reuse the result and finalize the run without invoking the tool again. |
| After the run transaction commits, before the response arrives | The sequence, history, and approval consumption are committed. | The old sequence gets HTTP 409. Fetch the run to continue. |

A successful rollback committed before a crash stays visible after API
restart. The saved result can finalize an approved action even if its approval
expires after execution. A new invocation still requires a valid approval
and matching simulator generation and revision. Approvals created before
the upgrade may refer to the old in-memory generation and fail that check.

## Retry rules

| Tool retry class | Examples | Handling |
| --- | --- | --- |
| `READ_ONLY_IDEMPOTENT` | Service health, deployments, and logs | Replay an interrupted attempt or a timeout under the same ID. |
| `WRITE_IDEMPOTENT` | PostgreSQL simulator rollback | Replay an interrupted uncommitted transaction, or reuse the atomically committed result. |
| `WRITE_NON_IDEMPOTENT` | Restart counter | An interrupted attempt moves to `IN_DOUBT` and the run escalates for review. |
| `NO_RETRY` | Default for a tool without a retry contract | An interrupted attempt moves to `IN_DOUBT`. |

Replayable actions get up to three attempts. A handled timeout that can be
retried leaves the run sequence unchanged, saves `RETRYABLE`, and returns
HTTP 503. Validation, policy, stale approval, and other returned failures
are saved as final results. The API resumes on an explicit step request.
Milestone 10 covers scheduling and workers.

## Inspect and reproduce

`GET /runs/{id}/action-executions` shows the journal ID, target step,
arguments, retry policy, status, attempts, and result. Before finalization,
the journal may already have the result while
`GET /tool-executions/{id}` still returns 404. After finalization both refer
to the same result.

```bash
AI_OPS_TEST_DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:55432/ai_ops \
  uv run pytest -q tests/integration/test_durable_execution.py
```

The tests interrupt dispatch before invocation, during the tool, before
journal persistence, during the run transition and history write, and
after the final commit. They also exercise bounded timeouts and refusing to
replay an uncertain restart.

## Limits outside the simulator

The simulator effect and its result share a PostgreSQL transaction. A real
remote action cannot participate in that transaction. Such adapters need a
provider idempotency key and a way to reconcile outcomes, or a deduplication
protocol such as a transactional outbox and inbox. An interrupted action
could still have an unknown outcome.

The journal covers run actions. An independent request to the direct tool
API commits simulator state and its audit record together. Each new direct
request counts as a new invocation, including when a client resends a
request after losing its response.

Model calls still happen in the run transaction. A cloud model request can
be billed even if the response or database transaction is lost. Retrying
that planning step can call and bill the provider again. The tool journal
does not cover that billing boundary.
