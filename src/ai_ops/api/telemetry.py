from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from ai_ops.telemetry import Telemetry, event, parent_context, span, trace_id


class ObserveHTTP:
    def __init__(self, app: ASGIApp, telemetry: Telemetry) -> None:
        self.app = app
        self.telemetry = telemetry

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["path"] in {
            "/health",
            "/ready",
            "/metrics",
        }:
            await self.app(scope, receive, send)
            return
        context = parent_context(Headers(scope=scope).get("traceparent"))
        with (
            self.telemetry.activate(),
            span("http.request", context=context) as operation,
        ):

            async def observed_send(message: Message) -> None:
                if message["type"] == "http.response.start":
                    route = getattr(scope.get("route"), "path", "unmatched")
                    operation.update_name(f"{scope['method']} {route}")
                    operation.set_attribute("http.route", route)
                    operation.set_attribute(
                        "http.response.status_code", message["status"]
                    )
                    identifier = trace_id()
                    if identifier:
                        MutableHeaders(scope=message)["X-Trace-Id"] = identifier
                    event("http.completed", route=route, http_status=message["status"])
                await send(message)

            try:
                await self.app(scope, receive, observed_send)
            except Exception:
                event("http.failed", http_status=500)
                raise
