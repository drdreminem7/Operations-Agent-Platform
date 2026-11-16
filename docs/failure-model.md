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

The simulator tools have no side effects, so repeating a read is acceptable.
Side-effecting tools are prohibited. Provider failures end the run as FAILED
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

Execution is not exactly once. A crash can leave an unrecorded read. Adding write
tools will require action-specific approval, idempotency/deduplication, explicit
retry classification, and recovery protocols before they are enabled. Holding a
database transaction during a tool is acceptable for current short reads, not a
general-purpose worker architecture. Timeouts rely on cooperative async cancellation.

## Model calls

Milestone 5 persists planning calls and their transitions atomically. Provider
refusals, malformed decisions, invalid/prohibited tool requests, rate limits,
timeouts, and transport errors are recorded as model-call failures and end the run
as FAILED. Missing provider configuration returns 503 without advancing the run.
Provider/model selection remains pinned when a run resumes.

Model calls are external effects with billing consequences. If the provider
processed a request but the process dies or the database commit fails, there may
be no local record despite incurred usage. A manual step retry may bill again.
Likewise, client timeout cannot prove that the provider did no work. There is no
automatic provider retry or fallback. Model calls currently hold the run lock and
transaction until their bounded deadline and persistence complete. Durable call
recovery and spending limits remain future work.
