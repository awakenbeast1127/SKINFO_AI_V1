from __future__ import annotations

import json
import logging
import re
import time
from typing import Any
import uuid

from fastapi import Request
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.config import get_settings

access_logger = logging.getLogger("skinfo.access")
error_logger = logging.getLogger("skinfo.error")

_SAFE_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
_DIGITS_RE = re.compile(r"^\d+$")
_BODY_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})

_STATUS_ERROR_CODES: dict[int, str] = {
    400: "bad_request",
    401: "unauthorized",
    403: "forbidden",
    404: "not_found",
    405: "method_not_allowed",
    413: "payload_too_large",
    422: "validation_error",
    429: "rate_limit_exceeded",
    500: "internal_server_error",
    502: "bad_gateway",
    503: "service_unavailable",
    504: "gateway_timeout",
}


def validate_or_generate_request_id(raw: str | None) -> str:
    """Accept a short safe ASCII request ID or generate a fresh hex UUID."""
    candidate = (raw or "").strip()
    if candidate and _SAFE_REQUEST_ID_RE.match(candidate):
        return candidate
    return uuid.uuid4().hex


def get_request_id(request: Request) -> str:
    existing = getattr(request.state, "request_id", None)
    if isinstance(existing, str) and existing:
        return existing
    generated = uuid.uuid4().hex
    request.state.request_id = generated
    return generated


def status_code_to_error_code(status_code: int) -> str:
    return _STATUS_ERROR_CODES.get(status_code, f"http_{status_code}")


def build_error_payload(
    *,
    code: str,
    message: str,
    detail: Any,
    request_id: str,
) -> dict[str, Any]:
    return {
        "detail": detail,
        "error": {
            "code": code,
            "message": message,
            "requestId": request_id,
        },
    }


def _get_header(scope: Scope, name: bytes) -> str | None:
    target = name.lower()
    for key, value in scope.get("headers") or ():
        if key.lower() == target:
            try:
                return value.decode("latin-1")
            except Exception:
                return None
    return None


def _ensure_header(headers: list[tuple[bytes, bytes]], name: bytes, value: bytes) -> None:
    lower = name.lower()
    for existing_key, _ in headers:
        if existing_key.lower() == lower:
            return
    headers.append((name, value))


def _set_or_replace_header(
    headers: list[tuple[bytes, bytes]], name: bytes, value: bytes
) -> None:
    lower = name.lower()
    for idx, (existing_key, _) in enumerate(headers):
        if existing_key.lower() == lower:
            headers[idx] = (name, value)
            return
    headers.append((name, value))


async def _send_json_error(
    send: Send,
    *,
    status_code: int,
    code: str,
    message: str,
    request_id: str,
) -> None:
    body = json.dumps(
        build_error_payload(
            code=code,
            message=message,
            detail=message,
            request_id=request_id,
        ),
        ensure_ascii=False,
    ).encode("utf-8")
    await send(
        {
            "type": "http.response.start",
            "status": status_code,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode("ascii")),
                (b"x-request-id", request_id.encode("ascii")),
            ],
        }
    )
    await send(
        {
            "type": "http.response.body",
            "body": body,
            "more_body": False,
        }
    )


def _emit_access_log(
    *,
    request_id: str,
    method: str,
    path: str,
    status_code: int,
    duration_ms: float,
    log_format: str,
) -> None:
    """Emit structured access log with zero headers, query strings, or body PII."""
    rounded_ms = round(duration_ms, 2)
    if log_format == "json":
        access_logger.info(
            json.dumps(
                {
                    "event": "http_request",
                    "requestId": request_id,
                    "method": method,
                    "path": path,
                    "statusCode": status_code,
                    "durationMs": rounded_ms,
                },
                ensure_ascii=False,
            )
        )
    else:
        access_logger.info(
            "http_request request_id=%s method=%s path=%s status_code=%d duration_ms=%.2f",
            request_id,
            method,
            path,
            status_code,
            rounded_ms,
        )


class RequestContextMiddleware:
    """Pure ASGI middleware managing X-Request-ID, security headers, and safe access logs."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request_id = validate_or_generate_request_id(_get_header(scope, b"x-request-id"))
        state = scope.setdefault("state", {})
        state["request_id"] = request_id

        method = str(scope.get("method", "GET"))
        path = str(scope.get("path", "/"))
        start = time.perf_counter()
        status_code = 500
        response_started = False

        async def send_with_headers(message: Message) -> None:
            nonlocal status_code, response_started
            if message["type"] == "http.response.start":
                response_started = True
                status_code = int(message.get("status", 500))
                headers = list(message.get("headers") or ())
                _set_or_replace_header(headers, b"x-request-id", request_id.encode("ascii"))
                _ensure_header(headers, b"x-content-type-options", b"nosniff")
                _ensure_header(headers, b"x-frame-options", b"DENY")
                _ensure_header(headers, b"referrer-policy", b"no-referrer")
                _ensure_header(
                    headers,
                    b"permissions-policy",
                    b"geolocation=(), microphone=(), camera=()",
                )
                if path.startswith("/api/"):
                    _ensure_header(headers, b"cache-control", b"no-store")
                message = {**message, "headers": headers}
            await send(message)

        try:
            await self.app(scope, receive, send_with_headers)
        except Exception as exc:
            error_logger.error(
                "unhandled_exception request_id=%s method=%s path=%s error_type=%s",
                request_id,
                method,
                path,
                type(exc).__name__,
            )
            if not response_started:
                await _send_json_error(
                    send_with_headers,
                    status_code=500,
                    code="internal_server_error",
                    message="An unexpected internal server error occurred.",
                    request_id=request_id,
                )
            else:
                raise
        finally:
            duration_ms = (time.perf_counter() - start) * 1000.0
            _emit_access_log(
                request_id=request_id,
                method=method,
                path=path,
                status_code=status_code,
                duration_ms=duration_ms,
                log_format=get_settings().log_format,
            )


class RequestSizeLimitMiddleware:
    """Pure ASGI middleware enforcing raw request-body byte limits for Content-Length and chunked bodies."""

    def __init__(self, app: ASGIApp, *, max_body_bytes: int | None = None) -> None:
        self.app = app
        self._explicit_max_body_bytes = max_body_bytes

    def _current_limit(self) -> int:
        if self._explicit_max_body_bytes is not None:
            return self._explicit_max_body_bytes
        return get_settings().max_request_body_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        limit = self._current_limit()
        request_id = str((scope.get("state") or {}).get("request_id") or uuid.uuid4().hex)

        raw_cl = _get_header(scope, b"content-length")
        if raw_cl is not None:
            stripped_cl = raw_cl.strip()
            if _DIGITS_RE.match(stripped_cl) and int(stripped_cl) > limit:
                await _send_json_error(
                    send,
                    status_code=413,
                    code="payload_too_large",
                    message=f"Request body exceeds maximum allowed size of {limit} bytes.",
                    request_id=request_id,
                )
                return

        method = str(scope.get("method", "GET")).upper()
        has_transfer_encoding = _get_header(scope, b"transfer-encoding") is not None
        should_inspect_body = (
            method in _BODY_METHODS or raw_cl is not None or has_transfer_encoding
        )

        if not should_inspect_body:
            await self._call_safely(scope, receive, send, request_id, method)
            return

        buffered = bytearray()
        while True:
            message = await receive()
            msg_type = message.get("type")
            if msg_type == "http.disconnect":
                return
            if msg_type != "http.request":
                continue

            chunk = message.get("body") or b""
            if chunk:
                buffered.extend(chunk)
                if len(buffered) > limit:
                    await _send_json_error(
                        send,
                        status_code=413,
                        code="payload_too_large",
                        message=f"Request body exceeds maximum allowed size of {limit} bytes.",
                        request_id=request_id,
                    )
                    return

            if not message.get("more_body", False):
                break

        body_bytes = bytes(buffered)
        body_sent = False

        async def replay_receive() -> Message:
            nonlocal body_sent
            if not body_sent:
                body_sent = True
                return {
                    "type": "http.request",
                    "body": body_bytes,
                    "more_body": False,
                }
            return await receive()

        await self._call_safely(scope, replay_receive, send, request_id, method)

    async def _call_safely(
        self,
        scope: Scope,
        receive: Receive,
        send: Send,
        request_id: str,
        method: str,
    ) -> None:
        response_started = False

        async def tracked_send(message: Message) -> None:
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, receive, tracked_send)
        except Exception as exc:
            error_logger.error(
                "unhandled_exception request_id=%s method=%s path=%s error_type=%s",
                request_id,
                method,
                str(scope.get("path", "/")),
                type(exc).__name__,
            )
            if not response_started:
                await _send_json_error(
                    tracked_send,
                    status_code=500,
                    code="internal_server_error",
                    message="An unexpected internal server error occurred.",
                    request_id=request_id,
                )
            else:
                raise
