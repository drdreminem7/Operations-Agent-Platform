# Milestone 7 human approvals

A tool proposal with policy outcome `REQUIRE_APPROVAL` moves the run to
`AWAITING_APPROVAL`. PostgreSQL saves the proposal and its planning step in
one transaction. The request fixes the run, tool, arguments, creation and
expiry times, and the simulator revision. A SHA-256 hash binds these values
using JSON with sorted keys and UTC timestamps.

| Endpoint | Behavior |
| --- | --- |
| `GET /approvals/pending` | Lists unexpired requests for runs waiting for a decision. |
| `GET /approvals/{id}` | Shows the saved request and its current status. |
| `POST /approvals/{id}/approve` | Checks the action hash and resumes the run at `ACTION_SELECTED`. |
| `POST /approvals/{id}/deny` | Records the denial and ends the run as `ESCALATED`. |

Approval and denial take no request body. Repeated decisions, decisions after
expiry, and decisions for runs no longer awaiting approval return HTTP 409.
Unknown approval IDs return HTTP 404. A step on a waiting run returns HTTP 409
until a decision arrives or the request expires.

## Execution and recovery

Approval does not call the tool. It records an operator decision. A subsequent
step moves the run to `EXECUTING`. The execution step loads the approved row
and checks current policy, expiry, the run and tool arguments, and the simulator
revision. A completed attempt consumes the approval, and the approval update,
tool result, and run step commit together. An expired request becomes
`EXPIRED` when a step processes it. A mismatch or stale action is blocked and
the approval becomes `INVALIDATED`.

Each request expires 15 minutes after creation. An approval uses the original
expiry time. The agent opens a request only if the run has enough steps to
approve and invoke the tool. Decisions and run advancement lock the same run
row, and a partial unique index limits each run to one open request. Direct tool
invocation still returns HTTP 403 for an approval-required action.

The local API treats callers of the approval routes as operators. Deployments
with multiple users need authentication and reviewer authorization. Model
providers return tool proposals through a separate interface without access to
approval decisions.

The simulator revision includes a process identifier and a per-service revision.
Changing the target service's simulator state or restarting the API invalidates
execution under earlier approvals. PostgreSQL keeps the approval history. A
failed database commit cannot undo a simulator write. If a rollback already
changed the version before the commit failed, that revision change blocks a
retry under the original approval. This is an in-memory simulator, with durable
side effects and recovery reserved for later work.

## Run the demo

With checkout at its initial simulated deployment `v42`, run:

```bash
docker compose up --build -d --wait
uv run python scripts/demo_run.py --provider mock
curl -fsS http://localhost:8010/approvals/pending | uv run python -m json.tool
```

The mock run waits at sequence 19. Find its approval record by matching the run
ID and review `tool_name` and `arguments_json`. You can approve or deny in the
[local API docs](http://localhost:8010/docs) or use one of these commands after
replacing `APPROVAL_ID`:

```bash
curl -fsS -X POST http://localhost:8010/approvals/APPROVAL_ID/approve
```

```bash
curl -fsS -X POST http://localhost:8010/approvals/APPROVAL_ID/deny
```

Resume or inspect the run using its printed ID:

```bash
uv run python scripts/demo_run.py --run-id RUN_ID
curl -fsS http://localhost:8010/approvals/APPROVAL_ID
curl -fsS http://localhost:8010/runs/RUN_ID/steps | uv run python -m json.tool
```

An approved rollback changes the active simulated deployment to `v41`.
The next step takes a fresh health reading and resolves the run and incident
when the service is healthy and the incident still refers to the same service
and start time. A denied run leaves the deployment at `v42`. An API restart
restores the initial fixture and invalidates execution under approvals created
in the prior process. [Recorded checkout demo](demo-v0.1.0.md)
