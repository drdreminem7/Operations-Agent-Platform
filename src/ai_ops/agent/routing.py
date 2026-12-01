from dataclasses import dataclass

from ai_ops.domain.model_routing import ModelRates, ModelTarget, RouteName, RoutingRules
from ai_ops.domain.runs import AgentContext
from ai_ops.models.base import ModelErrorCode, ModelRequest, ModelResponse
from ai_ops.models.providers import ModelProviders
from ai_ops.persistence.models import AgentRun

TRANSIENT = frozenset(
    {
        ModelErrorCode.TIMEOUT,
        ModelErrorCode.RATE_LIMITED,
        ModelErrorCode.PROVIDER_ERROR,
        ModelErrorCode.CONNECTION_ERROR,
        ModelErrorCode.NOT_CONFIGURED,
    }
)


@dataclass(frozen=True)
class Route:
    name: RouteName
    target: ModelTarget


def choose_routes(run: AgentRun, context: AgentContext) -> tuple[Route, Route | None]:
    policy = RoutingRules.model_validate(run.routing_json or {})
    fast = ModelTarget.model_validate(
        {
            "provider": run.model_provider,
            "model_name": run.model_name,
            "reasoning_effort": run.reasoning_effort,
            "rates": policy.fast_rates,
        }
    )
    if run.routing_json is None:
        return Route("fixed", fast), None
    difficult = bool(context.evidence) and (
        context.incident.severity == "SEV1"
        or any(
            item.status == "SUCCEEDED"
            and item.tool_name == "get_service_health"
            and item.output is not None
            and item.output.get("status") != "healthy"
            for item in context.evidence
        )
    )
    primary = (
        Route("strong", policy.strong)
        if difficult and policy.strong
        else Route("fast", fast)
    )
    fallback = policy.fallback
    if fallback is None or (fallback.provider, fallback.model_name) == (
        primary.target.provider,
        primary.target.model_name,
    ):
        return primary, None
    return primary, Route("fallback", fallback)


def estimate(
    rates: ModelRates | None, input_tokens: int | None, output_tokens: int | None
) -> float | None:
    return rates.estimate(input_tokens, output_tokens) if rates else None


class ConfiguredProvider:
    def __init__(self, providers: ModelProviders, name: str) -> None:
        self.providers = providers
        self.name = name

    async def generate_decision(self, request: ModelRequest) -> ModelResponse:
        return await self.providers.get(self.name).generate_decision(request)
