from datetime import UTC, datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ai_ops.simulator.environment import (
    Deployment,
    LogEntry,
    ServiceHealth,
    ServiceSnapshot,
    SimulatorEnvironment,
)
from ai_ops.simulator.postgres import PostgresSimulator

SCENARIO_TIME = datetime(2026, 11, 12, 8, 10, tzinfo=UTC)


def deployment_health(service_name: str, *, degraded: bool) -> ServiceHealth:
    return ServiceHealth(
        service_name=service_name,
        status="degraded" if degraded else "healthy",
        instances=3,
        healthy_instances=2 if degraded else 3,
        error_rate=0.12 if degraded else 0.001,
        latency_p95_ms=1800 if degraded else 120,
        cpu_percent=78 if degraded else 25,
        memory_percent=62 if degraded else 40,
        observed_at=SCENARIO_TIME,
    )


def build_bad_deployment_environment(
    sessions: async_sessionmaker[AsyncSession] | None = None,
) -> SimulatorEnvironment:
    services = []
    for service_name in (
        "api-gateway",
        "checkout-api",
        "payment-service",
        "inventory-service",
        "postgres",
        "redis",
        "worker-service",
    ):
        degraded = service_name == "checkout-api"
        services.append(
            ServiceSnapshot(
                health=deployment_health(service_name, degraded=degraded),
                logs=(
                    LogEntry(
                        timestamp=SCENARIO_TIME - timedelta(minutes=15),
                        level="INFO",
                        message="Service operating normally; p95 latency 220ms",
                    ),
                    LogEntry(
                        timestamp=SCENARIO_TIME - timedelta(minutes=8),
                        level="ERROR" if degraded else "INFO",
                        message=(
                            "Database query timeout after deployment v42"
                            if degraded
                            else "Requests completed normally"
                        ),
                    ),
                    LogEntry(
                        timestamp=SCENARIO_TIME - timedelta(minutes=5),
                        level="ERROR" if degraded else "INFO",
                        message=(
                            "Database query timeout; p95 latency 1800ms"
                            if degraded
                            else "Health check passed"
                        ),
                    ),
                ),
                deployments=(
                    Deployment(
                        version="v42" if degraded else "v12",
                        deployed_at=SCENARIO_TIME
                        - timedelta(minutes=18 if degraded else 120),
                        status="active",
                        description="Checkout query change"
                        if degraded
                        else "Routine release",
                    ),
                    Deployment(
                        version="v41" if degraded else "v11",
                        deployed_at=SCENARIO_TIME - timedelta(days=1),
                        status="superseded",
                        description="Previous stable release",
                    ),
                ),
            )
        )
    profiles = {
        ("checkout-api", "v42"): deployment_health("checkout-api", degraded=True),
        ("checkout-api", "v41"): deployment_health("checkout-api", degraded=False),
    }
    if sessions is not None:
        return PostgresSimulator(tuple(services), profiles, sessions)
    return SimulatorEnvironment(tuple(services), profiles)
