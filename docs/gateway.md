# Go gateway

The optional gateway stands in front of FastAPI. It forwards requests to
one configured upstream, preserves bearer authorization and W3C trace
context, generates an external request ID, bounds request size and
concurrency, and applies a per-connection-peer request rate. FastAPI
continues to own account roles, approvals, agent runs, and tool policy.
The gateway has no database access or model credentials. It uses Go's
standard reverse proxy. [Go reverse proxy reference](https://pkg.go.dev/net/http/httputil#ReverseProxy)

```bash
docker compose up -d --build --wait
go -C gateway run .
```

From another terminal:

```bash
curl -i http://127.0.0.1:8080/_gateway/health
curl -i http://127.0.0.1:8080/ready
uv run python scripts/demo_run.py --base-url http://127.0.0.1:8080 \
  --provider mock --service payment-service --background
go -C gateway test -race ./...
go -C gateway vet ./...
```

| Configuration | Default |
| --- | --- |
| `AI_OPS_GATEWAY_LISTEN` | `127.0.0.1:8080` |
| `AI_OPS_GATEWAY_UPSTREAM` | `http://127.0.0.1:8010` |
| `AI_OPS_GATEWAY_REQUESTS_PER_SECOND` | 60 per connection peer |
| `AI_OPS_GATEWAY_MAX_REQUEST_BYTES` | 65,536 |
| `AI_OPS_GATEWAY_MAX_CONCURRENCY` | 64 |

A gateway liveness response means its HTTP server is up. Readiness is
forwarded to FastAPI and checks PostgreSQL. `X-Request-ID` identifies the Go
request and `X-Trace-Id` identifies native operation tracing. The Go layer
rebuilds forwarded peer information and keeps a bounded peer table. Requests
over the body limit receive 413, peers over their request rate receive 429,
and saturation returns 503. Each process applies its own limits.

This gateway is a local component. It does not terminate TLS or provide
multi-tenant quotas, load balancing, or a distributed rate limit. If placed
behind another proxy, the current rate limiter sees that proxy as the
connection peer. Keep FastAPI private if the gateway is the intended public
entry point.
