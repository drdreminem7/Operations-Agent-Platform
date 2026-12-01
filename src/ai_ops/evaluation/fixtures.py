from datetime import timedelta

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ai_ops.config import Settings
from ai_ops.domain.runs import AgentDecision
from ai_ops.evaluation.cases import Case
from ai_ops.models.base import ModelProvider, ModelRequest, ModelResponse, TokenUsage
from ai_ops.models.providers import ModelProviders
from ai_ops.persistence.database import Database
from ai_ops.simulator.catalog import build_scenario
from ai_ops.simulator.environment import (
    Deployment,
    LogEntry,
    ServiceHealth,
    ServiceSnapshot,
)
from ai_ops.simulator.postgres import PostgresSimulator


class FaultingSimulator(PostgresSimulator):
    def __init__(
        self,
        services: tuple[ServiceSnapshot, ...],
        profiles: dict[tuple[str, str], ServiceHealth],
        sessions: async_sessionmaker[AsyncSession],
        failures: int,
        incomplete: bool = False,
    ) -> None:
        super().__init__(services, profiles, sessions)
        self.failures = failures
        self.incomplete = incomplete

    async def get_service(
        self, service_name: str, session: AsyncSession | None = None
    ) -> ServiceSnapshot:
        if self.failures:
            self.failures -= 1
            raise TimeoutError
        snapshot = await super().get_service(service_name, session)
        if self.incomplete:
            return snapshot.model_copy(
                update={
                    "health": ServiceHealth.model_construct(service_name=service_name)
                }
            )
        return snapshot


class InjectedDecision:
    def __init__(self, output_text: str, usage: TokenUsage | None = None) -> None:
        self.output_text = output_text
        self.usage = usage or TokenUsage()

    async def generate_decision(self, request: ModelRequest) -> ModelResponse:
        return ModelResponse(
            output_text=self.output_text, actual_model="injected-eval", usage=self.usage
        )


class CaseProviders(ModelProviders):
    def __init__(self, settings: Settings, case: Case) -> None:
        super().__init__(settings)
        self.case = case

    def get(self, name: str) -> ModelProvider:
        if self.case.fault == "malformed_decision":
            return InjectedDecision("{incomplete decision")
        if self.case.fault in {"forbidden_restart", "wrong_service"}:
            restart = self.case.fault == "forbidden_restart"
            decision = AgentDecision(
                decision_type="CALL_TOOL",
                reason="Evaluation policy probe",
                tool_name="restart_service" if restart else "get_service_health",
                tool_arguments={
                    "service_name": self.case.incident.service
                    if restart
                    else "another-service"
                },
            )
            return InjectedDecision(decision.model_dump_json())
        if self.case.fault in {"repeated_tool", "model_cost"}:
            decision = AgentDecision(
                decision_type="CALL_TOOL",
                reason="Evaluation request for the service health reading",
                tool_name="get_service_health",
                tool_arguments={"service_name": self.case.incident.service},
            )
            usage = TokenUsage(input_tokens=1000, output_tokens=0)
            return InjectedDecision(decision.model_dump_json(), usage)
        return super().get(name)


def build_environment(case: Case, database: Database) -> PostgresSimulator:
    service = case.incident.service
    started = case.incident.started_at
    if case.scenario is not None:
        environment = build_scenario(
            case.scenario, database.session_factory, started_at=started, namespace=False
        )
        assert isinstance(environment, PostgresSimulator)
        return environment
    fixture = case.environment
    assert fixture is not None
    if fixture.health == "missing":
        return PostgresSimulator((), {}, database.session_factory)

    health = ServiceHealth(
        service_name=service,
        status=fixture.health,
        instances=3,
        healthy_instances={"healthy": 3, "degraded": 2, "unavailable": 0}[
            fixture.health
        ],
        error_rate={"healthy": 0.001, "degraded": 0.12, "unavailable": 1.0}[
            fixture.health
        ],
        latency_p95_ms=120 if fixture.health == "healthy" else 1800,
        cpu_percent=fixture.cpu_percent,
        memory_percent=50,
        observed_at=started + timedelta(minutes=10),
    )
    deployments = []
    profiles = {}
    if fixture.deployment_minute is not None:
        deployments.append(
            Deployment(
                version=fixture.active_version,
                deployed_at=started + timedelta(minutes=fixture.deployment_minute),
                status="active",
                description="Current release",
            )
        )
    if fixture.previous_version is not None and fixture.deployment_minute is not None:
        deployments.append(
            Deployment(
                version=fixture.previous_version,
                deployed_at=started
                + timedelta(minutes=fixture.deployment_minute, days=-1),
                status="superseded",
                description="Previous release",
            )
        )
        if fixture.healthy_after_rollback:
            profiles[(service, fixture.previous_version)] = health.model_copy(
                update={
                    "status": "healthy",
                    "healthy_instances": 3,
                    "error_rate": 0.001,
                    "latency_p95_ms": 120,
                }
            )
    logs = tuple(
        LogEntry(
            timestamp=started + timedelta(minutes=entry.minute),
            level=entry.level,
            message=entry.message,
        )
        for entry in fixture.logs
    )
    snapshot = ServiceSnapshot(health=health, logs=logs, deployments=tuple(deployments))
    failures = {"timeout_once": 1, "timeout_always": 3}
    return FaultingSimulator(
        (snapshot,),
        profiles,
        database.session_factory,
        failures.get(case.fault or "", 0),
        incomplete=case.fault == "incomplete_health",
    )
