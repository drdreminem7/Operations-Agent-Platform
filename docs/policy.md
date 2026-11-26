# Tool policy engine

The policy engine returns an outcome, a stable rule code, and a reason. It reads
permission metadata from the application registry. An agent action also carries
the service from its saved incident snapshot, so the policy can reject actions
against a different service. Direct tool requests use the same executor without
an incident scope.

| Request | Outcome |
| --- | --- |
| Registered read with valid arguments and scope | `ALLOW` |
| Low-risk simulator write | `DENY` by default, `ALLOW` with `AI_OPS_ALLOW_LOW_RISK_WRITES=true` |
| High-risk write or explicit approval requirement | `REQUIRE_APPROVAL` |
| Unknown tool, admin action, inconsistent metadata, or action outside run scope | `DENY` |

Planning supplies tools the provider can propose. This includes rollback, which
requires approval, and excludes denied tools under the current configuration.
After decoding the decision, the app looks up the tool, validates arguments,
and checks policy for the actual target. The model can provide a reason and
propose a tool and arguments. The app owns the risk metadata and outcome.

An allowed proposal advances to `ACTION_SELECTED`. The executor reevaluates
policy before calling the implementation. A denied proposal fails planning. A
proposal requiring approval pauses the run at `AWAITING_APPROVAL`, with an
`APPROVAL_REQUIRED` step containing the proposal, policy decision, and model
call ID. Use `GET /runs/{id}/steps` to inspect this record. See
[approvals.md](approvals.md) for approval decisions and consumption.

Direct tool calls that require approval or are denied by permission policy
return HTTP 403 with a structured `policy_decision`. Unknown tools keep their
HTTP 404 response. The attempts are saved and their `Location` headers point
to the execution records. Invalid arguments produce a validation error before
action policy runs.

## Simulator writes

`restart_service` increments the service's restart counter. It is a low-risk
operation in this simulator. Enabling low-risk writes allows agent and direct
execution on this local API. Each invocation can increment the counter again.

`rollback_deployment` takes `service_name` and `target_version`. The
implementation can switch the active version to an existing superseded
deployment. The executor requires a current, matching approval from the run.
The simulator stores changes in process memory. Restarting the API resets the
simulator while PostgreSQL retains the audit history. These tools model a restart
counter and version changes independently of service recovery.

## Try it locally

```bash
docker compose up --build -d --wait
uv run python scripts/demo_run.py --provider mock
curl -i http://localhost:8010/tools/rollback_deployment/execute \
  -H 'Content-Type: application/json' \
  -d '{"arguments":{"service_name":"checkout-api","target_version":"v41"}}'
```

The rollback returns HTTP 403 and `REQUIRE_APPROVAL`. Read deployments to check
that v42 is still active.

```bash
curl -fsS http://localhost:8010/tools/get_recent_deployments/execute \
  -H 'Content-Type: application/json' \
  -d '{"arguments":{"service_name":"checkout-api"}}'
```

To exercise the restart counter, recreate the API with the simulator write flag:

```bash
AI_OPS_ALLOW_LOW_RISK_WRITES=true docker compose up -d --force-recreate --wait api
curl -fsS http://localhost:8010/tools/restart_service/execute \
  -H 'Content-Type: application/json' \
  -d '{"arguments":{"service_name":"checkout-api"}}'
AI_OPS_ALLOW_LOW_RISK_WRITES=false docker compose up -d --force-recreate --wait api
```

The simulator and PostgreSQL do not share a transaction. An enabled restart that
runs before a failed database commit can remain visible to that API process
without a corresponding audit row. User authentication and durable writes
remain separate concerns.
