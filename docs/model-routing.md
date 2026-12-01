# Model routing

Runs use the fixed provider by default. To opt in, set
`"model_routing": "adaptive"` when creating a run. Configure extra routes with
`AI_OPS_MODEL_ROUTING`. The app snapshots the route rules with the run so
a replacement worker uses the same model targets.

| Route | Selection |
| --- | --- |
| Fixed | Use the run's provider and model on every planning step. |
| Fast | Use the run's configured starting provider for the first decision and for straightforward planning. |
| Strong | Use the configured target after degraded health evidence or after evidence exists on a SEV1 incident. |
| Fallback | Try a different configured target once after a timeout, connection problem, provider error, rate limit, or missing provider configuration. |

The primary and fallback attempts share one planning step. Each has its
own saved route, provider, model, attempt number, outcome, duration, and
usage. Input validation, service scope, and policy are applied to each
proposal. A denied or invalid decision never triggers fallback. Both
attempts consume the model-call budget, and the engine checks the time
and estimated-cost limits before a second attempt.

Set `rates` on a target and `fast_rates` for the fast route to estimate cost
from the reported input and output tokens. Rates are USD per million
tokens. A missing rate or token count yields an unknown cost. The cap
uses the estimate available before the next request, so one call can
take its estimate over the cap.

## Compare fixed and adaptive on the same fixtures

This example uses two names for the deterministic mock implementation to
exercise the route selection and evaluation without paid model calls.

```bash
docker compose up -d --wait db
uv run python -m ai_ops.evaluation.cli --output /tmp/ai-ops-fixed.json
AI_OPS_MODEL_ROUTING='{"strong":{"provider":"mock","model_name":"deterministic-strong"}}' \
  uv run python -m ai_ops.evaluation.cli --routing adaptive --output /tmp/ai-ops-adaptive.json
uv run python -m ai_ops.evaluation.compare /tmp/ai-ops-fixed.json /tmp/ai-ops-adaptive.json
```

The report's `model_routes` section includes attempt counts, per-attempt
success rate, mean latency, and cost when available. Run-level success
comes from the expected incident outcomes. To inspect an individual
run, use `GET /runs/{run_id}/model-calls`. The four routing integration
cases cover switching to a strong model, successful fallback, policy
denial, and a model-call budget that prevents a second request.

The offline comparison produced the same outcomes and tool counts in both
modes. Fixed routing recorded 56 model attempts. Adaptive routing split
those into 20 fast and 36 strong attempts. One comparison run while vLLM
was active exceeded the p95 threshold; a comparison with inference stopped
passed. Treat host timing as workload-specific. Aggregate cost omits
injected model responses, while their per-attempt data remains inspectable.

A checkout comparison also used the real local `qwen3:4b` Ollama model as
the strong route. The fast mock performed the first decision. Ollama
handled six subsequent decisions, and the run escalated with an unknown
diagnosis after six reads. No approval or write occurred. That fixture
therefore favored the fixed mock's approved and verified rollback.
