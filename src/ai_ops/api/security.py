import asyncio
from enum import StrEnum
from hashlib import sha256
from hmac import compare_digest
from typing import cast

from fastapi import HTTPException, Request
from fastapi.exceptions import RequestValidationError
from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from ai_ops.config import Settings
from ai_ops.telemetry import event


class Role(StrEnum):
    LOCAL = "local"
    OPERATOR = "operator"
    APPROVER = "approver"


class BodyTooLarge(Exception):
    pass


def require_approver(request: Request) -> Role:
    role = cast(Role | None, getattr(request.state, "role", None))
    if role not in {Role.APPROVER, Role.LOCAL}:
        raise HTTPException(403, "Approver credentials required")
    return role


async def invalid_request(request: Request, error: Exception) -> JSONResponse:
    assert isinstance(error, RequestValidationError)
    issues = [
        {"loc": list(item["loc"][:1]), "type": item["type"]}
        for item in error.errors()[:20]
    ]
    return JSONResponse({"detail": issues}, status_code=422)


def credentials(settings: Settings) -> dict[Role, bytes]:
    operator = settings.operator_token
    approver = settings.approver_token
    if operator is None or approver is None:
        if operator or approver or settings.environment not in {"local", "test"}:
            raise ValueError("Both operator and approver tokens are required")
        return {}
    values = (operator.get_secret_value(), approver.get_secret_value())
    if not all(
        32 <= len(value) <= 256
        and value.isascii()
        and all(33 <= ord(char) <= 126 for char in value)
        for value in values
    ):
        raise ValueError("API tokens require 32 to 256 printable non-space characters")
    first, second = (sha256(value.encode("ascii")).digest() for value in values)
    if compare_digest(first, second):
        raise ValueError("Operator and approver tokens must be distinct")
    return {Role.OPERATOR: first, Role.APPROVER: second}


class SecureHTTP:
    def __init__(
        self, app: ASGIApp, tokens: dict[Role, bytes], settings: Settings
    ) -> None:
        self.app = app
        self.tokens = tokens
        self.max_body = settings.max_request_bytes
        self.max_in_flight = settings.max_api_concurrency
        self.in_flight = 0

    def authenticate(self, headers: Headers) -> Role | None:
        if not self.tokens:
            return Role.LOCAL
        scheme, separator, value = headers.get("authorization", "").partition(" ")
        if scheme.lower() != "bearer" or not separator or not (32 <= len(value) <= 256):
            return None
        digest = sha256(value.encode()).digest()
        match = None
        for role, expected in self.tokens.items():
            if compare_digest(digest, expected):
                match = role
        return match

    @staticmethod
    def allowed(scope: Scope, role: Role) -> bool:
        if role != Role.APPROVER or scope["method"] in {"GET", "HEAD", "OPTIONS"}:
            return True
        parts = scope["path"].split("/")
        return (
            scope["method"] == "POST"
            and len(parts) == 4
            and parts[1] == "approvals"
            and parts[3] in {"approve", "deny"}
        )

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = Headers(scope=scope)
        public = scope["method"] in {"GET", "HEAD"} and scope["path"] in {
            "/health",
            "/ready",
        }
        role = Role.LOCAL if public else self.authenticate(headers)
        if role is None:
            await JSONResponse(
                {"detail": "Bearer credentials required"},
                status_code=401,
                headers={"WWW-Authenticate": "Bearer", "Cache-Control": "no-store"},
            )(scope, receive, send)
            return
        if not self.allowed(scope, role):
            await JSONResponse(
                {"detail": "This role cannot perform the operation"},
                status_code=403,
                headers={"Cache-Control": "no-store"},
            )(scope, receive, send)
            return
        if self.in_flight >= self.max_in_flight:
            await JSONResponse(
                {"detail": "API is busy"},
                status_code=503,
                headers={"Retry-After": "1"},
            )(scope, receive, send)
            return
        self.in_flight += 1
        try:
            await self.forward(scope, receive, send, headers, role)
        finally:
            self.in_flight -= 1

    async def forward(
        self, scope: Scope, receive: Receive, send: Send, headers: Headers, role: Role
    ) -> None:
        scope.setdefault("state", {})["role"] = role
        try:
            size = int(headers.get("content-length", "0"))
        except ValueError:
            await JSONResponse({"detail": "Invalid request length"}, status_code=400)(
                scope, receive, send
            )
            return
        incoming: Receive = receive
        try:
            if size < 0 or size > self.max_body:
                raise BodyTooLarge
            if scope["method"] in {"POST", "PUT", "PATCH", "DELETE"}:
                body = await self.read_body(receive)
                if body is None:
                    return

                async def replay() -> Message:
                    nonlocal body
                    if body is None:
                        return await receive()
                    chunk = body
                    body = None
                    return {"type": "http.request", "body": chunk, "more_body": False}

                incoming = replay
        except BodyTooLarge:
            await JSONResponse({"detail": "Request body too large"}, status_code=413)(
                scope, receive, send
            )
            return
        except TimeoutError:
            await JSONResponse({"detail": "Request body timed out"}, status_code=408)(
                scope, receive, send
            )
            return

        started = False

        async def secured_send(message: Message) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
                outgoing = MutableHeaders(scope=message)
                outgoing["X-Content-Type-Options"] = "nosniff"
                outgoing["Cache-Control"] = "no-store"
            await send(message)

        try:
            await self.app(scope, incoming, secured_send)
        except Exception as error:
            if not self.tokens:
                raise
            event("http.failed", http_status=500, error_code=type(error).__name__)
            if started:
                raise RuntimeError("API response interrupted") from None
            await JSONResponse({"detail": "Unexpected server error"}, status_code=500)(
                scope, incoming, secured_send
            )

    async def read_body(self, receive: Receive) -> bytes | None:
        body = bytearray()
        async with asyncio.timeout(10):
            while True:
                message = await receive()
                if message["type"] == "http.disconnect":
                    return None
                chunk = message.get("body", b"")
                if len(body) + len(chunk) > self.max_body:
                    raise BodyTooLarge
                body.extend(chunk)
                if not message.get("more_body", False):
                    return bytes(body)
