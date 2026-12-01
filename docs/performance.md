# Performance baseline

Run the benchmark from the repository root with the local PostgreSQL service
running. The script creates and removes a temporary database. It records
machine metadata, concurrency, percentile latencies, throughput, Python
CPU and peak memory, and PostgreSQL activity counters.

```bash
docker compose up -d --wait db
uv run python scripts/benchmark.py --samples 240 --runs 24 --output /tmp/ai-ops-performance.json
uv run python scripts/benchmark.py --context-only --samples 1200 --concurrency 1
uv run python scripts/benchmark.py --samples 24 --runs 4 --ollama-runs 4
```

The measured host was a MacBookPro18,3 with macOS 14.8.5, arm64, ten logical
CPUs, and 16 GiB RAM. PostgreSQL 17.12 ran in Docker Desktop. FastAPI was
measured through an in-process ASGI client. That includes middleware and
routing and excludes an HTTP socket or reverse proxy. Background tests
used the real database queue and worker. The mock fixture used
`payment-service` for repeated healthy runs and `checkout-api` for
a single approval and rollback. The harness warms up each timed operation.

## Control plane

These are the post-change results with two concurrent requests or worker
slots. Each control-plane row uses 240 samples, plus a warmup.

| Operation | p50 ms | p95 ms | p99 ms | Operations/s |
| --- | ---: | ---: | ---: | ---: |
| `GET /tools` | 4.85 | 5.78 | 8.92 | 401 |
| PostgreSQL `SELECT 1` through the pool | 2.54 | 3.90 | 13.82 | 680 |
| HTTP advance from NEW to TRIAGE | 7.26 | 9.17 | 11.08 | 270 |
| In-memory registry and executor health call | 0.023 | 0.026 | 0.033 | 42,268 |
| Background mock healthy run, 24 runs | 176.27 | 201.64 | 213.60 | 11.34 |

Python used 4.21 CPU seconds and peaked at 84.8 MiB RSS over the full mock
benchmark. PostgreSQL's snapshot showed 1,165 additional commits, 2,683
rollbacks, 34,009 shared buffer hits, 20 block reads, and about 1.27 MiB of
database growth. Read-only SQLAlchemy sessions account for many rollbacks
as their transactions close. The snapshots sample completed activity and
can lag the latest writes. They do not measure server CPU saturation.

## End-to-end AI and approval time

The checkout run took about 591 ms after creation. Its active work was
354 ms, and the approval window including the scripted 200 ms delay and
the approve request was 237 ms. A human-operated approval would introduce
a different wait.

Local Ollama with `qwen3:4b` resolved four measured healthy runs with one
worker slot. Warm end-to-end p50 was 2.18 s, p95 and p99 were 2.25 s, and
throughput was 0.46 runs/s. The four samples are too few to characterize
a latency tail. Recorded Ollama model calls, including the first cold
call, had a 1.93 s median and a 10.58 s maximum. Persisted tool executions
in that benchmark had a 2.48 ms median and a 7.92 ms maximum. Model runtime
dominated that particular workload. The benchmark makes no cloud calls.

## Experiment — Context reconstruction

- **Before.** Each planning or verification context query fetched and
  materialized every ordered history row, then discarded transitions that
  did not carry tool evidence. The test run had 90 history rows and 11
  evidence records.
- **Hypothesis.** Filtering the evidence in SQL and projecting its JSON
  payload should reduce row materialization and Python work.
- **Change.** `RunRepository.context()` selects only the evidence-bearing
  payloads in sequence order. The history endpoint still loads the complete
  timeline.
- **After.** PostgreSQL returned 11 rows for a context read instead of 90.
  Both versions reconstructed the same 11 ordered evidence records. A separate
  `cProfile` run with 400 measured reads recorded 36,181 SQLAlchemy ORM row
  materializations before the change and one after it. The remaining row is
  the benchmark's initial run lookup.

| Targeted context benchmark, 1,200 reads and concurrency 1 | Before | After |
| --- | ---: | ---: |
| p50 | 3.76 ms | 4.07 ms |
| p95 | 7.00 ms | 6.98 ms |
| p99 | 10.26 ms | 8.83 ms |
| Throughput | 226 reads/s | 231 reads/s |
| Python CPU | 2.27 s | 2.07 s |

**Interpretation.** The narrower read lowered tracked Python CPU and moved
fewer rows. The median rose in this sample, the p95 was flat, and the
full mock worker throughput remained about 11.3 runs/s. The data supports
keeping the simpler query. It does not show a reliable overall speedup.

**Tradeoff.** The repository's context query must stay aligned with the
step types that carry tool evidence. The full history query still serves
audit and client views. This synthetic history represents a long run.
Short runs with few transitions have less work to save.
