import httpx
import pytest

from ai_ops.api.app import create_app
from ai_ops.config import Settings
from ai_ops.domain.budgets import RunBudget
from ai_ops.domain.model_routing import ModelRates, ModelTarget, RoutingRules
from ai_ops.domain.runs import AgentDecision
from ai_ops.models.base import (
    ModelErrorCode,
    ModelProvider,
    ModelProviderError,
    ModelRequest,
    ModelResponse,
    TokenUsage,
)
from ai_ops.models.mock import MockModelProvider
from ai_ops.models.providers import ModelProviders
from ai_ops.persistence.database import Database
from tests.integration.test_runs import finish

pytestmark = pytest.mark.integration
RATES = ModelRates(input_per_million=2, output_per_million=4)


class Probe:
    def __init__(self, provider: str, fault: str | None) -> None:
        self.provider = provider
        self.fault = fault

    async def generate_decision(self, request: ModelRequest) -> ModelResponse:
        if self.provider == "mock" and self.fault == "timeout":
            raise ModelProviderError(
                ModelErrorCode.TIMEOUT, "Simulated fast provider timeout"
            )
        if self.provider == "mock" and self.fault == "policy":
            text = AgentDecision(
                decision_type="CALL_TOOL",
                reason="Policy boundary",
                tool_name="get_service_health",
                tool_arguments={"service_name": "wrong-service"},
            ).model_dump_json()
            return ModelResponse(output_text=text)
        response = await MockModelProvider().generate_decision(request)
        return response.model_copy(
            update={"usage": TokenUsage(input_tokens=100, output_tokens=20)}
        )


class Providers(ModelProviders):
    def __init__(self, settings: Settings, fault: str | None) -> None:
        super().__init__(settings)
        self.fault = fault

    def get(self, name: str) -> ModelProvider:
        return Probe(name, self.fault)


@pytest.mark.parametrize(
    ("fault", "cap", "service", "state", "routes"),
    [
        (
            None,
            20,
            "checkout-api",
            "AWAITING_APPROVAL",
            ["fast", "strong", "strong", "strong"],
        ),
        ("timeout", 20, "payment-service", "RESOLVED", ["fast", "fallback"]),
        ("policy", 20, "payment-service", "FAILED", ["fast"]),
        ("timeout", 1, "payment-service", "ESCALATED", ["fast"]),
    ],
)
async def test_routing_is_audited_and_bounded(
    database_url: str,
    fault: str | None,
    cap: int,
    service: str,
    state: str,
    routes: list[str],
) -> None:
    settings = Settings(
        environment="test",
        model_provider="mock",
        operator_token=None,
        approver_token=None,
        run_budget=RunBudget(max_model_calls=cap),
        model_routing=RoutingRules(
            fast_rates=RATES,
            strong=ModelTarget(
                provider="ollama", model_name="isolated-strong", rates=RATES
            ),
            fallback=ModelTarget(
                provider="ollama", model_name="isolated-fallback", rates=RATES
            ),
        ),
    )
    database = Database(database_url)
    app = create_app(settings, database, Providers(settings, fault))
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client,
    ):
        incident = (
            (
                await client.post(
                    "/incidents",
                    json={
                        "title": "Routing fixture",
                        "service": service,
                        "severity": "SEV2",
                        "description": "Use deterministic provider probes",
                        "started_at": "2026-11-12T08:00:00Z",
                    },
                )
            )
            .raise_for_status()
            .json()
        )
        run = (
            (
                await client.post(
                    f"/incidents/{incident['id']}/runs",
                    json={"model_routing": "adaptive"},
                )
            )
            .raise_for_status()
            .json()
        )
        final = await finish(client, run)
        assert final["current_state"] == state
        calls = (
            (await client.get(f"/runs/{run['id']}/model-calls"))
            .raise_for_status()
            .json()
        )
        assert [call["route"] for call in calls] == routes
        if fault == "timeout" and cap > 1:
            assert [call["attempt"] for call in calls] == [1, 2]
            assert calls[0]["step_id"] == calls[1]["step_id"]
            assert calls[0]["error_json"]["code"] == "TIMEOUT"
            assert calls[1]["estimated_cost_usd"] == pytest.approx(0.00028)
        if fault == "policy":
            assert calls[0]["error_json"]["code"] == "INVALID_ARGUMENTS"
