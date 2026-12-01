# Observability

Start the local telemetry stack with the API, worker, and PostgreSQL.

```bash
docker compose -f docker-compose.yml -f compose.observability.yml up -d --build
uv run python scripts/demo_run.py --service payment-service --background
curl -fsS http://localhost:8010/metrics
docker compose logs -f api worker
```

Open [Grafana](http://localhost:3300/d/operations-agent), [Prometheus](http://localhost:9091),
or [Jaeger](http://localhost:16686). In Jaeger, select the `ai-ops-api` service
and find the run creation request. The API returns an `X-Trace-Id` header for
business requests. Use it to look up that trace in Jaeger. A worker step starts
from the W3C trace context saved alongside the run job. Approval requests appear
in the worker trace. An operator's separate HTTP request to decide an approval
has its own trace and logs the same run ID.

| Signal | Question it answers | Source |
| --- | --- | --- |
| Log | What happened to this particular run? | JSON events with IDs, status, and error codes. |
| Metric | How often is this happening across runs? | Prometheus scrapes aggregate PostgreSQL counts and latency buckets. |
| Trace | Where did this request or background step spend time? | OpenTelemetry spans for HTTP, run steps, models, policy, tools, approvals, and persistence. |

The Grafana dashboard tracks run and approval counts, model and tool activity,
token usage, and run, model, and tool latency. p50 is the median. p95 and p99
show how long slower requests took. The dashboard estimates these percentiles
from histogram buckets over five-minute windows. Those panels fill in after
Prometheus has samples and new runs complete.

Logs and traces carry run and incident IDs for individual investigations.
Metrics use stable series names and latency buckets. Adding each run ID as a
label would create a new series for every run. Events and spans omit incident
descriptions, prompts, tool arguments, tool results, and raw exception messages.

The worker and API share the database. Metrics reflect committed records,
including records that existed before Prometheus started. A tool retry is
visible in traces and the execution journal. The tool metric counts the
finalized executions. Run duration includes time spent waiting for approval.
The overlay exposes its interfaces on localhost. Jaeger retains traces in
memory until its container stops. Scrapes aggregate the database on demand,
so their work grows with the retained history.
