"""Auth and API-key HTTP routes (``/v1/auth/*``, ``/v1/api-keys``)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Query, Request, Response

from ..db import tenant_connection
from ..errors import NotFound
from ..settings import Settings
from .dependencies import ApiKeyManageDep, ApiKeyReadDep, Principal, PrincipalDep
from .schemas import (
    ApiKeyCreated,
    ApiKeyCreateRequest,
    ApiKeyList,
    ApiKeySummary,
    AuthContext,
    LoginRequest,
    OrgSummary,
    RegisterRequest,
    UserSummary,
)
from .service import (
    as_user_context,
    create_api_key,
    enforce_login_rate_limit,
    list_api_keys,
    login_user,
    register_user,
    revoke_api_key,
    revoke_session,
)
from .tokens import CSRF_COOKIE, SESSION_COOKIE

router = APIRouter(tags=["identity"])


def _settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


def _client_ip(request: Request) -> str | None:
    return request.client.host if request.client else None


def _user_agent(request: Request) -> str | None:
    return request.headers.get("User-Agent")


def _set_auth_cookies(
    response: Response, settings: Settings, *, token: str, csrf: str, expires_at: datetime
) -> None:
    max_age = max(0, int((expires_at - datetime.now(UTC)).total_seconds()))
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=max_age,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/",
    )
    # Readable by the SPA so it can send the double-submit header; bound to the session server-side.
    response.set_cookie(
        CSRF_COOKIE,
        csrf,
        max_age=max_age,
        httponly=False,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/",
    )


def _clear_auth_cookies(response: Response) -> None:
    response.delete_cookie(SESSION_COOKIE, path="/")
    response.delete_cookie(CSRF_COOKIE, path="/")


def _principal_context(principal: Principal) -> AuthContext:
    user = None
    if principal.user_id is not None:
        user = UserSummary(
            id=principal.user_id, email=principal.email or "", name=principal.name or ""
        )
    return AuthContext(
        auth=principal.kind,
        user=user,
        org=OrgSummary(
            id=principal.org_id,
            name=principal.org_name,
            slug=principal.org_slug,
            role=principal.role,
        ),
        scopes=sorted(principal.scopes),
        session_expires_at=principal.session_expires_at,
    )


@router.post("/v1/auth/register", status_code=201, response_model=AuthContext)
async def register(payload: RegisterRequest, request: Request, response: Response) -> AuthContext:
    settings = _settings(request)
    org_id = uuid.uuid4()
    async with tenant_connection(settings, org_id=org_id) as conn:
        result = await register_user(
            conn,
            settings,
            payload,
            org_id=org_id,
            ip=_client_ip(request),
            user_agent=_user_agent(request),
        )
    _set_auth_cookies(
        response,
        settings,
        token=result.session_token,
        csrf=result.csrf_token,
        expires_at=result.expires_at,
    )
    return as_user_context(result)


@router.post("/v1/auth/login", response_model=AuthContext)
async def login(payload: LoginRequest, request: Request, response: Response) -> AuthContext:
    settings = _settings(request)
    async with tenant_connection(settings) as conn:
        await enforce_login_rate_limit(conn, settings, ip=_client_ip(request), email=payload.email)
        result = await login_user(
            conn, settings, payload, ip=_client_ip(request), user_agent=_user_agent(request)
        )
    _set_auth_cookies(
        response,
        settings,
        token=result.session_token,
        csrf=result.csrf_token,
        expires_at=result.expires_at,
    )
    return as_user_context(result)


@router.post("/v1/auth/logout", status_code=204)
async def logout(principal: PrincipalDep, request: Request) -> Response:
    settings = _settings(request)
    response = Response(status_code=204)
    if principal.session_id is not None:
        async with tenant_connection(settings, org_id=principal.org_id) as conn:
            await revoke_session(conn, principal.session_id)
    _clear_auth_cookies(response)
    return response


@router.get("/v1/auth/me", response_model=AuthContext)
async def me(principal: PrincipalDep) -> AuthContext:
    return _principal_context(principal)


@router.get("/v1/api-keys", response_model=ApiKeyList)
async def api_keys_list(
    principal: ApiKeyReadDep,
    request: Request,
    limit: int = Query(default=50, ge=1, le=200),
) -> ApiKeyList:
    settings = _settings(request)
    async with tenant_connection(settings, org_id=principal.org_id) as conn:
        rows = await list_api_keys(conn, principal.org_id, limit)
    return ApiKeyList(items=[ApiKeySummary.model_validate(row) for row in rows])


@router.post("/v1/api-keys", status_code=201, response_model=ApiKeyCreated)
async def api_keys_create(
    payload: ApiKeyCreateRequest, principal: ApiKeyManageDep, request: Request
) -> ApiKeyCreated:
    settings = _settings(request)
    async with tenant_connection(settings, org_id=principal.org_id) as conn:
        row, full_key, last4 = await create_api_key(
            conn, settings, payload, org_id=principal.org_id, created_by=principal.user_id
        )
    return ApiKeyCreated.model_validate({**row, "key": full_key, "key_last4": last4})


@router.delete("/v1/api-keys/{key_id}", status_code=204)
async def api_keys_revoke(
    key_id: uuid.UUID, principal: ApiKeyManageDep, request: Request
) -> Response:
    settings = _settings(request)
    async with tenant_connection(settings, org_id=principal.org_id) as conn:
        found = await revoke_api_key(conn, principal.org_id, key_id)
    if not found:
        raise NotFound("API key not found")
    return Response(status_code=204)
