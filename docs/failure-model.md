# Current Failure Model

## Step transaction

Each runtime step locks a run, checks its expected sequence, reconstructs any
required context, and commits the new state and history together. Tool steps also
commit their linked execution record in that transaction.

| Failure point | Database result | On retry |
| --- | --- | --- |
| Before transaction or row lock | No changes | Same expected sequence can advance |
| After selecting a decision but before commit | Decision/transition roll back | Decision is recomputed |
| After committing ACTION_SELECTED or EXECUTING | Pending action survives | Another process can read and advance it |
| During a tool read | Transaction can roll back if process dies | Read may execute again |
| After tool returns, before commit | Tool outcome and state may be absent | Read may execute again |
| After database commit, before HTTP response | State/history are already durable | Old expected sequence gets 409; retrieve current state |
| During execution-record persistence | State, step, and execution roll back together | Retrying repeats the read |

Reads are safe to repeat. A restart, if explicitly enabled, increments an
in-memory counter that can outlive a failed database commit. High-risk rollback
requires a current approval. Provider failures end the run as FAILED
with a sanitized reason. Handled tool failures are recorded on the transition to
VERIFY, then the next step ends the run as FAILED. A client disconnect or database
failure may instead abort the transaction; it is not silently converted to success.

## Concurrency

Requests on the same run serialize using a PostgreSQL row lock. Stale and duplicate
requests return 409. Independent runs can progress separately. There is no job
queue, lease, heartbeat, distributed scheduling, or automatic crash resume yet.

## Guarantees and limits

Committed state and history survive application restarts. A pending decision is
stored with its arguments. Incident edits cannot silently alter that snapshot.
Every committed transition has one ordered step, and each runtime tool result is
linked to its run and step. A step budget bounds investigation length.

Execution is not exactly once. A crash can leave an unrecorded invocation.
High-risk execution requires action-specific approval, and durable side effects
need idempotency and recovery protocols. The run lock spans the tool call, which
fits short simulator calls. Timeouts rely on cooperative async cancellation.

## Model calls

Milestone 5 persists planning calls and their transitions atomically. Provider
refusals, malformed decisions, invalid/prohibited tool requests, rate limits,
timeouts, and transport errors are recorded as model-call failures and end the run
as FAILED. Missing provider configuration returns 503 without advancing the run.
Provider/model selection remains pinned when a run resumes.

Cloud model calls are external effects with billing consequences. If the provider
processed a request but the process dies or the database commit fails, there may
be no local record despite incurred usage. A manual step retry may bill again.
Likewise, client timeout cannot prove that the provider did no work. There is no
automatic provider retry or fallback. Model calls currently hold the run lock and
transaction until their bounded deadline and persistence complete. Durable call
recovery and spending limits remain future work.

## Approval decisions

The run lock serializes approval creation, approve and deny requests, and
execution. An approval expires after 15 minutes, including the time between
operator approval and execution. The action hash binds the exact arguments and
the simulator revision. Expiry, changed arguments, and changed simulator
state block execution. An API restart restores the fixture and changes the
simulator process identifier.

The database commits the consumed approval, run step, and tool result together.
If a simulator rollback succeeds before that commit fails, the revision
invalidation prevents repeating the same rollback with the old approval.
The database cannot reconstruct the unrecorded simulator result. See
[approvals.md](approvals.md).

## Recovery verification

The post-rollback health read, final transition, tool record, and incident
status update are committed together. If that commit fails, a retry takes
another health reading. If the simulator reset between rollback and
verification, the check sees the initial degraded checkout fixture and
escalates instead of closing the incident from earlier evidence.
