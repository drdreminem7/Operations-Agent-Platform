# Security pass

The application is a personal, single-workspace incident simulator. Tools use
application-owned PostgreSQL simulator data. Run it on localhost for demos.
Use separate credentials and an HTTPS reverse proxy for any remote
deployment.

## Access and tool boundary

| Threat | Control |
| --- | --- |
| Unauthorized API access | With bearer authentication configured, every route except the minimal liveness and readiness probes requires a token, including metrics and OpenAPI. Staging and production require two distinct tokens before the API can start. |
| Approval tampering or replay | Only the approver role can approve or deny. The engine checks both the saved request and pending action against the action hash. It also checks expiry and simulator revision and consumes a matching approval once. Run history records the deciding role. |
| Tool privilege escalation | A model can propose a registered tool. The app validates its inputs, service scope, permission, and approval before execution. Administrator tools are forbidden. Low-risk writes remain disabled unless enabled by configuration. |
| Forged tool result | The executor validates tool output against its schema and checks the service identity when present. Journal replay also checks the saved execution ID and tool name. Model responses cannot supply tool results or advance the run state. |
| Excessive resource use | The API caps request bodies at 64 KiB by default, including streamed bodies, and bounds concurrent requests per process. The worker limits its slots. Persisted run budgets and per-tool and model timeouts limit individual investigations. |
| Malicious incident content, logs, or model output | The provider gets incident input and observed evidence as labeled data. App policy and the state machine are authoritative. Validation failures expose error types and input locations without echoing incident content. |
| Sensitive logs and model API key exposure | Model keys and API tokens use secret settings. Structured telemetry carries IDs and error codes. SQLAlchemy hides bound parameters in errors. Authenticated requests redact unexpected exception details and responses carry `Cache-Control: no-store`. |
| SQL injection | Repository filters use parameter binding. Evaluation database identifiers are application-generated UUID names. |
| Dependency compromise | CI installs from the checked-in lockfile, audits known advisories, pins actions to commit SHAs, and uses read-only repository permissions. API and worker run as an unprivileged user with Linux capabilities dropped in Compose. |

## Trusted and untrusted inputs

Trusted policy consists of the application state machine, tool registry,
approval checks, and server-side configuration. The provider receives
application instructions separately from the incident and evidence. Incident
fields are user-supplied data. Logs, health, deployments, and model decisions
are untrusted input even when they arrive in a valid JSON schema. The executor
checks authorization independently of wording in those fields.

The operator can create incidents, start and advance runs, and use permitted
tools. The approver can inspect records and decide approval requests. Both
roles can read run history. Credentials are shared per role, so audit history
identifies the role. The API does not associate those credentials with an
individual identity.

## Enable the local demonstration

Run from the repository root with Docker running. These generated tokens
last for the current shell unless you save them separately.

```bash
export AI_OPS_OPERATOR_TOKEN="$(uv run python -c 'import secrets; print(secrets.token_urlsafe(32))')"
export AI_OPS_APPROVER_TOKEN="$(uv run python -c 'import secrets; print(secrets.token_urlsafe(32))')"
docker compose up -d --build --wait
curl -sS -o /dev/null -w '%{http_code}\n' http://localhost:8010/tools
uv run python scripts/demo_run.py --provider mock --service payment-service --background
```

The unauthenticated tool request returns HTTP 401. The demo reads the
operator token from its environment. To approve a checkout run, use the
approver credential. Replace `APPROVAL_ID` with the pending approval ID.

```bash
printf 'header = "Authorization: Bearer %s"\n' "$AI_OPS_APPROVER_TOKEN" |
  curl -fsS --config - -X POST http://localhost:8010/approvals/APPROVAL_ID/approve
```

```bash
uv audit --frozen --preview-features audit
AI_OPS_TEST_DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:55432/ai_ops \
  uv run pytest -q tests/integration/test_api_security.py
```

## Scope and limitations

Local mode still supports unauthenticated operation on loopback if both
tokens are unset. Configure authentication on any Prometheus scraper when
you enable API tokens. Use a protected secret source for deployed tokens
and keys, and rotate credentials by replacing them and restarting the API.
The project uses static role tokens and has no per-user identity, tenancy,
or distributed rate limiting. The database and registered Python tool
implementations are part of the trust boundary. A privileged database
writer can change persisted state and recompute an unkeyed approval hash.

Model prompts and tool evidence are available in authorized run history.
Cloud providers receive the incident and evidence needed for model decisions.
Keep real credentials and sensitive incident data out of the simulator.
The local Compose observability UIs are bound to loopback and need separate
protection if deployed remotely. The dependency audit covers known
Python-package advisories. Image and OS vulnerability scanning are outside
this setup. [uv audit reference](https://docs.astral.sh/uv/reference/cli/#uv-audit)
