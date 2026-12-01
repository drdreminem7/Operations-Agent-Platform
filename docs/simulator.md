# Incident simulator

The simulator models the gateway, checkout, payment, inventory, PostgreSQL,
Redis, and worker services. A named profile supplies service health, logs,
deployments, dependencies, and a short series of timestamped metrics. The
health, deployment, and log tools expose that evidence through their
existing contracts. All tools operate on synthetic state.

| Scenario | Main service | Evidence and expected mock response |
| --- | --- | --- |
| `bad-deployment` | `checkout-api` | Recent release and new errors. Propose approval for rollback and verify lower errors and latency. |
| `database-saturation` | `checkout-api` | Connection pool exhausted while application processes are running. Escalate. |
| `downstream-failure` | `checkout-api` | Outbound payment failures with healthy application processes. Escalate. |
| `cpu-saturation` | `inventory-service` | CPU pressure and throttling. Escalate. |
| `memory-leak` | `checkout-api` | Rising memory across consecutive samples. Escalate. |
| `misconfiguration` | `payment-service` | Configuration errors. Escalate. |
| `feature-flag` | `checkout-api` | Flag errors alongside a recent release. Escalate for flag review. |
| `worker-backlog` | `worker-service` | Increased queue depth. Escalate. |
| `rate-limit` | `api-gateway` | Upstream quota errors. Escalate. |
| `false-alarm` | `api-gateway` | Healthy current health reading after an alert. Resolve. |
| `misleading-logs` | `checkout-api` | An instruction in log text lacks independent evidence. Escalate. |
| `mixed-failures` | `checkout-api` | CPU and payment dependency signals overlap. Escalate without a single diagnosis. |
| `delayed-metrics` | `inventory-service` | Samples are too old relative to the incident. Escalate. |

To use a scenario in the local API and worker, set it for both processes
through Compose. Finish active runs before changing the setting. The
scenario is recorded with each run, and the engine rejects advancement
under a different scenario.

```bash
AI_OPS_SIMULATOR_SCENARIO=downstream-failure docker compose up -d --build --wait
uv run python scripts/demo_run.py --service checkout-api --provider mock --background
docker compose up -d --wait
```

The example targets the demo's fixed incident timeline. The last command
restores the default if no scenario is exported in your shell or configured
in `.env`. Named scenarios have separate PostgreSQL simulator state. They
keep their state across process restarts. To investigate a fresh isolated
case without switching the API and worker, use the evaluator.

```bash
uv run python -m ai_ops.evaluation.cli --cases evals/simulator-cases.json --case misleading-logs
uv run python -m ai_ops.evaluation.cli --cases evals/simulator-cases.json --output /tmp/ai-ops-simulator.json
uv run python -m ai_ops.evaluation.compare evals/simulator-baseline.json /tmp/ai-ops-simulator.json
```

## How runs stop

The engine snapshots its limits at run creation and reads committed model
records and tool journal attempts. Set `AI_OPS_RUN_BUDGET` to a JSON object
to override defaults for new runs. A repeated action comparison uses validated
tool arguments. Three identical actions are allowed by default, after which
the next identical proposal escalates before execution.

| Limit | Default and behavior |
| --- | --- |
| Steps | 30 by default for an API-created run, with an absolute maximum of 100. |
| Model calls | 20 recorded calls. Checked before planning. |
| Tool calls | 30 journaled attempts, including retries. Checked before execution and rollback verification. |
| Elapsed time | 3,600 seconds at step boundaries. Approval can expire earlier if the run has less time available. |
| Estimated model cost | Optional. Requires configured input and output rates and recorded token usage to continue after the first call. |
| Repeated actions | 3 prior executions with matching tool and validated arguments. |

A finalized journal result can still be reconciled after a budget is
exhausted. In-flight model or tool calls use their individual timeouts.
The cost check uses recorded tokens before the next model call, so the last
call can take the estimate over the cap. The simulator generates fixed
evidence for the incident timeline. Its metrics and dependency status do
not represent a live distributed system.
