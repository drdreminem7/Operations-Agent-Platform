from datetime import timedelta

import pytest

from ai_ops.simulator.scenarios import SCENARIO_TIME
from ai_ops.tools.base import ToolErrorCode
from ai_ops.tools.bootstrap import build_tool_executor


async def test_health_is_deterministic_and_distinguishes_services() -> None:
    executor = build_tool_executor()
    first = await executor.execute(
        "get_service_health", {"service_name": "checkout-api"}
    )
    second = await executor.execute(
        "get_service_health", {"service_name": "checkout-api"}
    )
    healthy = await executor.execute(
        "get_service_health", {"service_name": "payment-service"}
    )
    assert first.output == second.output
    assert first.output is not None and healthy.output is not None
    assert first.output["status"] == "degraded"
    assert healthy.output["status"] == "healthy"
    assert first.output["latency_p95_ms"] == 1800


def log_arguments() -> dict[str, object]:
    return {
        "service_name": "checkout-api",
        "query": "TIMEOUT",
        "start_time": (SCENARIO_TIME - timedelta(minutes=10)).isoformat(),
        "end_time": SCENARIO_TIME.isoformat(),
        "limit": 1,
    }


async def test_logs_filter_case_insensitively_and_report_truncation() -> None:
    result = await build_tool_executor().execute("search_logs", log_arguments())
    assert result.status == "SUCCEEDED"
    assert result.output is not None
    assert result.output["count"] == 1
    assert result.output["truncated"] is True
    entries = result.output["entries"]
    assert isinstance(entries, list)
    assert "1800ms" in entries[0]["message"]


async def test_log_time_boundaries_are_inclusive() -> None:
    timestamp = (SCENARIO_TIME - timedelta(minutes=5)).isoformat()
    result = await build_tool_executor().execute(
        "search_logs",
        {**log_arguments(), "start_time": timestamp, "end_time": timestamp},
    )
    assert result.output is not None
    assert result.output["count"] == 1
    assert result.output["truncated"] is False


async def test_log_search_without_matches_returns_empty_output() -> None:
    result = await build_tool_executor().execute(
        "search_logs", {**log_arguments(), "query": "does not exist"}
    )
    assert result.output is not None
    assert result.output["entries"] == []
    assert result.output["count"] == 0
    assert result.output["truncated"] is False


@pytest.mark.parametrize(
    "change",
    [
        {"start_time": "2026-11-12T08:20:00Z"},
        {"start_time": "2026-11-12T08:00:00"},
        {"limit": 0},
        {"limit": 201},
        {"limit": True},
        {"permission_level": "ADMIN"},
    ],
)
async def test_invalid_log_input_is_rejected(change: dict[str, object]) -> None:
    result = await build_tool_executor().execute(
        "search_logs", {**log_arguments(), **change}
    )
    assert result.error is not None
    assert result.error.code == ToolErrorCode.INVALID_ARGUMENTS


async def test_deployments_are_newest_first_and_bounded() -> None:
    result = await build_tool_executor().execute(
        "get_recent_deployments", {"service_name": "checkout-api", "limit": 1}
    )
    assert result.output is not None
    assert result.output["deployments"] == [
        {
            "version": "v42",
            "deployed_at": "2026-11-12T07:52:00Z",
            "status": "active",
            "description": "Checkout query change",
        }
    ]


async def test_unknown_service_returns_explicit_failure() -> None:
    result = await build_tool_executor().execute(
        "get_service_health", {"service_name": "missing"}
    )
    assert result.error is not None
    assert result.error.code == ToolErrorCode.SERVICE_NOT_FOUND
