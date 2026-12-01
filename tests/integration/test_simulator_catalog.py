from sqlalchemy import select

from ai_ops.persistence.database import Database
from ai_ops.persistence.models import SimulatorService
from ai_ops.simulator.catalog import Scenario, build_scenario


async def test_named_simulator_state_is_independent_and_persistent(
    database_url: str,
) -> None:
    database = Database(database_url)
    try:
        baseline = build_scenario(Scenario.BAD_DEPLOYMENT, database.session_factory)
        outage = build_scenario(Scenario.DOWNSTREAM_FAILURE, database.session_factory)

        bad_deployment = await baseline.get_service("checkout-api")
        dependency_failure = await outage.get_service("checkout-api")
        assert bad_deployment.health.telemetry is None
        assert dependency_failure.health.telemetry is not None
        assert dependency_failure.health.healthy_instances == 3
        assert any(
            item.service_name == "payment-service" and item.error_rate > 0.3
            for item in dependency_failure.health.telemetry.dependencies
        )
        await outage.restart_service("checkout-api")
        second = build_scenario(Scenario.DOWNSTREAM_FAILURE, database.session_factory)
        assert (await second.get_service("checkout-api")).restart_count == 1
        assert (await baseline.get_service("checkout-api")).restart_count == 0
        async with database.session_factory() as session:
            keys = set(await session.scalars(select(SimulatorService.service_name)))
        assert keys == {"checkout-api", "downstream-failure:checkout-api"}
    finally:
        await database.dispose()
