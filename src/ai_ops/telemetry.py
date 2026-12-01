import json
import logging
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime

from opentelemetry import trace
from opentelemetry.context import Context
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.trace import Span, StatusCode, Tracer
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator

logger = logging.getLogger("ai_ops.events")
tracer: ContextVar[Tracer | None] = ContextVar("ai_ops_tracer", default=None)
propagator = TraceContextTextMapPropagator()


class Telemetry:
    def __init__(self, service: str, endpoint: str | None = None) -> None:
        self.provider = TracerProvider(
            resource=Resource.create({"service.name": service})
        )
        if endpoint:
            self.provider.add_span_processor(
                BatchSpanProcessor(OTLPSpanExporter(endpoint=endpoint, timeout=3))
            )

    @contextmanager
    def activate(self) -> Iterator[None]:
        token = tracer.set(self.provider.get_tracer("ai_ops"))
        try:
            yield
        finally:
            tracer.reset(token)

    def close(self) -> None:
        self.provider.shutdown()


def configure_events(level: str) -> None:
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(message)s"))
        logger.addHandler(handler)
    logger.setLevel(level)
    logger.propagate = False


@contextmanager
def span(name: str, *, context: Context | None = None) -> Iterator[Span]:
    active_tracer = tracer.get()
    if active_tracer is None:
        yield trace.INVALID_SPAN
        return
    with active_tracer.start_as_current_span(
        name, context=context, record_exception=False, set_status_on_exception=False
    ) as current:
        try:
            yield current
        except Exception:
            current.set_status(StatusCode.ERROR)
            raise


def trace_id() -> str | None:
    current = trace.get_current_span().get_span_context()
    return f"{current.trace_id:032x}" if current.is_valid else None


def current_traceparent() -> str | None:
    carrier: dict[str, str] = {}
    propagator.inject(carrier)
    return carrier.get("traceparent")


def parent_context(traceparent: str | None) -> Context:
    return propagator.extract({"traceparent": traceparent} if traceparent else {})


def event(
    name: str,
    *,
    run_id: str | None = None,
    incident_id: str | None = None,
    step_id: str | None = None,
    tool_name: str | None = None,
    model_name: str | None = None,
    status: str | None = None,
    error_code: str | None = None,
    route: str | None = None,
    http_status: int | None = None,
) -> None:
    fields = {
        "trace_id": trace_id(),
        "run_id": run_id,
        "incident_id": incident_id,
        "step_id": step_id,
        "tool_name": tool_name,
        "model_name": model_name,
        "status": status,
        "error_code": error_code,
        "route": route,
        "http_status": http_status,
    }
    logger.info(
        json.dumps(
            {
                "timestamp": datetime.now(UTC).isoformat(),
                "event": name,
                **{key: value for key, value in fields.items() if value is not None},
            }
        )
    )
