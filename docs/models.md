# Model Providers

## Provider boundary

ModelProvider.generate_decision accepts application-owned ModelRequest values and
returns ModelResponse values. No HTTPX response or provider-specific envelope
reaches the engine. MockModelProvider wraps the original deterministic rules.
OpenAIModelProvider calls the Responses API through HTTPX, with no automatic retry
or fallback. HTTPX is now a runtime dependency.

The default is mock. New runs optionally select mock or openai. Provider, model
name, and reasoning effort are saved on the run; changes to server defaults do
not silently change existing runs. Old runs migrate as mock/deterministic-v1/none.

## Requests and decisions

Each PLAN reconstructs the incident snapshot and evidence, then supplies current
state, remaining step budget, read-only tool definitions, constraints, and the
output schema. Evidence is labelled untrusted data. Credentials and configuration
internals are excluded. Do not put real credentials into incident descriptions
or logs: those fields are included in prompts and persisted for inspection.

The adapter calls POST https://api.openai.com/v1/responses with store=false and
strict JSON Schema through text.format. Tool names are enumerated, extra fields
are forbidden, all properties are required, and escalation uses null tool fields.
Tool argument branches come from registered input schemas. Optional input fields
become required in the cloud schema; their defaults remain in tool definitions.

The application revalidates returned decisions. They may CALL_TOOL or ESCALATE,
but cannot choose states or execute code. Requests are checked for known tools,
valid arguments, read-only metadata, and incident service scope. The executor
rechecks its restrictions during action execution. Richer policy is Milestone 6.

Malformed JSON, prose, missing fields, invalid enums, reasons over 2000 characters,
unknown tools, invalid arguments, and prohibited operations fail the run. Refusals,
incomplete responses, rate limits, authentication errors, connection failures,
and timeouts receive stable error codes. Raw HTTP error bodies and authorization
headers are not saved. Unexpected internal errors receive generic messages.

## Call history

Migration 0004 creates model_calls and adds provider metadata to agent_runs.
The model-call record and planning transition commit together.
GET /runs/{id}/model-calls returns:

- Provider, requested model, linked run and step IDs.
- Prompt data, instructions, and output schema.
- Normalized response, response ID, and actual model when available.
- Validated decision or sanitized error.
- Input, output, cached-input, and reasoning token counts when reported.
- Latency measured with a monotonic clock.

Unknown token counts are null, including all mock counts. Reasoning tokens are
part of output tokens, not an additional total. Dollar-cost estimates are not
invented; price configuration and cost reporting are deferred. Retained invalid
output text is capped at 16000 characters. Prompt context compaction is not yet
implemented; existing run and tool limits bound the initial scenarios.

## Configuration

| Variable | Default | Meaning |
| --- | --- | --- |
| AI_OPS_MODEL_PROVIDER | mock | Default for new runs |
| AI_OPS_MODEL_NAME | gpt-6-luna | Cloud model |
| AI_OPS_MODEL_REASONING_EFFORT | low | Reasoning effort |
| AI_OPS_MODEL_TIMEOUT_SECONDS | 30 | Total deadline, at most 60 seconds |
| AI_OPS_MODEL_MAX_OUTPUT_TOKENS | 2048 | Output budget, including reasoning |
| AI_OPS_OPENAI_API_KEY | unset | Cloud credential |

Settings load from environment or a local .env file. The key uses SecretStr.
An explicit openai run returns 503 if unconfigured. An openai global default
without a key fails startup validation. Account/model access can still cause
provider errors. The model name is configurable without changing code.

## Credential-free demonstration

```bash
docker compose up --build -d --wait
uv run python scripts/demo_run.py --provider mock
```

The original deterministic flow remains available, with model-call history for
every planning decision. Ordinary integration tests explicitly use mock with no
key; cloud tests use an HTTPX mocked transport and cannot bill OpenAI.

## Enable live cloud decisions

In zsh, enter the key without echoing its value or saving it in shell history:

```bash
read -s 'AI_OPS_OPENAI_API_KEY?OpenAI API key: '
export AI_OPS_OPENAI_API_KEY
docker compose up --build -d --force-recreate --wait api
uv run python scripts/demo_run.py --provider openai
```

Compose passes the exported key to the recreated API container. This command
explicitly chooses openai for one new run and leaves mock as the server default.
The printed model-calls URL shows saved prompts, usage, latency, and decisions.
To make cloud the default, also export AI_OPS_MODEL_PROVIDER=openai before
recreating the API. Keep credentials local and out of Git/chat. A plain container
restart does not pick up changed exported environment values.

Cloud runs may choose a different tool order or escalate early. The step budget
and per-call output limit bound the current demo, but a dollar-denominated budget
controller is not yet implemented. Inspect saved failure codes before retrying.

## Crash and billing limits

The run transaction and lock remain held during model calls. A request may have
been processed and billed even if the client times out or persistence fails.
The transaction can roll back, but external billing cannot. Manually repeating
the step may make another billed request. Committed decisions are reused as the
run advances. There is no automatic retry or fallback. Durable model-call
recovery remains future work; see failure-model.md.

## Official references

- [Structured outputs](https://developers.openai.com/api/docs/guides/structured-outputs)
- [GPT-6 Luna](https://developers.openai.com/api/docs/models/gpt-6-luna)

API wiring was checked against official OpenAI documentation. HTTP-contract tests
run locally; a live smoke test requires a configured key and model access.
