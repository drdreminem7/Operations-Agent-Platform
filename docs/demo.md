# Milestones 0–9 Demo

## Start

Start Docker Desktop and run these commands from the repository root.

```bash
uv sync --locked --all-groups
docker compose up --build -d --wait
docker compose ps
```

The API is at `http://localhost:8010`. Swagger UI is at
`http://localhost:8010/docs`. PostgreSQL is published at `localhost:55432`.
Docker applies migrations before starting the API. Local Python commands use
the default database URL or an override supplied through `AI_OPS_DATABASE_URL`.

## Show the operator workflow

1. Check readiness:

```bash
curl -sS http://localhost:8010/ready
```

2. Create an incident. Save the returned incident ID:

```bash
curl -i http://localhost:8010/incidents \
  -H 'Content-Type: application/json' \
  -d '{"title":"Checkout latency after deployment","service":"checkout-api","severity":"SEV2","description":"p95 latency increased to 1800ms after v42","started_at":"2026-11-12T08:00:00Z"}'
```

3. Discover the available contracts:

```bash
curl -sS http://localhost:8010/tools
```

4. Read checkout health:

```bash
curl -i http://localhost:8010/tools/get_service_health/execute \
  -H 'Content-Type: application/json' \
  -d '{"arguments":{"service_name":"checkout-api"}}'
```

Expect degraded status, 1800 ms p95 latency, and error rate 0.12. Save the returned
execution ID or Location header; it points to a persistent execution result.

5. Read recent deployments:

```bash
curl -sS http://localhost:8010/tools/get_recent_deployments/execute \
  -H 'Content-Type: application/json' \
  -d '{"arguments":{"service_name":"checkout-api","limit":2}}'
```

Expect active deployment v42 at 07:52 UTC, preceded by v41.

6. Search the matching logs in the fixed scenario time window:

```bash
curl -sS http://localhost:8010/tools/search_logs/execute \
  -H 'Content-Type: application/json' \
  -d '{"arguments":{"service_name":"checkout-api","query":"timeout","start_time":"2026-11-12T08:00:00Z","end_time":"2026-11-12T08:10:00Z","limit":10}}'
```

Expect two timeout entries. Use these fixed timestamps rather than the current
clock: the simulator is deterministic.

7. Show a rejected request and its persisted failure:

```bash
curl -i http://localhost:8010/tools/get_service_health/execute \
  -H 'Content-Type: application/json' \
  -d '{"arguments":{"service_name":"checkout-api","permission_level":"ADMIN"}}'
```

Expect HTTP 422 with error code INVALID_ARGUMENTS. Clients cannot change tool
permissions through arguments. Save the execution ID from this result too.

8. Replace EXECUTION_ID with a returned UUID and retrieve its record:

```bash
curl -sS http://localhost:8010/tool-executions/EXECUTION_ID
```

Restart the API and run that same lookup again to demonstrate persistence:

```bash
docker compose restart api
docker compose up -d --wait
```

9. Replace INCIDENT_ID with the incident UUID and mark the investigation started:

```bash
curl -X PATCH http://localhost:8010/incidents/INCIDENT_ID \
  -H 'Content-Type: application/json' \
  -d '{"status":"INVESTIGATING"}'
```

This sequence demonstrates direct operator-driven tool use. The next section
demonstrates the deterministic runtime selecting tools and saving run history.

## Show deterministic investigation

```bash
uv run python scripts/demo_run.py
```

The script creates a checkout incident and a run, then calls the manual-step API
until it terminates or pauses for approval. With the initial simulator fixture,
expect three reads and `AWAITING_APPROVAL` at sequence 19 with a v41 proposal.
See [the approval demo](approvals.md#run-the-demo) for the operator decision
and resume steps. After approval, the mock checkout run rolls back to v41,
takes a fresh health reading, and resolves the run and incident at sequence 23.
The recorded run includes the planning calls, approval, tool results, and
final incident state. [Recorded checkout demo](demo-v0.1.0.md)

The active simulator version now persists across API restart. After a successful
rollback, use a fresh development database or the isolated integration tests
to demonstrate the degraded checkout scenario again. [Failure recovery demo](failure-model.md#inspect-and-reproduce)

Compare the other outcomes:

```bash
uv run python scripts/demo_run.py --service payment-service
uv run python scripts/demo_run.py --service unknown-service
uv run python scripts/demo_run.py --max-steps 3
```

Expect RESOLVED after one healthy read, FAILED after an unknown-service read, and
ESCALATED when the step budget is exhausted, respectively. Each command creates
a new demo incident and run.

For a slower presentation, use Swagger UI at /docs:

1. POST /incidents with the example above and copy its UUID.
2. POST /incidents/{id}/runs with `{"max_steps":30}`. Copy the run UUID.
3. POST /runs/{id}/step with `{"expected_sequence_number":0}`.
4. Repeat using each response's sequence_number. Inspect pending_decision when
   the state is ACTION_SELECTED or EXECUTING.
5. GET /runs/{id}/steps shows the whole history and tool-result payloads.
6. Restart the API while a run is at EXECUTING. Fetch the current run and resume
   at its current sequence. The pending action and any saved result survive.
   The simulator's persisted revision keeps an approval valid until it expires
   or the target service changes.
7. After termination, another step request returns 409.

To finish a manually started run through the script:

```bash
uv run python scripts/demo_run.py --run-id RUN_ID
```

The default investigation is deterministic. Every PLAN now has a model-call
record at GET /runs/{id}/model-calls. With a configured cloud credential, the same
runtime can use real model decisions:

```bash
uv run python scripts/demo_run.py --provider mock
uv run python scripts/demo_run.py --provider openai
```

See models.md for local credential setup and API-container recreation before the
cloud command. Operational evidence is simulated for each provider. Ollama
and mock runs use the same approval workflow.

## Verify and inspect

```bash
uv run ruff check .
uv run ruff format --check .
uv run mypy src tests scripts
uv run pytest -m 'not integration'
AI_OPS_TEST_DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:55432/ai_ops make check
```

The full command runs database integration tests using temporary databases.
Without the environment variable, those tests are skipped.

```bash
uv run alembic current
uv run alembic check
uv run python scripts/seed_incidents.py --explain
docker compose logs -f api
docker compose exec db psql -U postgres -d ai_ops
```

Inside psql:

```sql
SELECT id, tool_name, status, arguments_json FROM tool_executions;
```

Use `\q` to exit psql. `docker compose down` stops the project and retains its
database volume.
