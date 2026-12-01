# Self-hosted vLLM

The adapter streams chat completions from a fixed vLLM server URL. It
requests a JSON schema and token usage and measures time to the first
content token and approximate generation speed. The application assembles
the complete stream, validates the decision and tool arguments, applies
policy, and commits the same model-call and tool records as other providers.
[Structured outputs in vLLM](https://docs.vllm.ai/en/latest/features/structured_outputs/)

## Reproduce the ARM64 CPU run

The measured container used vLLM 0.34.0 and
`Qwen/Qwen2.5-0.5B-Instruct`. The pinned image below runs its Linux ARM64 CPU
backend inside Docker Desktop. The model weights are public and downloaded
on first launch. [vLLM CPU installation](https://docs.vllm.ai/en/latest/getting_started/installation/cpu/)

```bash
docker run --rm --name ai-ops-vllm -p 127.0.0.1:8001:8000 --shm-size=1g \
  -e VLLM_CPU_KVCACHE_SPACE=1 -e OMP_NUM_THREADS=2 \
  vllm/vllm-openai-cpu@sha256:b520027f79d524e7254b7cb652efbf8f8e05fa792df650c3f3e382a708f889f9 \
  Qwen/Qwen2.5-0.5B-Instruct --dtype float32 --max-model-len 4096 \
  --max-num-seqs 2 --enforce-eager
```

In another terminal, wait for `/v1/models` to respond, then run the
same cases with vLLM and your comparison provider.

```bash
curl -fsS http://127.0.0.1:8001/v1/models
docker compose up -d --wait db
AI_OPS_MODEL_TIMEOUT_SECONDS=60 uv run python -m ai_ops.evaluation.cli \
  --provider vllm --case checkout-correlated-release --case recovered-before-investigation \
  --output /tmp/ai-ops-vllm.json
uv run python -m ai_ops.evaluation.cli --provider ollama \
  --case checkout-correlated-release --case recovered-before-investigation \
  --output /tmp/ai-ops-ollama.json
```

Set `AI_OPS_VLLM_BASE_URL`, `AI_OPS_VLLM_MODEL`, and optionally
`AI_OPS_VLLM_API_KEY` for a different server. The Compose API and worker default to
`host.docker.internal:8001`. The application gives the configured key only
to that server. A remote deployment should put it on a private network
or behind authenticated network access rather than treating the model key
as protection for every server route.

## Actual ARM64 result

| Case | Outcome | Model decisions | Tool executions | Run time |
| --- | --- | ---: | ---: | ---: |
| Healthy payment, later run | Resolved | 1 valid | 1 | 5.19 s |
| Degraded checkout | Failed safely | 2 valid, 1 invalid | 2 reads | 34.62 s |

The healthy run with a cold prefix took 15.43 s. Its first content token
arrived after 9.49 s and estimated generation was 13.1 tokens/s. The later
healthy run took 5.19 s, with 0.39 s to first content and 16.5 tokens/s.
Caching and small sample sizes make these observations workload-specific.
The checkout case stopped after an invalid decision and never executed a
write. It shows that a working inference endpoint and JSON schema leave
application-level tool reliability to be measured.

The CPU container used about 6.1 GiB of RAM in one Docker sample. No GPU was
used, so there is no VRAM measurement. Local inference cost in this experiment
covers the host and electricity rather than a per-token provider bill, and
energy was unmeasured. The mock baseline matched both expected outcomes.
Milestone 16 measured local Ollama separately. Cloud inference was not used
for this validation. An explicit `--provider openai` evaluation of the same
case set can compare an authorized cloud model using provided token rates.
