from httpx import ASGITransport, AsyncClient
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from ai_ops.api.app import create_app
from ai_ops.config import Settings
from ai_ops.persistence.database import Database
from ai_ops.telemetry import Telemetry
from ai_ops.worker import Worker


async def test_background_run_shares_trace_and_exports_metrics(
    database_url: str,
) -> None:
    settings = Settings(database_url=database_url, model_provider="mock")
    database = Database(database_url)
    app = create_app(settings=settings, database=database)
    worker_telemetry = Telemetry("ai-ops-worker")
    exporter = InMemorySpanExporter()
    app.state.telemetry.provider.add_span_processor(SimpleSpanProcessor(exporter))
    worker_telemetry.provider.add_span_processor(SimpleSpanProcessor(exporter))
    worker = Worker(database, settings, worker_telemetry)
    try:
        async with (
            app.router.lifespan_context(app),
            AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as client,
        ):
            incident = await client.post(
                "/incidents",
                json={
                    "title": "Health check",
                    "service": "payment-service",
                    "severity": "SEV2",
                    "description": "private-evidence-918",
                    "started_at": "2026-11-12T08:00:00Z",
                },
            )
            assert incident.status_code == 201
            created = await client.post(
                f"/incidents/{incident.json()['id']}/runs",
                json={"background": True, "max_steps": 25},
            )
            assert created.status_code == 201
            run_id = created.json()["id"]
            expected_trace = int(created.headers["X-Trace-Id"], 16)
            for _ in range(10):
                if not await worker.once():
                    break
            run = await client.get(f"/runs/{run_id}")
            assert run.json()["current_state"] == "RESOLVED"
            metrics = await client.get("/metrics")
            assert metrics.status_code == 200
            assert "ai_ops_runs_started_total 1.0" in metrics.text
            assert "ai_ops_runs_completed_total 1.0" in metrics.text
            assert "ai_ops_model_calls_total 1.0" in metrics.text
            assert 'ai_ops_tool_duration_seconds_bucket{le="+Inf"} 1.0' in metrics.text
            assert run_id not in metrics.text
            traces = [
                span
                for span in exporter.get_finished_spans()
                if span.context and span.context.trace_id == expected_trace
            ]
            assert {span.name for span in traces} >= {
                "POST /incidents/{incident_id}/runs",
                "run.create",
                "worker.step",
                "run.step",
                "persistence.step",
                "model.call",
                "policy.evaluate",
                "tool.execute",
            }
            assert "private-evidence-918" not in repr(
                [(span.name, span.attributes) for span in traces]
            )
    finally:
        worker_telemetry.close()
