# Background execution

Create a run with `"background": true` to queue it in PostgreSQL in the same
transaction as the run. The separate worker polls with `FOR UPDATE SKIP LOCKED`.
Each lease covers one step and has a token, deadline, and sequence. A heartbeat
extends the deadline while the step runs. The engine verifies the token under
the run lock. If a worker exits, another can claim the job after the deadline
and uses the latest committed step and durable action result.

The default worker has two polling slots. Set `AI_OPS_WORKER_CONCURRENCY` to tune
this. SIGTERM stops polling and lets claimed steps finish. A waiting approval
parks its job until a human decides or it expires. Approve makes the run ready
again, while denial ends the run. The worker backs off on exceptions. Five
consecutive failures without progress move the job to `DEAD`.

```bash
docker compose up --build -d --wait
uv run python scripts/demo_run.py --provider mock --background
curl -fsS http://localhost:8010/runs/RUN_ID/job
uv run python scripts/demo_run.py --run-id RUN_ID --background
```

On fresh checkout data, approve the rollback when the demo pauses. A
`DEAD` job can be requeued with `POST /runs/{run_id}/job/retry`. Manual
runs still use the step endpoint. Background runs reserve advancement for
the worker.

The queue permits redelivery. The run lock, expected sequence, and action
journal protect committed progress after a lost lease or response. An expired
lease cannot cancel an external operation already in flight.
