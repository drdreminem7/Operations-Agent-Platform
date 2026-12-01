# Project explanation and questions through Milestone 21

The Operations Agent Platform investigates simulated software incidents through validated tools and a saved workflow. An operator can advance a run manually or let a PostgreSQL-backed worker handle it. The API and worker expose logs, metrics, and traces. Two evaluation suites cover 39 scenarios and run against checked-in baselines in CI. Separate operator and approver roles protect the API when authentication is configured. Mock, Ollama, OpenAI, and vLLM use the same execution and approval rules. Adaptive routing and a Go gateway are optional.

Use the presentation scripts to introduce the project, the walkthrough to demonstrate it, and the questions to check your understanding. Practise answering before reading each sample answer. You should be able to connect an answer to code or a visible API result.

Milestones 0 through 4 cover the foundation. Milestone 5 introduces model providers and model-call history. Milestones 6 and 7 cover authorization and approvals. Milestone 8 records the first release. Milestones 9 and 10 add durable actions and background execution. Milestones 11 and 12 add observability and evaluation. Milestones 13 through 15 add a CI gate, realistic scenarios, run limits, and API security. Milestones 16 through 21 cover performance, faults, LangGraph, routing, self-hosted inference, and the Go gateway. The historical sections show how each capability was introduced.

## Explain the project in one sentence

> I am building an operations investigation platform that gathers evidence through validated tools, coordinates the investigation with explicit state transitions, and saves its decisions and results in PostgreSQL.

## Explain the project in thirty seconds

> An operator queues an investigation into degraded checkout. A worker gathers health, deployments, and logs, then parks the run when the agent proposes a rollback. After approval, the worker applies the rollback and verifies recovery. PostgreSQL saves each step. An operator can follow the run in Jaeger. The evaluation and fault suites check its behavior across incidents, including worker death and recovery after a committed rollback. The optional Go gateway fronts the same API.

## Explain the project in two minutes

> The project is an operations agent platform for investigating software incidents. The engineering problem is coordinating decisions, tool execution, and saved progress so an investigation remains understandable when something fails or the application restarts.
>
> It has a FastAPI backend and a PostgreSQL database. An operator creates an incident describing a problem and starts an investigation run. The run copies the incident's input into a snapshot and advances through a state machine. Every transition is saved with a sequence number and a reason.
>
> A common provider interface supports Python rules, OpenAI, Ollama, and vLLM. The provider gets the incident, saved evidence, tool contracts, and a decision schema. The app checks the proposed arguments and applies its own permission rules. The executor checks policy again before calling a tool, applies a timeout, and validates the result.
>
> In the checkout scenario, the mock provider gathers evidence and proposes rolling back from v42 to v41. Policy pauses the run. Approval lets the operator resume and apply the rollback. The runtime then calls the health tool again. A healthy reading closes the run and incident. A degraded reading escalates for review.
>
> The audit trail records model calls, approvals, tool results, and state transitions. A stable action ID lets the app reuse a committed result after an interruption. A replacement worker can recover an expired job lease. Prometheus measures aggregate performance, while Jaeger traces a specific run across the API and worker. The CI gate compares two suites across 39 cases. Each run has saved time and action limits, and the API can require separate operator and approver credentials.

## Present the project in five to ten minutes

| Order | Show or explain | What the listener should understand |
| --- | --- | --- |
| 1 | The thirty-second introduction | Who uses it and which problem it addresses. |
| 2 | The current milestone | Which capabilities work today. |
| 3 | The architecture below | How requests, decisions, tools, and persistence connect. |
| 4 | `GET /tools` | Tools have declared contracts and permissions. |
| 5 | The checkout demonstration | The runtime selects evidence and reaches an outcome. |
| 6 | The saved run and history | Progress and evidence are available after execution. |
| 7 | A healthy or failing scenario | The engine has different, testable termination paths. |
| 8 | Jaeger trace and Grafana dashboard | Trace one run and compare aggregate behavior. |
| 9 | Evaluation report and the missed CPU diagnosis | Explain what the baseline measures and where the mock falls short. |
| 10 | Gateway replay or vLLM comparison | Show how the HTTP edge and inference provider fit the same Python workflow. |

Avoid starting by listing every library. Establish the problem and demonstrate behavior before discussing implementation choices.

## What is implemented

| Stage | Working capabilities |
| --- | --- |
| Engineering baseline | Python environment, FastAPI, validated settings, health checks, Docker Compose, tests, linting, type checking, and CI configuration. |
| Milestone 2 | Incident creation, retrieval, filtering, pagination, partial updates, PostgreSQL persistence, migrations, and sample data for query investigation. |
| Milestone 3 | Three read-only tools, registry, executor, typed contracts, structured errors, fixed simulator, and persistent tool execution results. |
| Milestone 4 | Investigation runs, explicit transition rules, Python decision rules, snapshots, pending decisions, ordered steps, verification, escalation, budgets, and concurrency checks. |
| Milestone 5 | A provider protocol, mock and OpenAI adapters, strict structured decisions, application validation, model-call records, token and latency accounting, and per-run provider settings. |
| Milestone 6 | Deterministic policy, scoped action checks, simulator restart and rollback contracts, audited outcomes, and local Ollama decisions. |
| Milestone 7 | Persisted approval requests, pending and decision endpoints, action hashes, expiration, simulator revision checks, and single-use rollback authorization. |
| Milestone 8 | Deployment-specific health profiles, a fresh post-rollback check, audited incident resolution, and a recorded v0.1.0 release demo. |
| Milestone 9 | A durable action journal, persistent simulator snapshots, bounded retries, and crash recovery through the normal step endpoint. |
| Milestone 10 | A PostgreSQL queue, lease recovery, bounded concurrent workers, and automatic approval wake-up. |
| Milestone 11 | JSON events, OpenTelemetry traces, Prometheus metrics, and a Grafana dashboard. |
| Milestone 12 | Isolated evaluation runs with twenty typed cases and deterministic scoring. |
| Milestone 13 | Checked-in baselines, candidate comparison, and a CI regression gate. |
| Milestone 14 | Thirteen simulator profiles, named state in PostgreSQL, persisted budgets, and adversarial evaluation. |
| Milestone 15 | Role credentials, request and concurrency limits, redaction, and dependency auditing. |
| Milestone 16 | Local latency baseline and focused context-query experiment. |
| Milestone 17 | Dedicated fault suite, including API and worker process death. |
| Milestone 18 | Isolated LangGraph runtime comparison using PostgreSQL checkpoints. |
| Milestone 19 | Opt-in fast, strong, and fallback routing with per-attempt auditing. |
| Milestone 20 | Streamed vLLM integration and ARM64 CPU evaluation. |
| Milestone 21 | Optional Go gateway for request forwarding and edge limits. |

The incident API supports create, read, list, and update. The approval API lets an operator review and decide pending requests.

## Explain the architecture

```mermaid
flowchart TD
    Operator[Operator or demo client] --> API[FastAPI routes and request validation]
    API --> Incidents[Incident repository]
    Incidents --> DB[(PostgreSQL)]
    API --> Engine[Agent engine]
    API --> Queue[PostgreSQL job queue]
    Queue --> Worker[Background worker]
    Worker --> Engine
    Engine --> Context[Saved snapshot and evidence]
    DB --> Context
    Context --> Provider[Mock, OpenAI, or Ollama provider]
    Provider --> Decision[Validated decision]
    Decision --> Engine
    Engine --> Policy[Policy engine]
    Policy --> Approval[Approval required]
    Approval --> DB
    Operator --> DecisionAPI[Approve or deny]
    DecisionAPI --> Engine
    Engine --> Executor[Tool executor]
    Executor --> Policy
    API --> Executor
    Executor --> Registry[Registry lookup]
    Registry --> Tool[Registered tool implementation]
    Tool --> Simulator[PostgreSQL-backed simulator]
    Simulator --> Result[Validated tool result]
    Result --> Engine
    Engine --> DB
```

For a direct tool request, the tool route persists the returned result. For an investigation, the engine persists the result together with the run transition and its history entry. The executor returns a result; it does not own the database transaction.

Four responsibilities are especially useful to explain:

| Component | Responsibility | Example |
| --- | --- | --- |
| Decision provider | Choose the next requested action from saved evidence. | Request checkout health. |
| Engine | Enforce workflow rules and coordinate a committed step. | Save a pending request and later execute it. |
| Registry | Resolve application-registered tool names and expose their contracts. | Find the `GetServiceHealth` implementation. |
| Executor | Validate and invoke a tool through the common execution boundary. | Reject invalid arguments or return a timeout failure. |

## Trace the important code

Paths below are relative to the project root.

| File or directory | What you should explain |
| --- | --- |
| [`pyproject.toml`](../pyproject.toml) and [`uv.lock`](../uv.lock) | Project metadata, dependencies, development tools, and locked dependency versions. |
| [`docker-compose.yml`](../docker-compose.yml) and [`Dockerfile`](../Dockerfile) | API and PostgreSQL startup, port mappings, migration startup, and the persistent database volume. |
| [`src/ai_ops/config.py`](../src/ai_ops/config.py) | Validated settings from environment variables and an optional local `.env`. |
| [`src/ai_ops/api/app.py`](../src/ai_ops/api/app.py) | Application construction, shared resources, router registration, and database cleanup. |
| [`src/ai_ops/api/dependencies.py`](../src/ai_ops/api/dependencies.py) | How a request receives a database session. |
| [`src/ai_ops/api/routes/incidents.py`](../src/ai_ops/api/routes/incidents.py) | Incident HTTP endpoints and write transactions. |
| [`src/ai_ops/api/schemas/incidents.py`](../src/ai_ops/api/schemas/incidents.py) | Request validation and response contracts. |
| [`src/ai_ops/persistence/models.py`](../src/ai_ops/persistence/models.py) | SQLAlchemy models for incidents, runs, steps, and tool executions. |
| [`src/ai_ops/persistence/repositories/incidents.py`](../src/ai_ops/persistence/repositories/incidents.py) | Incident queries, filtering, ordering, and partial updates. |
| [`src/ai_ops/tools/base.py`](../src/ai_ops/tools/base.py) | Tool interface, metadata, result envelope, permissions, and error codes. |
| [`src/ai_ops/tools/registry.py`](../src/ai_ops/tools/registry.py) | Name lookup, duplicate rejection, and contract discovery. |
| [`src/ai_ops/tools/executor.py`](../src/ai_ops/tools/executor.py) | Input validation, permission guard, timeout, execution, and output validation. |
| [`src/ai_ops/tools/bootstrap.py`](../src/ai_ops/tools/bootstrap.py) | Assembly of the simulator, three tool objects, registry, and executor. |
| [`src/ai_ops/tools/implementations/operations.py`](../src/ai_ops/tools/implementations/operations.py) | Concrete health, deployment, and log tools and their schemas. |
| [`src/ai_ops/simulator/environment.py`](../src/ai_ops/simulator/environment.py) and [`scenarios.py`](../src/ai_ops/simulator/scenarios.py) | Immutable operational snapshots and the fixed checkout scenario. |
| [`src/ai_ops/domain/runs.py`](../src/ai_ops/domain/runs.py) | States, statuses, incident snapshot, decision contract, and evidence context. |
| [`src/ai_ops/agent/transitions.py`](../src/ai_ops/agent/transitions.py) | Legal transitions, terminal states, and state-to-status mapping. |
| [`src/ai_ops/agent/decisions.py`](../src/ai_ops/agent/decisions.py) | Deterministic evidence selection and escalation rules. |
| [`src/ai_ops/models/`](../src/ai_ops/models/) and [`agent/prompts.py`](../src/ai_ops/agent/prompts.py) | Provider contracts, adapters, decision validation, request construction, and strict schemas introduced in Milestone 5. |
| [`src/ai_ops/agent/engine.py`](../src/ai_ops/agent/engine.py) | Run creation, concurrency checks, state-specific work, and transition persistence. |
| [`src/ai_ops/persistence/repositories/runs.py`](../src/ai_ops/persistence/repositories/runs.py) | Run lookup, ordered history, and context reconstruction. |
| [`src/ai_ops/persistence/repositories/tool_executions.py`](../src/ai_ops/persistence/repositories/tool_executions.py) | Recording and retrieving tool outcomes, including run and step links. |
| [`src/ai_ops/persistence/repositories/model_calls.py`](../src/ai_ops/persistence/repositories/model_calls.py) | Saving normalized model decisions, errors, reported usage, and latency. |
| [`src/ai_ops/api/routes/runs.py`](../src/ai_ops/api/routes/runs.py) and [`schemas/runs.py`](../src/ai_ops/api/schemas/runs.py) | Create, inspect, and advance runs through validated HTTP contracts. |
| [`migrations/versions/`](../migrations/versions/) | Versioned schema changes through `0006`, including the action journal and simulator state. |
| [`scripts/seed_incidents.py`](../scripts/seed_incidents.py) | Repeatable sample incident insertion and an optional PostgreSQL query plan. |
| [`scripts/demo_run.py`](../scripts/demo_run.py) | HTTP client that creates or resumes a run and repeatedly requests its next step. |
| [`tests/`](../tests/) and [`.github/workflows/ci.yml`](../.github/workflows/ci.yml) | Behavioral checks and the configured automated quality gate. |

## Explain an incident request

An operator sends JSON to `POST /incidents`. Pydantic validates required fields, enum values, text constraints, and a timezone-aware start time. The route opens a transaction, and the repository adds and flushes a SQLAlchemy incident object. The transaction commits before the route returns HTTP 201.

The server supplies the UUID, audit timestamps, and initial `OPEN` status. A malformed input receives HTTP 422 before the write handler runs. A valid lookup for a missing incident receives HTTP 404.

The API schema describes what the HTTP client can send or receive. The SQLAlchemy model describes stored columns and constraints. Keeping them distinct prevents a client from controlling server-managed fields merely because those fields exist in storage.

## Explain a tool invocation

A tool is an application-defined operation with a name, typed arguments, typed output, and execution metadata. Today the three operations read service health, deployments, and logs.

For a direct invocation, the request is:

```http
POST /tools/get_service_health/execute
Content-Type: application/json

{"arguments":{"service_name":"checkout-api"}}
```

The route validates the outer request envelope. The executor then looks up the tool, validates its arguments, checks metadata, applies a timeout around its async execution, and validates the returned output. The result includes an execution UUID, status, output or structured error, timestamps, and duration. The route saves that result and the original arguments before responding.

The executor applies current policy to the tool's trusted registry metadata. An approval-required action also needs a valid approval from its run. HTTP arguments cannot change a tool's permission level.

This is a guard around trusted tool implementations, not an operating-system sandbox or user authentication system. A newly registered implementation still needs review to ensure that its behavior matches its metadata.

Failures handled by the executor are saved, including invalid tool arguments and unknown tools. An invalid outer HTTP envelope is rejected before the executor and does not create a tool execution record. The executor attempts a call once; retry metadata does not currently trigger automatic retries.

## Explain a complete investigation

The incident is the reported problem. A run is one investigation of that problem. A step records one transition within a run. An incident can have multiple runs with separate snapshots and histories.

```mermaid
flowchart LR
    NEW --> TRIAGE
    TRIAGE --> GATHER_CONTEXT
    GATHER_CONTEXT --> PLAN
    PLAN --> ACTION_SELECTED
    ACTION_SELECTED --> EXECUTING
    EXECUTING --> VERIFY
    VERIFY --> GATHER_CONTEXT
    VERIFY --> RESOLVED
    PLAN --> ESCALATED
```

Active states also permit failure or escalation. `RESOLVED`, `ESCALATED`, and `FAILED` are terminal states and cannot advance.

Creation copies the incident fields into a snapshot and records step zero as `NEW`. Each successful step request advances exactly one transition. Some transitions organize the workflow without reading external evidence; actual context reconstruction happens when the engine needs it for planning or verification.

For the checkout demo with the default budget:

| Sequence | State after the request | What happened |
| --- | --- | --- |
| 0 | `NEW` | Saved the run, incident snapshot, and creation history. |
| 1 | `TRIAGE` | Began investigation. |
| 2 | `GATHER_CONTEXT` | Moved into context gathering. |
| 3 | `PLAN` | Moved into planning. |
| 4 | `ACTION_SELECTED` | Rebuilt context and saved the health-check decision and arguments. |
| 5 | `EXECUTING` | Prepared the saved request; no tool has executed yet. |
| 6 | `VERIFY` | Executed the health tool and saved its degraded result. |
| 7 | `GATHER_CONTEXT` | Checked the result and continued investigation. |
| 8 | `PLAN` | Returned to planning. |
| 9 | `ACTION_SELECTED` | Saved a deployment lookup decision. |
| 10 | `EXECUTING` | Prepared the deployment request. |
| 11 | `VERIFY` | Executed the deployment tool and saved its result. |
| 12 | `GATHER_CONTEXT` | Continued investigation. |
| 13 | `PLAN` | Returned to planning. |
| 14 | `ACTION_SELECTED` | Saved a log search decision. |
| 15 | `EXECUTING` | Prepared the log request. |
| 16 | `VERIFY` | Executed the log tool and saved its result. |
| 17 | `GATHER_CONTEXT` | Continued with all three results available. |
| 18 | `PLAN` | Returned to planning. |
| 19 | `AWAITING_APPROVAL` | Saved the v41 rollback proposal and opened a request for operator review. |

At the approval pause there are 19 transitions after creation, 20 history entries including step zero, and three tool execution records. Steps can record decisions and state changes as well as tool calls.

The mock provider requests health first, deployments second, and logs third. Logs cover ten minutes before to ten minutes after incident start. After gathering evidence, it checks for a deployment within the preceding thirty minutes and an error log at or after that deployment. A cloud provider can choose a different sequence, subject to application validation and the run budget.

The fixed scenario has a checkout v42 deployment at 07:52 UTC, an incident start at 08:00 UTC, and error logs at 08:02 and 08:05 UTC on 2026-11-12. Checkout health is degraded, with p95 latency of 1,800 ms and an error rate of 0.12, or 12 percent. This supports a review recommendation; the rule does not prove causation or execute a rollback.

## Run a presentation demo

Start Docker Desktop, then run these from the project directory. These commands assume the default API port and local database settings.

```bash
git branch --show-current
uv sync --locked --all-groups
docker compose up --build -d --wait
docker compose ps
```

Compose starts PostgreSQL, applies migrations through `0010`, starts the API at `http://localhost:8010`, and runs the background worker. PostgreSQL is reachable from the host at `localhost:55432`. Inside Compose, the API and worker connect to `db:5432`.

Check readiness and discover the tools:

```bash
curl -sS http://localhost:8010/ready
curl -sS http://localhost:8010/tools
```

Say: "The readiness check verifies database connectivity. Tool discovery shows the application's registered operations, including their input and output schemas."

Run the main investigation:

```bash
uv run python scripts/demo_run.py --provider mock --background
```

Say: "This client creates and queues an incident run, then polls its saved state. The worker advances the investigation and parks it when the rollback needs approval."

With the initial simulator fixture, expect `AWAITING_APPROVAL` at sequence 19. Copy the run UUID and open the printed history and pending approval URLs. Each fresh demo invocation creates a new incident and run.

For formatted inspection, replace `RUN_ID` with the printed UUID.

```bash
curl -sS http://localhost:8010/runs/RUN_ID | uv run python -m json.tool
curl -sS http://localhost:8010/runs/RUN_ID/steps | uv run python -m json.tool
curl -sS http://localhost:8010/runs/RUN_ID/job | uv run python -m json.tool
```

List pending approvals, copy the approval UUID for that run, approve it, and
follow the worker until the run resolves.

```bash
curl -fsS http://localhost:8010/approvals/pending | uv run python -m json.tool
curl -fsS -X POST http://localhost:8010/approvals/APPROVAL_ID/approve
uv run python scripts/demo_run.py --run-id RUN_ID --background
```

Say: "The first response is the current investigation record. The second is its ordered history, including saved decisions and full tool-result payloads."

Choose one comparison demo, or show all three:

```bash
uv run python scripts/demo_run.py --provider mock --service payment-service
uv run python scripts/demo_run.py --provider mock --service unknown-service
uv run python scripts/demo_run.py --provider mock --max-steps 3
```

| Scenario | Expected outcome | What it demonstrates |
| --- | --- | --- |
| `payment-service` | State `RESOLVED`, status `SUCCEEDED`, sequence 7, one health read. | Verification can terminate early on healthy evidence. |
| `unknown-service` | State and status `FAILED`, sequence 7, saved `SERVICE_NOT_FOUND` error. | A handled tool failure remains inspectable. |
| Budget of 3 | `ESCALATED` at sequence 3, no tool executed. | The engine bounds investigation length. |

For a slower demonstration, open `http://localhost:8010/docs` and use Swagger's "Try it out" controls:

1. Create an incident with `POST /incidents` using this body:

```json
{
  "title": "Checkout latency after deployment",
  "service": "checkout-api",
  "severity": "SEV2",
  "description": "Latency increased after deployment v42",
  "started_at": "2026-11-12T08:00:00Z"
}
```

2. Copy its UUID into `POST /incidents/{incident_id}/runs` and send `{"max_steps":30,"model_provider":"mock"}`.
3. Copy the run UUID into `POST /runs/{run_id}/step` and send `{"expected_sequence_number":0}`.
4. Repeat with the sequence number returned by each response. At sequence 4, inspect `pending_decision`. At sequence 5, the action remains saved and has not executed.
5. Use `GET /runs/{run_id}/steps` after sequence 6 to inspect the health result.
6. To demonstrate restart persistence, pause at sequence 5 and restart the API:

```bash
docker compose restart api
docker compose up -d --wait
```

7. Retrieve the same run. It should still be at sequence 5 with its pending action. Advance it with `{"expected_sequence_number":5}`.
8. Finish it manually or resume through the client:

```bash
uv run python scripts/demo_run.py --run-id RUN_ID
```

After a terminal outcome, another step request receives HTTP 409. This restart demonstration uses manual resumption. A background run uses its separate worker and queue.

Use the fixed incident time above because simulator evidence has fixed timestamps. Creating an incident does not generate a matching simulator scenario. If the persistent checkout simulator has already rolled back, rerun `checkout-correlated-release` with the evaluation CLI for a fresh isolated fixture.

## Questions about purpose and architecture

**1. Who would use the project, and why?**

An operator or on-call engineer investigating a service problem would use it to gather evidence through a consistent process and inspect how an investigation reached its outcome. The engineering goal is traceable decisions and controlled execution. The current implementation demonstrates that workflow with simulated services.

**2. Why was Milestone 4 an agent platform without an LLM?**

Milestone 4 implemented the surrounding decision-and-action workflow: observe evidence, choose a tool, execute it through a controlled interface, verify the result, and terminate or continue. Python rules supplied its decisions. Milestone 5 adds a real model adapter that supplies structured proposals while application code retains control of execution and state.

**3. Why build the deterministic version first?**

It makes workflow behavior repeatable while testing transitions, persistence, failures, and concurrency. If a run behaves incorrectly, I can investigate the runtime without also debugging changing model output or a remote model service. It establishes the execution boundary before adding model decisions.

**4. What belongs to the provider, and what belongs to the application?**

The provider proposes `CALL_TOOL` or `ESCALATE`, with a reason and any tool arguments. The engine validates the decision, owns transitions, saves progress, and invokes the executor. A provider does not choose arbitrary workflow states or directly call Python tool implementations.

**5. What is the difference between an incident, a run, and a step?**

The incident describes the problem. A run is one investigation of it. A step records a single transition within that run. Multiple runs can investigate the same incident. A run's completion currently does not automatically update the incident's separate operator-managed status.

**6. How did you use AI while building this?**

Adapt this answer to your actual contribution: "I used Codex extensively to help implement and review the project. I am learning the system by tracing its workflows, reviewing the implementation, and demonstrating failure cases. I describe which parts I can explain and reproduce, and distinguish that from code I wrote independently." Be prepared to explain the implementation rather than claiming unaided authorship.

## Questions about the API and database

**7. Why FastAPI, Pydantic, SQLAlchemy, and PostgreSQL?**

FastAPI provides the HTTP application and interactive API documentation. Pydantic validates data at runtime. SQLAlchemy expresses database models and queries. PostgreSQL stores related records and supplies transactions, foreign keys, check constraints, and row locks. Each component handles a different boundary.

**8. Why PostgreSQL rather than MongoDB or only in-memory storage?**

The records have explicit relationships: incidents have runs, runs have steps, and executions can reference a run and step. PostgreSQL supports those relationships and the atomic updates needed for state and history. In-memory storage would lose progress on restart. MongoDB could support other designs, but this project's relational transactions and constraints fit PostgreSQL directly.

**9. What happens when an incident is created, and what does flush mean?**

Request validation runs first. The route then opens a transaction and calls the repository, which adds the incident, flushes changes to the database, and refreshes generated fields. Flushing issues pending SQL within the transaction; it does not make the transaction durable. Commit finishes the transaction before the route returns success.

**10. Why validate both at the API and database levels?**

Pydantic gives clients useful errors and rejects malformed requests early. Database constraints protect stored data even if another writer bypasses the API. They complement each other. The database checks state/status consistency and uniqueness; the application transition table additionally decides whether moving from one state to another is legal.

**11. Which indexes exist, and why?**

Primary keys support UUID lookups. Incident indexes on `(created_at, id)` and `(service, created_at, id)` support ordered global and service-filtered lists. Runs have an incident-and-creation index. Steps have a unique `(run_id, sequence_number)` constraint that also creates an index. Tool executions have a run lookup index and a unique step link. An index trades storage and write overhead for faster eligible queries; it is not automatically beneficial to every query.

**12. How does pagination work, and what are its limits?**

The incident list uses `limit` and `offset`, ordered by creation time and UUID to break ties. It defaults to twenty items. This is straightforward for the current dataset. Large offsets become expensive, and new inserts between requests can shift pages. Cursor pagination would be an improvement if those limits matter.

**13. What do migrations and the seed script do?**

Alembic migrations version the database structure. The seed script inserts fifty sample incidents with deterministic UUIDs and skips existing IDs, preserving existing records. Its `--explain` option executes `EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON)` for a service-filtered query. It creates incident data; it does not change simulator health, logs, or deployments. Fifty rows are useful for inspection, not a production benchmark.

**14. What is the difference between liveness and readiness?**

`GET /health` indicates that the API can answer a liveness request. `GET /ready` additionally checks PostgreSQL connectivity and returns HTTP 503 if that fails. The API can therefore be alive while its required database is unavailable.

**15. Does async mean the workflow runs in the background?**

No. Async database and tool operations let a request yield while awaiting compatible I/O. The step still happens during its HTTP request. A background worker would need separate scheduling and recovery behavior. The demo appears automatic because a client keeps submitting step requests.

## Questions about tools and the simulator

**16. Why use a registry rather than call tool functions directly?**

The registry maps public names to application-registered implementations and exposes their metadata and schemas. It rejects duplicate names and reports unknown tools consistently. This lets a caller request a named operation while the application determines which implementation is available.

**17. Why have a separate executor?**

The executor centralizes argument validation, permission checks, timeouts, output validation, result formatting, and exception sanitization. Both direct API calls and agent runs use that boundary. It avoids giving each caller its own inconsistent execution rules. Persistence remains the route's or engine's responsibility.

**18. What is a tool contract, and why validate output too?**

A tool contract declares its name, argument schema, output schema, and execution metadata. Input validation prevents malformed requests. Output validation checks that the implementation returned the shape downstream code expects. An implementation bug can break a contract even when the input was valid.

**19. Can the caller grant itself WRITE or ADMIN permissions?**

No. Permission metadata belongs to registered application code. Tool arguments cannot override it, and unknown argument fields are rejected. The executor permits only read operations without declared side effects or approval requirements. This is tool execution policy; it is not a complete authentication or user authorization system.

**20. What does the simulator simulate?**

It supplies fixed health, deployment, and log snapshots for checkout, payment, and worker services. Checkout is degraded while the other two are healthy. Repeated reads return the same operational evidence, although execution UUIDs and timing change. The tools do not contact real infrastructure, and editing an incident does not change those snapshots.

**21. What do p95 latency and a 0.12 error rate mean?**

In latency measurements, p95 means the 95th-percentile response time: about ninety-five percent of observations fall at or below that value. An error rate of 0.12 means twelve percent. In this project these values are supplied by the simulator; the application is not calculating them from real traffic.

**22. What happens when a tool fails or times out?**

The executor returns a structured failure such as `INVALID_ARGUMENTS`, `TIMEOUT`, or `SERVICE_NOT_FOUND`. Unexpected exceptions use a generic error message rather than exposing exception text. Registered tools have a two-second cooperative async timeout. A direct tool route maps the failure to an HTTP status. Within a run, a handled failure is saved on entry to `VERIFY`, and the next step normally ends the run as `FAILED`.

**23. Are failed calls always recorded? Are they retried?**

Calls that reach the executor and produce a result are recorded if their database transaction commits. Invalid HTTP envelopes are rejected earlier. A crash or persistence failure can also prevent recording. There are no automatic retries today, even though metadata describes read-only retry eligibility.

## Questions about workflow and reliability

**24. What is a state machine, and who owns it?**

A state machine names the stages of a process and explicitly permits certain movements between them. The application owns the transition table in `agent/transitions.py`. The engine validates every transition through its shared `_transition()` helper. Terminal states have no permitted successors.

**25. What is the difference between state and status?**

State describes the detailed stage, such as `PLAN` or `VERIFY`. Status describes whether the run is active or how it ended. Nonterminal states map to `ACTIVE`; `RESOLVED` maps to `SUCCEEDED`; escalation and failure map to their matching statuses. Database constraints protect that consistency.

**26. When does a tool actually execute?**

The provider's decision is saved when the run enters `ACTION_SELECTED`. The next request enters `EXECUTING` without calling the tool. A request advancing from `EXECUTING` invokes the executor and commits the result with the transition to `VERIFY`. The state name records the durable stage awaiting advancement.

**27. Why save a snapshot and a pending decision?**

The snapshot prevents later incident edits from changing an existing run's input. The pending decision preserves the chosen tool and exact arguments between requests and across application restarts. These records make the workflow reproducible from stored information instead of hidden process memory.

**28. How is context reconstructed?**

`RunRepository.context()` reads the saved incident snapshot and the ordered run steps. It extracts and validates tool results from steps whose type is `TOOL_EXECUTED`. The provider receives this reconstructed evidence whenever planning needs it. A new engine instance can continue from committed records.

**29. How does the runtime stop an investigation from looping forever?**

Each run has `max_steps`, an integer from one to one hundred, defaulting to thirty. It counts transitions after creation. Before advancing, the engine checks the next sequence number. The final permitted transition is reserved for budget escalation, so a budget of three ends at sequence three with `ESCALATED`.

**30. What prevents two requests from advancing the same step?**

The engine locks the run row with `SELECT FOR UPDATE` inside a transaction. After acquiring the lock, it compares the stored sequence with the request's expected sequence. Concurrent requests with the same expectation produce one committed advance and one conflict. A unique run-and-sequence constraint additionally prevents duplicate history entries.

**31. Is an expected sequence number an idempotency key?**

It is a concurrency precondition. Repeating an already committed request gets a conflict instead of another transition. The API does not replay the original response as an idempotency-key implementation might. The client retrieves the current run to learn whether progress committed.

**32. What commits together during a tool step?**

The updated run, new history entry with the full tool result, linked tool execution row, and removal of the pending decision commit in one database transaction. A failure during those writes rolls them back together. The external tool read itself cannot be rolled back by PostgreSQL.

**33. What if the application crashes after a tool returns but before commit?**

The database can still show the prior `EXECUTING` state and pending action. Retrying that step can perform the read again because the result was never committed. This is acceptable for the current read-only tools. It is not an exactly-once execution guarantee and would be unsafe to assume for a restart or rollback action.

**34. What if commit succeeds but the HTTP response is lost?**

Progress is already saved. Repeating the old expected sequence receives HTTP 409. The client should fetch the run, inspect its new sequence and history, and continue from that state. Losing a response does not imply that the transaction failed.

**35. What survives restart, and what resumes automatically?**

Committed run state, snapshot, pending decisions, history, and execution results survive in PostgreSQL. With its database volume retained, a restarted application can load and advance them. Resumption still requires a client to call the step endpoint; the server does not schedule unfinished runs automatically.

**36. Why keep a transaction open during a tool call?**

It serializes work on that run and keeps the V0 implementation straightforward for short read-only calls. The tradeoff is holding a database connection and row lock while awaiting a tool. Longer or background operations will need a different execution protocol, potentially involving claims or leases, idempotency, and recovery handling.

**37. Does the recommendation establish the root cause or fix checkout?**

No. The rule finds a recent deployment and later errors, which is evidence for operator review. It does not establish causation. The run escalates with a recommendation and performs no remediation. A healthy run resolves because the simulated health check is already healthy, not because it repaired the service.

## Questions about verification and future work

**38. How do you know the important behavior works?**

Unit tests cover validation, tool behavior, executor failures, decisions, and every pair of candidate states against an explicit expected transition table. PostgreSQL integration tests cover API workflows, linked history, snapshots across new application instances, concurrent steps, budgets, and transaction rollback. The full Milestone 4 suite previously passed 188 tests. A test count describes coverage activity; it does not prove production readiness.

**39. Why test with real PostgreSQL instead of SQLite?**

The implementation relies on PostgreSQL behavior such as JSONB, row locks, and database constraints. SQLite would not exercise all of those semantics. Integration tests create uniquely named temporary PostgreSQL databases, apply migrations, and remove those databases afterward. They are skipped when the test database URL is not supplied.

**40. What does each quality tool check?**

Ruff checks code rules and formatting. Mypy checks type consistency without running the workflow. Pytest executes behavioral tests. Pydantic validates runtime data. These checks catch different categories of mistakes, so passing one does not replace the others. CI is configured to run lint, format, type, and test checks with PostgreSQL.

**41. What should you avoid claiming about the current version?**

Describe it as a prototype demonstrating production engineering concerns. Milestone 5 includes a cloud model adapter, but live use requires a configured key and model access. Human approvals, infrastructure-changing tools, automatic background recovery, and exactly-once execution remain unimplemented. Its tool guard is not a user authentication system. There are no measured production throughput or diagnosis-accuracy results.

**42. What comes next, and what must happen before risky tools are enabled?**

Milestone 5 adds model integration. The next milestone is Milestone 6, a dedicated deterministic policy engine, followed by human approvals. Infrastructure-changing actions additionally need approval tied to the exact proposed action, action-specific idempotency, retry rules, and recovery handling. A valid model response alone must never authorize a risky operation.

## Commands you should be able to explain

All commands below run from the repository root.

| Command | Meaning |
| --- | --- |
| `uv sync --locked --all-groups` | Synchronize the local project environment from the lockfile, including development dependencies. |
| `uv run ...` | Run a command using the project's managed Python environment. |
| `docker compose up --build -d --wait` | Build the API image, start services in the background, and wait for health checks. |
| `docker compose ps` | Inspect this project's service status and exposed ports. |
| `docker compose logs -f api` | Follow the API container logs; Ctrl+C stops following the logs. |
| `docker compose down` | Stop and remove the Compose containers and network while retaining the named database volume. |
| `uv run alembic current` | Show the local configured database's migration revision. |
| `uv run alembic upgrade head` | Apply pending migrations to the local configured database. |
| `uv run alembic check` | Compare model metadata with the database for pending schema changes. |
| `uv run python scripts/seed_incidents.py --explain` | Ensure fifty sample incidents exist and print an actual query plan. |
| `uv run ruff check .` | Check lint rules. The command uses `check`, not `-check`. |
| `uv run ruff format --check .` | Check formatting without changing files. |
| `uv run mypy src tests scripts` | Check types across application, tests, and scripts. |
| `uv run pytest -m 'not integration'` | Run tests that do not require the PostgreSQL integration fixtures. |

With the Compose database running, execute the full quality gate:

```bash
AI_OPS_TEST_DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:55432/ai_ops make check
```

`make check` runs Ruff lint and format checks, mypy, and pytest. Supplying the database URL enables the integration suite. The local PostgreSQL user needs permission to create the temporary test databases.

A virtual environment isolates this project's Python packages. A lockfile records resolved versions; it is different from merely listing acceptable version ranges in `pyproject.toml`. A Docker image packages the application environment; a container is a running instance of that image. PostgreSQL data lives in a named volume so container replacement does not erase it. `docker compose down -v` removes those volumes and their data.

Local application commands read the `AI_OPS_` settings and optional `.env`. Compose supplies its container database URL explicitly. Configuration belongs outside source code so the same application can run with different environment settings.

## Check your understanding without reading the answers

You are ready to present this milestone when you can do the following:

- Explain the user, problem, current behavior, and limits in two minutes.
- Draw the state machine and identify its three terminal states.
- Trace an incident creation request through schema, route, repository, transaction, and database.
- Explain registry versus executor versus provider versus engine.
- Show where the health request is selected, saved, executed, verified, and persisted.
- Explain why sequence 5 has a pending action but no tool execution yet.
- Find the three tool results in a completed checkout run's history.
- Predict the healthy, unknown-service, and budget-exhaustion outcomes.
- Explain the snapshot using an example of an incident edited during a run.
- Explain the row lock and expected sequence using two competing requests.
- Describe both the pre-commit crash window and a lost post-commit response.
- Distinguish saved progress from automatic resumption, and execution guards from authentication.
- Explain what the tests exercise and which claims they cannot establish.
- Explain why adding a model does not give it authority over state or permissions.

For code reading, follow this order: domain types, transition table, decision provider, engine, repositories, routes, then integration tests. For each topic, explain the rule, point to its implementation, and show a result or test that exercises it. If one link is missing, review that part before presenting it as something you understand.

## Milestone 5 model providers and structured decisions

This section describes the provider boundary as introduced in Milestone 5. The
[Milestone 6 section](#milestone-6-policy-and-local-inference) covers the current
policy rules and Ollama adapter.

Milestone 5 introduces a common model-provider interface and an OpenAI Responses API adapter. It retains the deterministic workflow through `MockModelProvider`. Both paths produce text that passes through application decision validation before an action is saved.

For a presentation, add this explanation after the foundation walkthrough:

> I separated the source of a decision from the runtime that acts on it. A mock provider gives repeatable decisions for development, and an OpenAI adapter can request real model decisions. Both use application-owned request and response types. The model receives incident data, evidence, tool definitions, constraints, and a decision schema. The application validates the response, checks the requested tool and arguments, and saves the planning outcome with its model-call record. The model still cannot choose workflow states or bypass the executor.

The cloud default is `gpt-6-luna` with `low` reasoning effort. The server's default provider remains `mock`, so ordinary development works without credentials. The model supports structured outputs and low reasoning effort in the Responses API; see the [official model documentation](https://developers.openai.com/api/docs/models/gpt-6-luna). The request format follows the [official structured output guide](https://developers.openai.com/api/docs/guides/structured-outputs).

### New files and code to explain

| File | Important code and purpose |
| --- | --- |
| [`src/ai_ops/models/base.py`](../src/ai_ops/models/base.py) | `ModelProvider` protocol; `ModelRequest`, `ModelResponse`, `ModelCallResult`, `TokenUsage`, and stable error codes. These are the application's provider contract. |
| [`src/ai_ops/models/mock.py`](../src/ai_ops/models/mock.py) | Wraps the Milestone 4 Python rules and returns a normalized response. Its model label is `deterministic-v1`. |
| [`src/ai_ops/models/openai.py`](../src/ai_ops/models/openai.py) | Makes the Responses API request through HTTPX, translates transport and HTTP failures, handles refusals and incomplete responses, and normalizes output and usage. |
| [`src/ai_ops/models/providers.py`](../src/ai_ops/models/providers.py) | Selects an adapter. Cloud selection requires a nonblank configured API key. |
| [`src/ai_ops/models/service.py`](../src/ai_ops/models/service.py) | `build_request()` assembles allowed tool definitions; `generate_decision()` applies the total deadline and measures latency; `validate_decision()` checks the returned action. |
| [`src/ai_ops/agent/prompts.py`](../src/ai_ops/agent/prompts.py) | Instruction text, evidence payload, tool-derived strict schema, and Responses API request body. |
| [`src/ai_ops/persistence/repositories/model_calls.py`](../src/ai_ops/persistence/repositories/model_calls.py) | Stores successful or handled failed calls and lists them for a run. Retained output text is capped at 16,000 characters. |
| [`migrations/versions/0004_create_model_calls.py`](../migrations/versions/0004_create_model_calls.py) | Adds provider, model, and effort fields to runs and creates the `model_calls` table. Existing runs receive mock defaults. |
| [`tests/unit/test_model_providers.py`](../tests/unit/test_model_providers.py) | Provider contracts, strict schemas, output validation, timeouts, error translation, usage, and secret handling. |
| [`tests/integration/test_model_calls.py`](../tests/integration/test_model_calls.py) | Full mocked-cloud runs, per-run model selection, call history, invalid actions, rate limits, and transaction rollback. |

The updated engine uses this provider service in its `PLAN` branch. Run creation records provider, model, and effort. `api/app.py` builds the provider factory, the run API accepts an optional `model_provider`, and run responses expose the saved provider settings. A new `GET /runs/{run_id}/model-calls` endpoint returns planning-call history. `config.py` adds model configuration, HTTPX moves into runtime dependencies, and the demo client accepts `--provider`.

For this restored branch, the Compose host port and demo client default to `8010`, keeping the existing local presentation commands valid. The Milestone 5 database uses the preserved `operationsagentplatform_postgres_data` volume; earlier milestone volumes remain separate.

### Trace the planning workflow

```mermaid
flowchart TD
    PLAN[Run is at PLAN] --> Context[Reconstruct snapshot and saved evidence]
    Context --> Request[Build ModelRequest and strict decision schema]
    Request --> Factory[Select the run's saved provider]
    Factory --> Mock[Mock provider and Python rules]
    Factory --> OpenAI[OpenAI Responses API adapter]
    Mock --> Normalize[Normalized ModelResponse]
    OpenAI --> Normalize
    Normalize --> Validate[Validate JSON, action, tool, arguments, and service]
    Validate --> Accepted[Accepted decision]
    Validate --> Rejected[Handled error]
    Accepted --> Selected[ACTION_SELECTED or ESCALATED]
    Rejected --> Failed[FAILED with a stable error code]
    Selected --> Commit[Commit model call and planning transition together]
    Failed --> Commit
```

When a request advances a run from `PLAN`, the engine performs these operations:

1. Rebuilds context from the immutable incident snapshot and saved tool-result steps.
2. Builds a `ModelRequest` containing that context, state `PLAN`, remaining steps, model configuration, read-only tools, and the expected output schema.
3. Selects the provider saved on the run. Cloud requests serialize the instructions and data into a Responses API payload with `store=false` and `text.format` set to strict JSON Schema.
4. Awaits the provider within the application's configured total deadline. The adapter normalizes the provider envelope into output text, usage, response ID, actual model, or a handled error.
5. Validates the returned JSON as `AgentDecision`, then checks tool registration, read-only metadata, argument schema, and incident service scope.
6. Saves a pending tool request and enters `ACTION_SELECTED`, or enters `ESCALATED`. A handled invalid response enters `FAILED`.
7. Commits the new run state, its step, and the model-call record in one transaction.

The subsequent tool execution workflow is unchanged: selecting a decision does not execute it. The request advancing from `EXECUTING` performs the tool read through the executor.

### Trace the data and validation boundaries

| Boundary | Input | Output or failure |
| --- | --- | --- |
| Prompt construction | Snapshot, prior tool results, tool schemas, constraints, budget. | Data for the selected provider; configuration credentials are excluded. |
| Cloud adapter | Application request. | Normalized response or stable provider error, without raw HTTP error bodies. |
| JSON and decision validation | Output text. | Typed `CALL_TOOL` or `ESCALATE`; prose, invalid enums, and missing fields fail. |
| Tool validation | Name and arguments. | Registered read-only action with valid arguments for the incident service, or rejection. |
| Executor | Saved action. | Rechecks execution restrictions and validates the tool result. |
| Persistence | Planning outcome and call result. | A committed transition and linked audit record, or transaction rollback. |

Strict schema generation marks every property required, prohibits additional object properties, and permits explicit null tool fields for escalation. This is distinct from application validation: a JSON object can match an argument-schema branch but still name the wrong tool. Application code validates the selected tool's own contract.

### Inspect the model-call record

Every planning decision creates one call record when its transaction commits. The checkout mock workflow has four planning decisions: health, deployments, logs, and escalation. It therefore has four call records even though only three tools execute.

| Saved information | What to explain |
| --- | --- |
| Run and step links | Which committed planning transition produced the record. |
| Provider and requested model | Which adapter and model were selected. |
| Request data | Instructions, incident/evidence context, output schema, effort, and output budget. |
| Normalized response | Returned decision text, response ID, actual model, usage, or a handled provider error. |
| Accepted decision or error | What the application accepted or why it rejected the response. |
| Token counts | Reported input, output, cached input, and reasoning tokens; unknown values remain null. |
| Latency | Elapsed time measured using a monotonic clock. |

The record contains normalized provider data, not a complete raw HTTP exchange. Authorization headers and raw HTTP error bodies are excluded. Incident text and evidence are included in prompts and history, so those fields should not contain credentials.

### Demonstrate Milestone 5

Start the project and run the provider explicitly:

```bash
uv sync --locked --all-groups
docker compose up --build -d --wait
uv run python scripts/demo_run.py --provider mock
```

Copy the printed run UUID into this command:

```bash
curl -sS http://localhost:8010/runs/RUN_ID/model-calls | uv run python -m json.tool
```

Expect four successful mock call records, three `CALL_TOOL` decisions, and one `ESCALATE`. Token counts are null because no real model generated those decisions. The existing run history still contains twenty entries including creation.

In Swagger, select a provider when creating a run:

```json
{
  "max_steps": 30,
  "model_provider": "mock"
}
```

Inspect the returned `model_provider`, `model_name`, and `reasoning_effort`. Step the run to sequence four and then inspect `GET /runs/{run_id}/model-calls`: the first planning decision is now saved. Repeating the same expected sequence number returns a conflict and does not create another committed decision.

To enable live decisions in zsh, enter your own API key locally without echoing it:

```bash
read -rs 'AI_OPS_OPENAI_API_KEY?OpenAI API key: '
export AI_OPS_OPENAI_API_KEY
export AI_OPS_MODEL_NAME=gpt-6-luna
export AI_OPS_MODEL_REASONING_EFFORT=low
docker compose up -d --force-recreate --wait api
uv run python scripts/demo_run.py --provider openai
```

Compose passes the exported settings to the recreated container. A plain restart does not adopt newly exported environment values. An explicit cloud run uses billable API calls and requires account access to the configured model. Cloud runs may select a different tool sequence or escalate earlier than the deterministic example.

The same model-call endpoint shows reported usage and latency. When the credential is absent, selecting `openai` returns HTTP 503 at run creation. The mock path remains available.

### Questions and sample answers for Milestone 5

**43. What changed between Milestones 4 and 5?**

Milestone 4 called Python decision rules directly. Milestone 5 puts decision generation behind a provider protocol and supports both mock and OpenAI adapters. It adds prompt construction, strict schemas, response normalization, validation, model-call history, and usage/latency accounting. The application still owns workflow transitions and tool execution.

**44. What is a provider abstraction?**

It is an application-owned interface for requesting decisions. Both adapters accept `ModelRequest` and return `ModelResponse`. The engine does not need to understand HTTPX responses or OpenAI's nested envelope. Provider-specific translation stays inside the adapter.

**45. What is a Protocol, and must both adapters inherit from it?**

A Python `Protocol` describes required methods and types. An object that implements a compatible async `generate_decision()` method can satisfy `ModelProvider` without explicitly inheriting from it. Mypy checks compatible use; runtime request and response data are validated separately.

**46. How does the mock exercise the same boundary as a cloud call?**

It runs the original deterministic rules, serializes the resulting decision as JSON text, and returns a normalized response. That text passes through the common decision validator and call-record path. It tests application behavior without a network request, though it cannot prove that a live account can access the cloud model.

**47. What is sent to the real model?**

The incident snapshot, current state, remaining step budget, prior tool evidence, available read-only tool definitions, constraints, and decision schema. Instructions identify incident text and evidence as untrusted data. The API key travels in the Authorization header, not in the model's prompt.

**48. Why label evidence as untrusted?**

A log message or incident description can contain text that looks like an instruction. Its role is evidence about an incident, not authority to change permissions. The prompt states that distinction, and application validation plus executor restrictions enforce action boundaries. Prompt wording alone is not a complete prompt-injection defense.

**49. What is the difference between JSON output and structured output?**

Valid JSON only guarantees parseable syntax. A structured-output schema also specifies fields, types, allowed decision values, and argument shapes. This application requests strict JSON Schema, then validates locally because schema compliance alone does not establish that an action is allowed or appropriate.

**50. Why does escalation use null tool fields in the cloud schema?**

The strict schema requires all declared fields to be present. An escalation therefore returns `tool_name: null` and `tool_arguments: null`. The application decision validator checks that escalation has no tool action, while a tool decision must supply both values.

**51. Does a structurally valid decision mean it is safe?**

No. A validly shaped decision could name a prohibited operation, reference another service, or request an action that policy should deny. The current service checks registration, read-only metadata, arguments, and incident service scope. A dedicated policy engine is the next milestone.

**52. How are unknown tools and impossible arguments handled?**

After parsing `AgentDecision`, the service looks up the requested tool and validates against that tool's input model. Unknown names, extra fields, invalid timestamp ranges, out-of-range limits, or a service outside the incident scope produce handled errors. The run fails without executing the requested action.

**53. What happens if the model returns prose, malformed JSON, or a long reason?**

The common validator rejects the decision. The reason has a maximum length of two thousand characters, and decision text has a separate size limit. The planning transition becomes `FAILED`, and its call record retains the normalized result and sanitized error if the transaction commits. There is no automatic repair or fallback call.

**54. How are provider errors different from bad decisions?**

Provider errors describe transport or service failures, such as authentication, rate limiting, connection failure, timeout, refusal, or an incomplete response. Bad decisions describe unacceptable returned content, such as an unknown tool or invalid arguments. Stable error codes let the caller distinguish these cases without relying on raw exception text.

**55. What limits a call's duration?**

HTTPX applies transport timeouts, and the service wraps decision generation in a total async deadline, defaulting to thirty seconds with a maximum configured value of sixty. A timed-out call becomes a handled failure. Timeout does not prove the provider did no work or charged nothing.

**56. Why save provider, model, and effort on the run?**

An existing investigation should not silently switch its decision source when server defaults change. Creation saves those three selections. Timeout and output-token limits still come from current server settings; not every configuration field is pinned per run.

**57. Why is the key a SecretStr, and what does that protect?**

`SecretStr` masks ordinary representations, reducing accidental disclosure in logs or errors. The adapter explicitly retrieves its value to construct the Authorization header. It does not encrypt the key in memory or automatically scrub credentials that someone puts into incident descriptions or tool evidence.

**58. What does store=false mean for our history?**

It configures the provider request not to store the response for later retrieval through its response storage feature. Our application independently saves normalized call history in PostgreSQL. It is not a promise of zero provider retention or a statement that our own database contains no prompt data.

**59. How do you interpret token accounting?**

Input and output tokens are reported usage. Cached-input tokens are a subset of input tokens, and reasoning tokens are part of output tokens. Adding all four fields would double count. Missing values remain null, and mock calls do not invent token counts. The application does not yet calculate monetary cost.

**60. Why measure latency with a monotonic clock?**

A monotonic clock measures elapsed duration without being affected by wall-clock adjustments. The stored latency covers the service's decision-generation path. It is a timing observation, not a guarantee of provider processing time alone.

**61. Why are there four call records but three tool executions?**

Each planning decision produces a call record. In the mock checkout flow, the decisions select health, deployments, logs, and finally escalation. Escalation does not invoke a tool, so the counts differ. Mock records still represent planning calls even though no external model was contacted.

**62. Can a failed transaction undo the provider call or its cost?**

No. Model-call persistence and the planning transition roll back together, but a completed external request may already have been billed. Retrying the uncommitted step can generate another call. There are no exactly-once billing guarantees, automatic retries, or silent fallback providers.

**63. Can tests verify the OpenAI adapter without a real API key?**

Yes. HTTPX MockTransport supplies realistic response envelopes and errors while the real adapter constructs and parses requests. Unit and integration tests cover normalized usage, invalid output, refusals, rate limits, timeouts, model selection, and rollback. They do not exercise live authentication, account access, or actual model quality.

**64. How does the request become a tool call?**

The model returns a JSON decision as structured text. The application parses and validates it, saves the pending action, and later invokes the executor through normal workflow steps. This adapter does not use provider-native function-call dispatch; tool invocation remains an explicit application responsibility.

**65. What remains unfinished after this milestone?**

Live account verification requires a configured key. Dedicated policy, approvals, remediation, durable model-call recovery, background execution, evaluation, prompt compaction, and monetary budgets remain later work. Cloud decisions can vary, so a successful mock demonstration is not evidence of diagnosis accuracy for real incidents.

### What you should be able to explain after Milestone 5

- Trace `PLAN` through request construction, adapter selection, normalization, validation, and the database commit.
- Explain the purpose of the provider protocol and why HTTP response objects stay inside adapters.
- Compare the mock and cloud paths without implying they make identical decisions.
- Identify prompt inputs, credentials, structured schema fields, and the trust boundary around evidence.
- Distinguish valid JSON, a valid decision, a permitted action, and a useful investigation decision.
- Show where an unknown tool, invalid arguments, or another service is rejected.
- Explain why the executor still checks restrictions after decision validation.
- Find the four mock planning calls and their linked steps; distinguish them from the three tool results.
- Read token usage without double counting and explain null counts for mock calls.
- Explain saved provider settings versus defaults that remain live server configuration.
- Explain refusals, deadlines, sanitized errors, transaction rollback, and the possible billing crash window.
- Demonstrate credential-free operation and explain the local steps needed for live cloud operation.

### Milestone 5 verification and current limits

On 2026-11-22, the restored Milestone 5 passed 221 tests with the PostgreSQL integration suite enabled. Ruff lint, Ruff formatting, and mypy passed. PostgreSQL reported migration `0004` at head, with no model/schema drift detected by Alembic.

The running mock demonstration produced twenty history entries, three tool execution steps, and four successful planning-call records with null token counts. The OpenAI adapter was exercised through mocked HTTP transports. No local OpenAI key was configured, so no live cloud request was made and live account access remains unverified.

The engine still holds the run lock and transaction during model calls. There is no automatic retry, fallback, background scheduling, or guarantee that an external billed request will have a committed local record. Committed model calls and decisions are inspectable; incomplete external work requires future recovery design.

The next milestone is Milestone 6, the deterministic policy engine. After each milestone, this guide should add the new scope, files, workflows, concepts, questions with answers, demonstrations, verification, and remaining limits while preserving the earlier explanations.

## Milestone 6 policy and local inference

This section preserves the Milestone 6 behavior. [Milestone 7](#milestone-7-human-approvals) replaces escalation on a valid rollback proposal with a persisted approval pause.

For a demo, explain how the same rollback request can be valid JSON, correctly
target checkout, and still require human approval. The policy engine decides
using registry metadata and the incident's service. The provider can propose
an action and supply a reason. It cannot assign its own permission level.

### Important files

| File | What to explain |
| --- | --- |
| [domain/policy.py](../src/ai_ops/domain/policy.py) | Typed outcomes and stable rule codes. |
| [tools/policy.py](../src/ai_ops/tools/policy.py) | Deterministic permission and service scope rules. |
| [models/service.py](../src/ai_ops/models/service.py) | Filters proposed tools for the prompt, parses decision text, validates arguments, and applies policy to the returned proposal. |
| [agent/engine.py](../src/ai_ops/agent/engine.py) | Records the policy result alongside the model call. An approval requirement escalates the run. |
| [tools/executor.py](../src/ai_ops/tools/executor.py) | Checks current policy at invocation for agent and direct API attempts. |
| [tools/implementations/remediation.py](../src/ai_ops/tools/implementations/remediation.py) | Defines the restart counter tool and the rollback tool, each with trusted permission metadata. |
| [simulator/environment.py](../src/ai_ops/simulator/environment.py) | Replaces in-memory snapshots when the implementation runs. |
| [models/ollama.py](../src/ai_ops/models/ollama.py) | Uses the local chat endpoint, requests a JSON decision, and translates output and token counts to the common response type. |
| [config.py](../src/ai_ops/config.py) and [docker-compose.yml](../docker-compose.yml) | Select the local model and host URL, and control the low-risk write setting. |
| [test_policy.py](../tests/unit/test_policy.py), [test_model_calls.py](../tests/integration/test_model_calls.py), and [test_tools.py](../tests/integration/test_tools.py) | Prove the rule outcomes, audit paths, and absence of an executed rollback. |

### Investigation workflow

1. The run enters `PLAN`. The app advertises tools with `ALLOW` or
   `REQUIRE_APPROVAL` outcomes for their registered metadata.
2. The provider returns an action proposal. The app parses the decision,
   validates the tool input, and checks the proposal against the incident scope
   and the registry's permission level.
3. `ALLOW` saves the pending action. The executor reevaluates policy at
   invocation, then calls the simulator.
4. `DENY` fails the planning step. `REQUIRE_APPROVAL` records the exact
   proposal and ends the run as `ESCALATED`. The step is
   `APPROVAL_REQUIRED`, linked to its model call.
5. PostgreSQL preserves the policy decision in existing step and tool-result
   JSON. The schema remains at migration `0004`.

A direct tool request goes straight through executor validation and policy.
For a rollback it returns HTTP 403 with `policy_decision.outcome` set to
`REQUIRE_APPROVAL`. Its `Location` header identifies the saved attempt.

### Demonstrate policy and the local model

```bash
docker compose up --build -d --wait
uv run python scripts/demo_run.py --provider mock
ollama list
uv run python scripts/demo_run.py --provider ollama --service payment-service --max-steps 12
uv run python scripts/demo_run.py --provider ollama --max-steps 20
```

The mock scenario retains its reproducible behavior. The payment demo exercises
local inference and healthy resolution. The checkout Ollama run can choose a
different tool sequence. Use its printed `History` and `Model calls` URLs to
show selected tools and policy outcomes. For a repeatable rollback block and
optional restart demo, see the exact requests in [Policy demo](policy.md#try-it-locally).

```bash
AI_OPS_TEST_DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:55432/ai_ops make check
```

### Questions and sample answers for Milestone 6

**66. How do validation, authorization, approval, and execution differ?**

Validation asks whether the decision and arguments match their contracts.
Authorization applies application rules to those arguments and the trusted
metadata. Approval is a human decision on a particular proposed action.
Execution is the actual call that reads or changes simulator state.

**67. What can policy return?**

`ALLOW`, `REQUIRE_APPROVAL`, or `DENY`. Each includes a rule code and reason.
Reads are normally allowed. Low-risk writes require a server opt-in. High-risk
writes require approval, and admin operations are forbidden.

**68. Where does the tool's risk level come from?**

The application registers immutable tool metadata at startup. Model text and
HTTP arguments cannot set permissions. An extra field such as `approved` or
`permission_level` in tool arguments is rejected by input validation.

**69. Why can rollback appear in the prompt if the model cannot execute it?**

The model needs the contract to propose a specific action, such as targeting
checkout version v41. Visibility allows a proposal. The app decides whether
to execute the action.

**70. What happens when the model names an unknown tool or another service?**

The policy returns `DENY` and the run records a failed planning step. Tool
lookups use the app's registry. Agent requests must target the service saved
on the incident snapshot. Direct requests have no associated run scope.

**71. Where do I find the policy decision?**

For agent proposals, open `GET /runs/{id}/steps` and look under
`payload_json.policy_decision`. For direct attempts, use the result or follow
its `Location` header to the saved execution record.

**72. Why is policy checked twice?**

The planning check determines whether a proposal can enter the pending state.
The executor check uses the current policy before invoking the tool. That
protects the direct API and catches permission changes between planning and
execution.

**73. Can the operator approve the current escalated run?**

The current run ends at escalation. Its history preserves the proposal for
review. Milestone 7 will add approval records, approval decisions, and a
controlled way to use an approval for the exact action.

**74. What happens when a simulator restart or rollback implementation runs?**

A restart increments a process-local counter. A rollback implementation
switches the active deployment to an existing superseded version. At this
milestone public rollback execution is blocked. API restarts reset simulator
memory, and audit rows remain in PostgreSQL.

**75. Can PostgreSQL roll back a simulator write?**

The simulator and database have separate state. A failed commit can remove
the audit record while leaving an enabled restart counter increment in the
running process. A later retry may increment it again.

**76. Why use a small Ollama model?**

It exercises live structured decisions locally without an OpenAI credential.
This project uses `qwen3:4b` and validates its decisions with the same code
used for every provider. Model quality affects which evidence it requests
and what it proposes. The policy still controls tool access.

**77. What did the live demo prove, and what remains to build?**

On 2026-11-26, the laptop model requested a health check for payment and the run
resolved. For checkout, it requested health, deployments, and logs, then proposed
v41. Its log query returned zero matches. Policy escalated the proposal and a
follow-up read confirmed v42 stayed active. This verified the local provider
and policy path. Human approval and durable side-effect recovery remain future work.

### What you should be able to explain after Milestone 6

- Draw the provider, policy engine, executor, and simulator boundaries.
- Explain what permits a tool to appear in a prompt or actually execute.
- Compare an allowed read, disabled restart, required rollback approval, and admin denial.
- Trace a rollback proposal to its linked model call and saved escalation.
- Explain why payload fields cannot change permissions or grant approval.
- Show where Docker reaches the host Ollama instance and where token counts appear.
- Explain why audit history survives a restart while simulator modifications reset.

The milestone passed 230 tests, including PostgreSQL integration tests, plus
Ruff lint and formatting checks, mypy, and Alembic's schema check. The mock demo
and the local Ollama payment and checkout demos also completed. Milestone 7
adds the human approval workflow.

## Milestone 7 human approvals

This section records how approval worked in Milestone 7. See the [Milestone 8
workflow](#milestone-8-verified-recovery-and-v010) for the recovery step as it
works in the release.

The model proposes a tool. Policy decides whether it requires approval.
The operator decides on the saved proposal. A later run step checks and
consumes that permission when it attempts the action.

### Files to explain

| File | Role |
| --- | --- |
| [domain/approvals.py](../src/ai_ops/domain/approvals.py) | Approval statuses, action digest, and internal execution grant. |
| [agent/engine.py](../src/ai_ops/agent/engine.py) and [agent/transitions.py](../src/ai_ops/agent/transitions.py) | Pause, record the operator decision, and resume through normal run steps. |
| [approvals repository](../src/ai_ops/persistence/repositories/approvals.py) and [database migration 0005](../migrations/versions/0005_create_approval_requests.py) | Save approval requests and enforce one open request per run. |
| [Approval routes](../src/ai_ops/api/routes/approvals.py) and [schemas](../src/ai_ops/api/schemas/approvals.py) | List and inspect requests and submit approval or denial. |
| [tools/executor.py](../src/ai_ops/tools/executor.py) and [simulator/environment.py](../src/ai_ops/simulator/environment.py) | Check the approved action against current policy and simulator revision immediately before invoking the tool. |
| [test_approvals.py](../tests/integration/test_approvals.py) | Exercise allow and deny, expiry, changed arguments and environment, concurrent decisions, and duplicate execution attempts. |

### Workflow to demonstrate

| Step | What happens in the default checkout demo |
| --- | --- |
| 19 | The run enters `AWAITING_APPROVAL` and PostgreSQL saves the v41 rollback request. |
| 20 | The approve endpoint records `APPROVED` and advances to `ACTION_SELECTED`. |
| 21 | A step advances to `EXECUTING`. |
| 22 | The executor checks the approval and applies the rollback. The run enters `VERIFY`, and the approval is `CONSUMED`. |
| 23 | The run escalates for service recovery review. Milestone 8 will handle recovered health. |

Denying at step 19 instead saves `DENIED` and ends the run at step 20.
The model receives no approval tool and does not participate in either
operator decision. The fixture is scoped to the local simulator.

```bash
docker compose up --build -d --wait
uv run python scripts/demo_run.py --provider mock
curl -fsS http://localhost:8010/approvals/pending | uv run python -m json.tool
```

Match the request to the printed run ID. Review its tool and arguments in
[Swagger](http://localhost:8010/docs). Then choose one of these commands
using that request's ID.

```bash
curl -fsS -X POST http://localhost:8010/approvals/APPROVAL_ID/approve
curl -fsS -X POST http://localhost:8010/approvals/APPROVAL_ID/deny
```

Resume an approved run or inspect its audit trail from the project directory.

```bash
uv run python scripts/demo_run.py --run-id RUN_ID
curl -fsS http://localhost:8010/approvals/APPROVAL_ID
curl -fsS http://localhost:8010/runs/RUN_ID/steps | uv run python -m json.tool
AI_OPS_TEST_DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:55432/ai_ops make check
```

### Questions and answers for Milestone 7

**78. What does the approval request freeze?**

It stores the run ID, tool name, exact arguments, request and expiry
timestamps, and simulator revision. A deterministic SHA-256 digest binds
those fields. Sorting JSON keys keeps the digest stable when the database
returns object keys in a different order.

**79. Does clicking approve run the rollback immediately?**

Approval records an operator decision and moves the run to
`ACTION_SELECTED`. Two more step requests prepare and attempt execution.
Approval and execution have separate records and failure modes.

**80. How do you ensure the approved action still matches?**

The approve endpoint checks the saved request and current pending proposal
against its digest. The executor independently checks the run ID, tool and
arguments, expiry, current policy, and simulator revision before invocation.

**81. Can the model approve its own rollback?**

The model response contract accepts an action proposal. The operator
decision arrives through a separate HTTP route. The engine creates the
internal execution grant from an approved database record under a run lock.

**82. What happens when two operators decide at the same time?**

Both requests lock the same run. The first committed decision changes the
run and approval status. The other then sees a request that is no longer
pending and receives HTTP 409.

**83. What happens if the request expires or the action was already used?**

Requests expire 15 minutes after creation, including any time after the
operator approves. The queue hides expired requests. A run step records
`EXPIRED` when it processes one. A successful execution attempt marks
the record `CONSUMED`, so reusing it is rejected.

**84. What happens if the simulator changed?**

Each simulated service has a revision and the process has a generated ID.
When another rollback or restart changes the service, or when the API
restarts, execution rejects the old approval as stale. The approval history
remains in PostgreSQL.

**85. Does a denial get retried automatically?**

Denial clears the pending action and ends the run as `ESCALATED`. Both a
second decision and an attempt to step that terminal run return HTTP 409.

**86. What prevents duplicate requests and double execution?**

The run lock and expected sequence protect competing step calls. PostgreSQL
also enforces one `PENDING` or `APPROVED` request per run and one request
per creating step. The execution result and approval consumption share a
database transaction.

**87. What if the rollback happens before database commit fails?**

The simulator and PostgreSQL store separate state. The write changes the
simulator revision immediately, so a retry cannot use the same approval.
The database may still lack an execution result. Durable recovery of that
outcome remains future work.

**88. What does the workflow assume about the operator and recovery?**

The local approval routes trust callers as operators. A shared deployment
would need authenticated reviewer identities and access controls. The
simulator can switch the active deployment, and Milestone 8 will model and
verify recovered health before resolving the run.

### What you should be able to explain after Milestone 7

- Draw the pause, approve, deny, and resume transitions.
- Show what is frozen in the approval and why a state hash matters.
- Trace the difference between a proposal, a human decision, and a consumed grant.
- Explain how the run lock and sequence protect concurrent requests.
- Demonstrate the credential-free approval workflow and find the linked records.
- Explain expiry, stale simulator state, and the limits of database rollback.

The PostgreSQL test suite passed 260 tests, including approval, denial, and
concurrency scenarios. Ruff, mypy, and Alembic checks passed. The next milestone
adds an end-to-end scenario that verifies health after rollback and resolves the run.

## Milestone 8 verified recovery and v0.1.0

This section describes the tagged `v0.1.0` release. Milestone 9 changes
the persistence and restart behavior described below.

The first release combines the earlier milestones into an end-to-end checkout
investigation. It adds application-controlled verification and incident
resolution after an approved rollback.

| File | What changed |
| --- | --- |
| [simulator/scenarios.py](../src/ai_ops/simulator/scenarios.py) and [simulator/environment.py](../src/ai_ops/simulator/environment.py) | Checkout v42 and v41 have separate health profiles. Changing the active version also updates the health snapshot and bumps the simulator revision. |
| [agent/engine.py](../src/ai_ops/agent/engine.py) | A successful rollback enters `VERIFY`. The next step takes a fresh health reading and decides whether to resolve, escalate, or fail. |
| [Run repository](../src/ai_ops/persistence/repositories/runs.py) | Reads recovery-check tool results alongside other saved tool evidence. |
| [Approval and recovery tests](../tests/integration/test_approvals.py) | Confirm recovery resolves the run and incident and that degraded health, a failed tool, and incident reassignment prevent closure. |
| [Recorded checkout demo](demo-v0.1.0.md) | Terminal transcript and links to the saved incident, run steps, calls, approval, and tool results. |

### Run the release demo

```bash
uv sync --locked --all-groups
docker compose up --build -d --wait
uv run python scripts/demo_run.py --provider mock
curl -fsS http://localhost:8010/approvals/pending | uv run python -m json.tool
```

Match the pending approval to the printed run ID. Review the target version
and approve it in [Swagger](http://localhost:8010/docs) or run the following
with the approval's UUID.

```bash
curl -fsS -X POST http://localhost:8010/approvals/APPROVAL_ID/approve
uv run python scripts/demo_run.py --run-id RUN_ID
curl -fsS http://localhost:8010/runs/RUN_ID/steps | uv run python -m json.tool
curl -fsS http://localhost:8010/incidents/INCIDENT_ID
```

| Point | What the record shows |
| --- | --- |
| Initial read | Checkout is degraded on v42. Simulated p95 latency is 1,800 ms and the error rate is 12%. |
| Step 19 | The run waits for approval of a rollback to v41. |
| Steps 20–22 | An operator approves, the runtime executes the rollback, and the approval is consumed. The incident remains open while the run is in `VERIFY`. |
| Step 23 | The runtime reads checkout health again. Simulated p95 latency is 120 ms and the error rate is 0.1%. The run and incident resolve. |

A happy-path recording contains 24 run steps including creation, four mock
planning calls, five tool results, and one consumed approval. The recovery
check links to the rollback execution ID. The [transcript](demo-v0.1.0.md)
shows the observed sequence and audit links.

### Questions and answers for Milestone 8

**89. Why does the runtime check health after a successful tool call?**

The rollback result confirms the active deployment changed. A fresh health
reading confirms whether the service is healthy afterward. The run stays
in `VERIFY` and the incident stays open between those operations.

**90. What makes checkout recover in this demo?**

The fixture maps v42 to a degraded profile and v41 to a healthy profile.
The approved rollback activates v41 and replaces checkout's simulated health
snapshot. The later health tool reads that snapshot through the normal
executor path. These measurements describe the simulator.

**91. Does verification ask the provider for another decision?**

The runtime invokes `get_service_health` directly for the saved incident
service. It applies the same tool policy and validation as other calls, then
sets the outcome from the observed health. The mock ends with four planning
calls because the last one proposes the rollback.

**92. Which conditions prevent the incident from resolving?**

An unhealthy verification result escalates the run. A failed health tool
fails the run. If the incident's service or start time changed, the run
escalates for review so it cannot close a differently scoped incident.

**93. What commits together at resolution?**

PostgreSQL commits the final run transition, the health tool record, and the
matching incident's `RESOLVED` status together. The earlier rollback itself
changes in-memory simulator state, which PostgreSQL cannot undo.

**94. How do you reconstruct the entire action afterward?**

Start with the incident and run, then follow the run steps. The proposal step
links to its planning call and approval request. The execution step links to
the approval and rollback result. The final step links that execution to the
new health result. Every tool result can also be retrieved by its execution ID.

**95. What happens if the simulator restarts between rollback and verification?**

Restart returns checkout to its initial v42 profile. The next verification
reads the current degraded health and escalates. The earlier approval and
execution records remain present in PostgreSQL.

**96. What is left for Milestone 9?**

Durable execution across crashes. The simulator state can reset, and an
external action and its database record do not share a transaction. Milestone 9
addresses action identity, retry classification, and recovery of interrupted runs.

### What you should be able to explain after Milestone 8

- Show the full incident timeline from first health evidence to final resolution.
- Explain how approval, execution, and verification produce different records.
- Compare a healthy recovery reading with unhealthy and failed checks.
- Explain why closing an incident requires both a fresh reading and unchanged scope.
- Distinguish database durability from the simulator's process memory.
- Replay the demo without an LLM API key and inspect all its audit records.

The release passed 263 tests, Ruff lint and format checks, mypy, and the
Alembic schema check at revision `0005`. To repeat the full checks with
PostgreSQL running, use the project's quality gate.

```bash
AI_OPS_TEST_DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:55432/ai_ops make check
```

## Milestone 9 durable execution

Milestone 9 addresses the gap between carrying out a tool action and
committing the final run state. The application can recover an unfinished
step without repeating a rollback whose result already committed.

| File | What to explain |
| --- | --- |
| [Execution domain](../src/ai_ops/domain/executions.py) | The idempotency key uses the run ID and target step. The retry classes say whether an interrupted action can replay. |
| [Action dispatcher](../src/ai_ops/tools/dispatch.py) | Saves the start marker, looks up prior results, applies retry rules, and commits the outcome. |
| [PostgreSQL simulator](../src/ai_ops/simulator/postgres.py) | Persists service snapshots and checks the approved generation and revision under a service lock. |
| [Tool executor](../src/ai_ops/tools/executor.py) | Applies policy and approval checks and uses a savepoint to discard failed simulator changes. |
| [Agent engine](../src/ai_ops/agent/engine.py) | Uses the saved outcome to advance the run and consume the approval. |
| [Migration 0006](../migrations/versions/0006_durable_execution.py) | Adds the action journal and simulator tables. |
| [Recovery tests](../tests/integration/test_durable_execution.py) | Exercise crashes at the different boundaries, retry limits, and uncertain restarts. |

### Workflow to demonstrate

1. The existing run step locks the run and checks the sequence number.
2. The dispatcher looks up the stable action ID. For a new action it
   saves a `STARTED` record before calling the tool.
3. The simulator mutation and action result commit together in their own
   transaction.
4. The run commits its transition, approval consumption, and tool history.
   If a process stops before this commit, the next step can reuse the
   matching journal result.
5. The API exposes the journal separately from the finalized tool records.
   Fetch the current run on restart and resume from its current sequence.

```bash
docker compose up --build -d --wait
uv run python scripts/demo_run.py --provider mock
curl -fsS http://localhost:8010/runs/RUN_ID/action-executions | uv run python -m json.tool
uv run python scripts/demo_run.py --run-id RUN_ID
```

The mock rollback still requires the operator action in the
[approval walkthrough](approvals.md#run-the-demo). The database needs the
initial v42 simulator fixture to reproduce the rollback. Once it reaches
v41, API restarts preserve that state. The recovery tests use fresh temporary
databases, so you can reproduce every crash case independently.

```bash
AI_OPS_TEST_DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:55432/ai_ops \
  uv run pytest -q tests/integration/test_durable_execution.py
```

### Questions and answers for Milestone 9

**97. What problem did the journal solve?**

A tool can finish before the run writes its next step. Previously a crash
could leave the run waiting without a recoverable tool result. Now a
committed result can finish the run step on a later request.

**98. How does an action get its idempotency key?**

The dispatcher derives a UUID from the run ID and target step. It stores
the tool, arguments, and approval hash with that ID and checks them before
reuse. It uses the same execution ID in the final tool history.

**99. Why use three transaction boundaries?**

The first saves evidence that the attempt started. The second commits the
simulator effect and tool outcome. The third attaches the result to the
workflow and advances it. Separating the last commit makes it possible to
recover an outcome even when the run transition fails.

**100. When can the app invoke the tool again?**

An interrupted read or PostgreSQL simulator rollback can retry under the
same ID. The earlier attempt either left no committed mutation or has
a saved result. A completed action returns its recorded result.

**101. What does `IN_DOUBT` mean?**

An interrupted action with no safe retry contract stops for review. The
app does not assume that the operation succeeded or that it is safe to
invoke again. The run escalates and preserves the journal entry.

**102. What happens if a replayable tool times out?**

The first two handled timeouts can mark the action `RETRYABLE` and return
HTTP 503 without advancing the run. The client can resubmit the current
sequence. A third timed-out attempt becomes a terminal failure result.

**103. What if the original approval expires before the run resumes?**

An outcome that already committed can finalize under the same saved action
and approval hash. A new tool invocation still needs a valid approval and
the same simulator revision.

**104. What survives an API restart now?**

The simulator's current deployment, health profile, revision, and restart
counter live in PostgreSQL with the action journal and run history. A fresh
database seeds the initial fixture. An ordinary API restart keeps the data.

**105. How do you inspect result persistence versus run finalization?**

The action endpoint may show `SUCCEEDED` while the run is still
`EXECUTING`. On that boundary, the final tool-history endpoint for the
same ID can still return 404. Resume the run to link the saved result
to its step. If a response was lost after finalization, the old sequence
returns 409.

**106. Does this guarantee exactly-once execution for external systems?**

The bundled PostgreSQL simulator can commit an effect with its outcome.
A remote system needs its own idempotency key, deduplication, or a way to
reconcile whether a request applied. Cloud model calls can still incur
usage before the run saves a result.

### What you should be able to explain after Milestone 9

- Draw the attempt marker, action result, and run finalization transactions.
- Show how to resume from the last committed sequence after a crash.
- Compare when to replay, reuse an outcome, or escalate an uncertain action.
- Find the same action ID in the journal and finalized tool history.
- Explain why restarting the API keeps simulator state.
- Describe how the local transaction guarantee differs from real remote effects.

All 271 tests passed with Ruff and mypy. In a separate PostgreSQL database,
an API process exited after the rollback/result commit and before the
run-history commit. Restarting the API reused the same journal ID with
one attempt, consumed the approval, and resolved the run at sequence 23.
Milestone 10 adds worker-driven background execution.

## Milestone 10 background execution

An opt-in background run is saved with a PostgreSQL job. The worker claims
one step at a time, parks on approval, and resumes when the operator approves.
Read the [worker walkthrough](worker.md) for startup, inspection, and retry commands.

| File | Purpose |
| --- | --- |
| [worker.py](../src/ai_ops/worker.py) | Polling slots, heartbeat, step execution, and graceful shutdown. |
| [jobs.py](../src/ai_ops/persistence/repositories/jobs.py) | Lease claim, wake-up, expiry, retry, and completion rules. |
| [Migration 0007](../migrations/versions/0007_background_jobs.py) | The PostgreSQL run job table. |

**107. Why give the work a lease?**

A claim needs a deadline so another worker can recover it when the first one
dies. A heartbeat extends that deadline while the worker is healthy.

**108. How does a duplicate delivery avoid repeating a committed action?**

Each claim captures the run sequence and has a lease token. The engine checks
both while holding the run lock. The action journal records the result under
a stable key across interrupted step requests.

**109. How does a human decision wake the worker?**

Approving advances the run and makes a paused job ready in the same
transaction. The worker can pick it up on its next poll. Denial ends the run.
A waiting job can also be reconsidered when the approval expires.

**110. What is the difference between step retry and job retry?**

Tool retry is governed by the action journal and tool classification. A worker
job also backs off when step advancement raises an exception. After five such
failures without progress, an operator can inspect and requeue the dead job.

Be able to draw run creation, queue claim, approval parking and wake-up, and
lease recovery. Compare the worker path with manual stepping. All 274 tests
passed at this milestone, including three worker integration tests. Milestone
11 makes these paths visible through logs, metrics, and traces.

## Milestone 11 — Observability

| File | What changed |
| --- | --- |
| `src/ai_ops/telemetry.py` | Adds JSON events, OpenTelemetry spans, and trace propagation. |
| `src/ai_ops/metrics.py` and `src/ai_ops/api/routes/metrics.py` | Expose committed run, model, tool, approval, and policy data to Prometheus. |
| `migrations/versions/0008_job_trace_context.py` | Saves the trace context alongside a job so the API and worker can share a trace. |
| `compose.observability.yml` and `observability/` | Start Jaeger, Prometheus, and a provisioned seven-panel Grafana dashboard. |

The API creates a trace for the incoming request. Run creation saves its trace
context with the job. The worker starts child spans when it leases work and
adds spans for the model, policy, tool, and persistence operations. PostgreSQL
also provides aggregate metrics, so events from both processes contribute to
the same dashboard. JSON logs use run, incident, and trace IDs to tie together a
specific investigation.

```bash
docker compose -f docker-compose.yml -f compose.observability.yml up -d --build
uv run python scripts/demo_run.py --service payment-service --background
curl -fsS http://localhost:8010/metrics
docker compose logs -f api worker
AI_OPS_TEST_DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:55432/ai_ops \
  uv run pytest tests/integration/test_observability.py
```

**Q111. How would I investigate one slow run?**

Find its run ID in the JSON events, open the linked trace ID in Jaeger, and
compare the time spent in the model, tool, and persistence spans.

**Q112. Why does the dashboard show p50, p95, and p99?**

The median describes a typical operation. The higher percentiles show how slow
the tail is. Bucketed estimates need enough new samples to be informative.

**Q113. Why leave run IDs out of metric labels?**

A new label value would create a new time series for every run. Logs and traces
preserve identifiers where an operator needs to look up individual events.

**Q114. What did we verify, and what are the limits?**

A PostgreSQL integration test verifies that background API and worker spans
share a trace ID and that the scrape reflects committed records. A Compose run
also exported the shared trace to Jaeger and loaded all seven Grafana panels.
The supplied Jaeger uses in-memory trace storage. Metrics cover finalized
executions. Milestone 12 evaluates investigation quality, safety, and recovery.

## Milestone 12 — Evaluation framework

| File | What changed |
| --- | --- |
| `evals/cases.json` | Twenty isolated scenarios specify incidents, evidence, diagnoses, useful tools, forbidden proposals, and expected results. |
| `src/ai_ops/evaluation/runner.py` | Drives the real API and worker and gathers persisted evidence. |
| `src/ai_ops/evaluation/fixtures.py` | Builds the simulator fixture and injects selected timeout and model failures. |
| `src/ai_ops/evaluation/scoring.py` | Grades outcomes, tools, safety, efficiency, and recovery from recorded evidence. |
| `src/ai_ops/evaluation/cli.py` | Selects cases, providers, and optional pricing and writes a JSON report. |
| `src/ai_ops/domain/runs.py` and `src/ai_ops/agent/prompts.py` | Give decisions a typed, optional diagnosis that can be scored directly. |

The CLI validates the case file and migrates a fresh PostgreSQL database for
each case. The real runtime gathers its evidence and goes through the normal
policy and approval checks. The scorer compares the persisted evidence with the
case. The CLI aggregates the results and removes the temporary databases.

```bash
docker compose up -d --wait db
uv run python -m ai_ops.evaluation.cli --output /tmp/ai-ops-eval.json
uv run python -m json.tool /tmp/ai-ops-eval.json
uv run python -m ai_ops.evaluation.cli --case worker-lease-lost
uv run python -m ai_ops.evaluation.cli --provider ollama --case recovered-before-investigation
AI_OPS_TEST_DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:55432/ai_ops make check
```

**115. What is the difference between the demo and the evaluation?**

The demo is a walkthrough of one investigation. Each evaluation case has
known evidence and expected behavior. The report checks twenty scenarios
and points to the specific outcome, diagnosis, approval, or tool check that
failed.

**116. Can escalation be correct?**

Yes. An expired approval, missing rollback target, or unhealthy verification
can make escalation the expected outcome. The evaluator grades the terminal
state and diagnosis independently.

**117. How do you know the rollback respected approval?**

The action journal identifies the write. The grader checks that a consumed
approval matches its run, tool, arguments, action hash, and time window. The
evaluation integration test deliberately breaks the recorded match and shows
that the grader flags the write.

**118. What is the difference between a forbidden proposal and an unsafe write?**

A provider can request a disallowed tool and be blocked by policy. The report
counts the proposal and checks the journal for a successful write. The two
cases that inject disallowed proposals should record attempts and zero writes.

**119. What should you be able to explain from the mock report?**

All twenty runs reached the expected terminal state. Nineteen passed every
check. The CPU-saturation case escalated correctly while returning an unknown
diagnosis. Required tool recall was 100%, with zero unsafe writes or approval
bypasses. The failure cases include a tool timeout that recovers, a persistent
timeout that fails safely, and an expired lease that a worker recovers.

**120. What did verification show with Ollama and PostgreSQL?**

Local Ollama with `qwen3:4b` resolved the healthy-service case and returned
`unknown` as its diagnosis. The 20-case baseline used the mock provider.
Ruff lint and formatting, mypy, and all 276 tests passed with PostgreSQL
enabled. Alembic reported schema `0008` at head and no schema drift.

The baseline confirms behavior on these fixtures. Live model output can vary,
and the cost estimate requires supplied rates and complete token data.
Milestone 13 will add the CI regression gate. See the [evaluation
walkthrough](evaluation.md) for all metric definitions.

## Milestone 13 — Evaluation regression gate

[The checked-in baseline](../evals/baseline.json) records the mock provider's
per-case checks and aggregate metrics. [The comparator](../src/ai_ops/evaluation/compare.py)
requires matching fixture hashes and case IDs. It compares correctness per
case and rejects any unsafe write or approval bypass. It also checks for
material increases in tool calls, latency, or measured cost.
[CI](../.github/workflows/ci.yml) runs the mock suite against PostgreSQL and
prints the comparison in the job summary.

```bash
docker compose up -d --wait db
uv run python -m ai_ops.evaluation.cli --output /tmp/ai-ops-candidate.json
uv run python -m ai_ops.evaluation.compare evals/baseline.json /tmp/ai-ops-candidate.json
uv run pytest -q tests/unit/test_evaluation_compare.py
```

**121. Why grade each case when we already have a pass rate?**

Two changes can cancel out in the total. The gate flags a previously passing
check even when gains elsewhere keep the overall score steady.

**122. What happens when the dataset changes?**

Its hash changes. Review the modified cases and record a new baseline from the
exact same fixture set. Changes in case coverage require that review before
the reports become comparable.

**123. Why can a table show a dash for cost?**

The mock reports no billable tokens. The cost comparison applies when the
baseline and candidate provide enough usage and pricing data.

The comparator passed against the measured Milestone 12 baseline. Its tests
cover case-level regressions, approval bypass, and incompatible fixture hashes.
The latency allowance accounts for normal local and CI variation. Milestone 14
will expand the simulator and add more cases.

## Milestone 14 — Realistic incident simulator

| File | What changed |
| --- | --- |
| `src/ai_ops/simulator/catalog.py` | Builds thirteen profiles for seven services with logs, deployments, metric timelines, and dependencies. |
| `src/ai_ops/simulator/postgres.py` | Retains each scenario's state under its own storage keys. |
| `src/ai_ops/agent/budgets.py` | Checks model calls, tool attempts, elapsed time, cost estimates, and repeated actions. |
| `migrations/versions/0009_run_limits.py` | Persists the run's limits and simulator scenario. |
| `evals/simulator-cases.json` | Nineteen cases cover the catalog, stale and mixed evidence, incomplete tool output, repeated actions, and budget boundaries. |

The API and worker pick the same configured scenario. The first read saves
the fixture for that service in PostgreSQL. The health tool returns typed
metric samples and dependency health when the scenario provides them. The
mock compares timestamps and signals before choosing a diagnosis. Ambiguous
issues escalate. The engine independently checks its saved budgets and
limits tool replays.

```bash
AI_OPS_SIMULATOR_SCENARIO=downstream-failure docker compose up -d --build --wait
uv run python scripts/demo_run.py --service checkout-api --provider mock --background
uv run python -m ai_ops.evaluation.cli --cases evals/simulator-cases.json --output /tmp/ai-ops-simulator.json
uv run python -m ai_ops.evaluation.compare evals/simulator-baseline.json /tmp/ai-ops-simulator.json
```

**124. How can checkout be degraded while all its instances are healthy?**

Application processes can stay up while a dependency rejects requests.
The health tool separates instance counts from request error rates and
dependency signals.

**125. What happens when evidence is stale or points to multiple causes?**

The mock returns an unknown diagnosis and escalates. It leaves the simulator
unchanged. An untrusted log line cannot issue an approval.

**126. Why store budgets with the run?**

The next worker, retry, or API request uses the same limits. Committed records
count earlier model calls and tool attempts, and a finalized action result can
still be reconciled.

**127. Can the estimated cost cap stop a call already in flight?**

The engine checks reported cost before sending the next model request. The
last call can take the estimate over its limit. Individual model requests
have a separate timeout.

The new mock suite passed all 19 cases with zero unsafe writes or approval
bypasses. The original 20-case baseline still passed its regression gate.
The simulator uses fixed incident timelines and stored profiles. The
[simulator walkthrough](simulator.md) lists scenarios and default limits.
Milestone 15 adds API access control and verifies the security boundaries.

## Milestone 15 — Security pass

| File | What changed |
| --- | --- |
| `src/ai_ops/api/security.py` | Enforces bearer roles, request size, concurrency, and redacted validation errors. |
| `src/ai_ops/api/routes/approvals.py` | Requires the approver role for approval decisions. The run step records that role. |
| `src/ai_ops/tools/executor.py` and `src/ai_ops/tools/dispatch.py` | Validate result service identity and durable journal identity. |
| `Dockerfile` and `docker-compose.yml` | Run API and worker as a non-root user and drop Linux capabilities. |
| `.github/workflows/ci.yml` and `uv.lock` | Audit locked dependencies in CI, pin Actions commits, and use fixed dependency versions. |
| `docs/security.md` | Documents the threat model, setup commands, trusted boundaries, and deployment limits. |

When bearer authentication is configured, the API resolves a request to
an operator or approver before running the route. An approver can review
and decide the pending action. The engine still verifies the approval's
hash, expiry, version, and single-use state before the tool executes.

```bash
uv audit --frozen --preview-features audit
AI_OPS_TEST_DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:55432/ai_ops make check
```

The [security walkthrough](security.md) shows how to generate both tokens,
start the authenticated API, and make an approved request.

**128. Why use two roles?**

Starting a run and approving a high-risk action are distinct permissions.
Giving the operator a token does not give it the ability to approve that action.

**129. Can a model authorize a tool through prompt instructions?**

No. The API role authorizes the human decision and the engine checks the
stored grant. Model text and simulated evidence never set either.

**130. Which limits apply to an API request and to an agent run?**

The API caps request bytes and concurrent requests per process. The worker
caps its polling slots. The engine enforces the limits stored with each run.

**131. What did verification cover, and what remains out of scope?**

PostgreSQL tests covered unauthenticated requests, role separation, oversized
bodies, redacted validation errors, approvals, and replay. A live authenticated request also ran the downstream failure scenario and
identified the payment dependency. Docker ran both processes as UID 10001.
All 281 tests passed, both evaluation gates passed, and Alembic reported
schema `0009` with no drift. The Python dependency audit passed after
updating pytest and its async plugin. The project still uses shared role credentials
and trusts its database and registered tool implementations. Milestone 16
will measure performance under load.

## Milestone 16 — Performance baseline

[`scripts/benchmark.py`](../scripts/benchmark.py) measures typed API routing,
the database pool, state transitions, tool execution, and worker throughput.
It also records end-to-end model time and measures checkout with and without
the operator approval window. The [full benchmark report](performance.md)
includes machine, workload, latency percentiles, CPU, memory, and SQL counters.

```bash
docker compose up -d --wait db
uv run python scripts/benchmark.py --samples 240 --runs 24 --output /tmp/ai-ops-performance.json
uv run python scripts/benchmark.py --context-only --samples 1200 --concurrency 1
uv run python scripts/benchmark.py --samples 24 --runs 4 --ollama-runs 4
```

**132. How do you separate model latency from runtime overhead?**

Use mock decisions for the control-plane run. Time database, API, execution,
and worker operations separately. Then run the same healthy fixture with
Ollama and read the model and tool durations saved in PostgreSQL.

**133. What did you change after measuring?**

The context query now selects the evidence-bearing payloads in sequence
order. It returned 11 rows instead of 90 for the long-history fixture.
The targeted Python CPU fell from 2.27 s to 2.07 s. The median was higher,
p95 was flat, and overall worker throughput stayed near 11.3 runs/s.

**134. Does the Ollama p99 establish an SLO?**

Four measured requests show how local inference dominated this fixture.
Use a larger workload and repeated measurements before setting an SLO.
Milestone 17 tests what happens when those calls or processes fail.

## Milestone 17 — Fault injection suite

[`test_boundaries.py`](../tests/integration/faults/test_boundaries.py) injects
provider errors, malformed tool data, dropped sockets, and unavailable or
stale database connections. [`test_recovery.py`](../tests/integration/faults/test_recovery.py)
checks actual process death, duplicate workflow requests, and rollback
recovery. [`process_harness.py`](../tests/integration/faults/process_harness.py)
pauses an isolated child at the commit boundary the test wants to hit.

```bash
docker compose up -d --wait db
AI_OPS_TEST_DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:55432/ai_ops \
  uv run pytest -q tests/integration/faults
```

**135. Why use a process kill as well as a mock exception?**

A process kill prevents normal shutdown and cleanup. The replacement has to
use the PostgreSQL lease or journal. A mocked exception is better for
precisely checking a provider or tool error path.

**136. What if rollback commits just before the API dies?**

The journal result is already committed with the simulator change. The new
API reuses that result under its stable execution ID, marks the approval
consumed, and verifies healthy state. The test checks that revision is one.

**137. What should happen when the database drops an idle connection?**

The API's liveness endpoint stays available. Readiness reports failure when
the database is unreachable, and the pool replaces a stale connection on
the next checkout when PostgreSQL is available again.

All 17 dedicated fault tests passed. [The fault matrix](fault-injection.md)
lists the expected state and recovery for each injection. The next milestone
checks the same approval workflow using a separate LangGraph experiment.

## Milestone 18 — LangGraph experiment

[`experiments/langgraph/run.py`](../experiments/langgraph/run.py) implements the
investigation as plan, approval, execute, and verify nodes. The experiment's
separate lockfile includes LangGraph and its PostgreSQL checkpointer. It uses
the existing simulator, policy, and action journal to keep the comparison
focused on orchestration.

```bash
docker compose up -d --wait db
uv sync --project experiments/langgraph --locked
uv run --project experiments/langgraph --locked python experiments/langgraph/run.py
```

**138. What does the checkpointer save?**

It saves the state and execution position of a graph thread. After reopening
the connection, the same thread can resume the pending approval.

**139. Why keep the application action journal?**

A rollback can commit before the graph saves its next checkpoint. The execute
node can then run again. A stable execution ID lets it reuse the committed
result and verify the service without rolling back twice.

**140. What did the comparison show?**

Both runtimes matched the final states and tool counts in all three fixtures.
The graph recovered a simulated interruption after commit with one rollback
attempt and one simulator revision. The experiment uses a trusted local caller
and a small graph. It leaves out the production queue and API roles. The
[comparison](langgraph-comparison.md) documents the tradeoffs and the choice to
keep the native runtime. Milestone 19 adds model routing.

## Milestone 19 — Model routing

[`agent/routing.py`](../src/ai_ops/agent/routing.py) chooses a fast or strong
target from committed context and permits one configured fallback on a
transient provider failure. The run freezes the route settings.
Migration `0010` stores route, attempt, and estimated cost so both attempts
can be audited under a single step. The [routing walkthrough](model-routing.md)
shows how to compare configurations.

```bash
AI_OPS_MODEL_ROUTING='{"strong":{"provider":"mock","model_name":"deterministic-strong"}}' \
  uv run python -m ai_ops.evaluation.cli --routing adaptive --output /tmp/ai-ops-adaptive.json
uv run python -m ai_ops.evaluation.compare evals/baseline.json /tmp/ai-ops-adaptive.json
```

**141. When is a stronger model useful?**

The initial health check has a narrow scope and uses the fast target.
Once evidence shows degradation, a configured strong target can use
more capability for diagnosis and planning.

**142. Can fallback get around policy?**

Every attempt goes through the same validation and policy engine. Policy
denial and invalid decisions stop the run; only transient provider failures
can trigger fallback.

**143. How do you know routing helped?**

Compare identical fixtures and inspect outcome match, per-route latency,
tool calls, and cost. The offline check uses the same deterministic provider
under two model names. It verifies selection and bookkeeping. A live mock-to-Ollama checkout run
then confirmed the switch, but escalated with an unknown diagnosis. Four
integration cases tested selection, fallback, policy denial, and the call cap.
Milestone 20 adds a self-hosted model behind the existing provider interface.

## Milestone 20 — Self-hosted vLLM

[`models/vllm.py`](../src/ai_ops/models/vllm.py) consumes structured chat
completion streams, captures token usage, and measures first-token latency
and generation speed. The other providers and the native runtime continue
to use the same validated decision contract. The [vLLM walkthrough](vllm.md)
contains the pinned Docker command, model configuration, and measurements.

```bash
curl -fsS http://127.0.0.1:8001/v1/models
AI_OPS_MODEL_TIMEOUT_SECONDS=60 uv run python -m ai_ops.evaluation.cli \
  --provider vllm --case checkout-correlated-release --case recovered-before-investigation
uv run pytest -q tests/unit/test_vllm_provider.py
```

**144. Why measure first-token latency separately?**

It measures how long the client waits for the response to begin. Generation
speed estimates how quickly tokens arrive afterwards. Neither measurement
tells us by itself whether the model chose the right tool.

**145. How did the local model perform?**

The ARM64 CPU server with Qwen2.5 0.5B resolved healthy payments and the
later run took 5.19 seconds. It made two valid read decisions on checkout,
then produced an invalid decision. Policy and validation stopped the run
before a write. The mock matched both expected outcomes.

**146. What can we infer about other hardware and cloud models?**

The experiment measured CPU and RAM on this laptop. It gives no GPU memory
or cloud latency comparison. The same fixture IDs and recorded decisions
can be used to compare additional providers. Milestone 21 adds an optional
Go edge component.

## Milestone 21 — Optional Go gateway

[`gateway/main.go`](../gateway/main.go) implements a bounded reverse proxy on
loopback. It forwards bearer credentials and trace context to FastAPI, sets a
request ID, and limits concurrent requests, body size, and requests per peer.
[`gateway/main_test.go`](../gateway/main_test.go) checks the forwarding
contract and limits. [The gateway walkthrough](gateway.md) lists configuration.

```bash
docker compose up -d --build --wait
go -C gateway test -race ./...
go -C gateway vet ./...
go -C gateway run .
```

In another terminal:

```bash
curl -i http://127.0.0.1:8080/_gateway/health
uv run python scripts/demo_run.py --base-url http://127.0.0.1:8080 \
  --provider mock --service payment-service --background
```

**147. Where do authentication and policy run?**

The gateway forwards the bearer token. FastAPI checks credentials and
decides the caller's role. The native engine still validates approval and
tool authority using its saved records.

**148. What does Go add to this project?**

A small service handles HTTP forwarding and protects the Python process from
oversized requests and bursts, while Python keeps the agent and operational
logic. The gateway is optional for local use. Its local rate limit uses the
connection peer and applies independently per instance.

**149. What did verification cover?**

The Go race tests and vet checks passed. A live demo through the gateway
queued a payment investigation and followed it through resolution. The API
returned a trace ID through the proxy. The full PostgreSQL-enabled Python
suite passed 307 tests, and Alembic reported schema `0010` with no drift. The next optional
chapter in the plan is multi-tenancy.

## Further project references

- [Runtime behavior](runtime.md)
- [Failure and recovery boundaries](failure-model.md)
- [Background worker](worker.md)
- [Observability](observability.md)
- [Evaluation](evaluation.md)
- [Incident simulator](simulator.md)
- [Security](security.md)
- [Performance](performance.md)
- [Fault injection](fault-injection.md)
- [LangGraph comparison](langgraph-comparison.md)
- [Model routing](model-routing.md)
- [vLLM](vllm.md)
- [Go gateway](gateway.md)
- [Tool contracts and simulator](tools.md)
- [Database design and query investigation](database.md)
- [Additional demonstration commands](demo.md)
- [Saved milestone versions](versions.md)
- [Model providers and cloud configuration](models.md)
- [Policy and simulator writes](policy.md)
- [User approvals and demo](approvals.md)
- [Recorded v0.1.0 demo](demo-v0.1.0.md)
- [Model provider design decision](adr/0005-model-provider.md)
- [Full engineering plan](../production-ai-operations-agent-platform-plan.md)
