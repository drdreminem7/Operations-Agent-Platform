# Fault injection

The dedicated tests use temporary PostgreSQL databases, a mock HTTP
transport, loopback sockets, and child processes started by the tests.
The suite leaves the running API, worker, and PostgreSQL service available.

```bash
docker compose up -d --wait db
AI_OPS_TEST_DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:55432/ai_ops \
  uv run pytest -q tests/integration/faults
```

The database role needs permission to create temporary databases and terminate
its own test connections. The process tests run on macOS and Linux and use
signals and inherited loopback sockets.

| Injected fault | Expected behavior |
| --- | --- |
| Model transport timeout or slow reply | Enforce the deadline, persist `TIMEOUT`, and stop before tool dispatch. |
| Model HTTP 429 or 500 | Persist `RATE_LIMITED` or `PROVIDER_ERROR`; end the run as `FAILED`. |
| Malformed or empty structured reply | Record `INVALID_DECISION` or `INVALID_RESPONSE`; dispatch no action. |
| Tool timeout | Retries share one journal ID; exhaustion records the failure. |
| Tool connection error | Save a sanitized `INTERNAL_ERROR` and fail verification. |
| Malformed or partial tool response | Reject it with `INVALID_OUTPUT` and persist the failed tool result. |
| Exception after an uncommitted simulator write | Roll back the savepoint and retain the prior deployment and revision. |
| PostgreSQL connection unavailable | Liveness remains healthy; readiness returns HTTP 503. |
| Loopback model connection drops | Persist `CONNECTION_ERROR`; dispatch no tool. |
| PostgreSQL terminates an idle pooled connection | The next checkout reconnects using the pool's pre-ping. |
| Worker process killed after a lease commits | A replacement waits for expiry and advances the run once. |
| API process killed after a rollback commits | A fresh app reuses the saved execution ID and result, consumes the approval, and verifies recovery. The simulator revision stays at one. |
| Concurrent duplicate steps or approvals | One request succeeds; its duplicate receives HTTP 409. |
| Resume after a terminal state | HTTP 409; no state or effect is repeated. |

The process tests wait until the child reaches the targeted commit boundary
before sending the signal. Their assertions inspect the saved records after
replacement. The rollback test covers PostgreSQL-backed writes whose effect
and journal result share a transaction. An external system would need its
own idempotency or reconciliation mechanism.

The dedicated suite passed 17 tests locally. It covers these controlled
failure points. It does not model a regional outage, Byzantine storage, or
failures from third-party tools.
