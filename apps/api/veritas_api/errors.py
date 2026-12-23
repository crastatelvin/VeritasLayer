"""RFC 9457 problem+json errors and domain exception types."""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from .log import current_request_id, get_logger

PROBLEM_TYPE_BASE = "https://veritaslayer.dev/errors"
PROBLEM_MEDIA_TYPE = "application/problem+json"

_log = get_logger("errors")

_HTTP_CODES: dict[int, tuple[str, str]] = {
    400: ("bad_request", "Bad Request"),
    401: ("unauthenticated", "Unauthenticated"),
    403: ("forbidden", "Forbidden"),
    404: ("not_found", "Not Found"),
    405: ("method_not_allowed", "Method Not Allowed"),
    409: ("conflict", "Conflict"),
    413: ("payload_too_large", "Payload Too Large"),
    415: ("unsupported_media_type", "Unsupported Media Type"),
    422: ("validation_failed", "Validation Failed"),
    429: ("rate_limited", "Too Many Requests"),
    500: ("internal_error", "Internal Server Error"),
    503: ("service_unavailable", "Service Unavailable"),
}


class VeritasError(Exception):
    """Base domain error rendered as an RFC 9457 problem response."""

    status_code: int = 500
    code: str = "internal_error"
    title: str = "Internal Server Error"

    def __init__(
        self,
        detail: str | None = None,
        *,
        errors: list[dict[str, Any]] | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        self.detail = detail or self.title
        self.errors = errors
        self.headers = headers
        super().__init__(self.detail)


class BadRequest(VeritasError):
    status_code = 400
    code = "bad_request"
    title = "Bad Request"


class Unauthenticated(VeritasError):
    status_code = 401
    code = "unauthenticated"
    title = "Unauthenticated"


class Forbidden(VeritasError):
    status_code = 403
    code = "forbidden"
    title = "Forbidden"


class NotFound(VeritasError):
    status_code = 404
    code = "not_found"
    title = "Not Found"

    def __init__(self, detail: str = "Resource not found") -> None:
        super().__init__(detail)


class Conflict(VeritasError):
    status_code = 409
    code = "conflict"
    title = "Conflict"


class Gone(VeritasError):
    status_code = 410
    code = "gone"
    title = "Gone"


class IdempotencyKeyReused(Conflict):
    code = "idempotency_key_reused"
    title = "Idempotency Key Reused"


class LedgerIntegrityError(VeritasError):
    status_code = 500
    code = "internal_error"
    title = "Internal Server Error"


class PayloadTooLarge(VeritasError):
    status_code = 413
    code = "payload_too_large"
    title = "Payload Too Large"


class ValidationFailed(VeritasError):
    status_code = 422
    code = "validation_failed"
    title = "Validation Failed"


class RateLimited(VeritasError):
    status_code = 429
    code = "rate_limited"
    title = "Too Many Requests"

    def __init__(self, detail: str | None = None, *, retry_after: int = 60) -> None:
        super().__init__(
            detail or "Rate limit exceeded",
            headers={"Retry-After": str(retry_after)},
        )


class PlanLimitExceeded(VeritasError):
    status_code = 402
    code = "plan_limit_exceeded"
    title = "Plan Limit Exceeded"


class ProviderUnavailable(VeritasError):
    status_code = 503
    code = "provider_unavailable"
    title = "Provider Unavailable"


def problem_response(
    *,
    status_code: int,
    code: str,
    title: str,
    detail: str,
    request_id: str | None = None,
    errors: list[dict[str, Any]] | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    body: dict[str, Any] = {
        "type": f"{PROBLEM_TYPE_BASE}/{code}",
        "title": title,
        "status": status_code,
        "detail": detail,
        "code": code,
        "request_id": request_id or current_request_id(),
    }
    if errors:
        body["errors"] = errors
    return JSONResponse(
        content=body,
        status_code=status_code,
        media_type=PROBLEM_MEDIA_TYPE,
        headers=headers,
    )


def register_error_handlers(app: FastAPI) -> None:
    """Register handlers so every error path returns problem+json."""

    @app.exception_handler(VeritasError)
    async def _handle_veritas_error(request: Request, exc: VeritasError) -> JSONResponse:
        return problem_response(
            status_code=exc.status_code,
            code=exc.code,
            title=exc.title,
            detail=exc.detail,
            errors=exc.errors,
            headers=exc.headers,
        )

    @app.exception_handler(RequestValidationError)
    async def _handle_validation_error(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        errors = [
            {
                "location": ".".join(str(part) for part in err.get("loc", ())),
                "message": err.get("msg", "invalid value"),
                "type": err.get("type", "value_error"),
            }
            for err in exc.errors()
        ]
        return problem_response(
            status_code=422,
            code="validation_failed",
            title="Validation Failed",
            detail="Request validation failed",
            errors=errors,
        )

    @app.exception_handler(StarletteHTTPException)
    async def _handle_http_exception(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        code, title = _HTTP_CODES.get(exc.status_code, ("http_error", "HTTP Error"))
        detail = exc.detail if isinstance(exc.detail, str) and exc.detail else title
        return problem_response(
            status_code=exc.status_code,
            code=code,
            title=title,
            detail=detail,
            headers=dict(exc.headers) if exc.headers else None,
        )

    @app.exception_handler(Exception)
    async def _handle_unexpected(request: Request, exc: Exception) -> JSONResponse:
        _log.exception("unhandled exception", extra={"event": "unhandled_exception"})
        return problem_response(
            status_code=500,
            code="internal_error",
            title="Internal Server Error",
            detail="An unexpected error occurred. Quote request_id when contacting support.",
        )
