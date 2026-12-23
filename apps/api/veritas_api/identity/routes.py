"""Auth and API-key HTTP routes (``/v1/auth/*``, ``/v1/api-keys``)."""

from __future__ import annotations

import hmac
import uuid
from datetime import UTC, datetime

import httpx
from fastapi import APIRouter, Query, Request, Response
from fastapi.responses import RedirectResponse

from ..db import DbConnection, tenant_connection
from ..errors import Forbidden, NotFound, ValidationFailed
from ..ledger.access import append_access_event, default_project_id
from ..log import current_request_id
from ..services import get_key_provider
from ..settings import Settings
from . import oidc
from .dependencies import (
    ApiKeyManageDep,
    ApiKeyReadDep,
    Principal,
    PrincipalDep,
    principal_creator_id,
)
from .schemas import (
    AcceptInvitationRequest,
    ApiKeyCreated,
    ApiKeyCreateRequest,
    ApiKeyList,
    ApiKeySummary,
    AuthContext,
    EmailAcceptedResponse,
    ForgotPasswordRequest,
    InvitationCreateRequest,
    InvitationList,
    InvitationView,
    LoginRequest,
    MfaDisableRequest,
    MfaEnrollResponse,
    MfaPolicyRequest,
    MfaPolicyResponse,
    MfaRecoveryCodesRequest,
    MfaRecoveryCodesResponse,
    MfaVerifyRequest,
    MfaVerifyResponse,
    OrgSummary,
    RegisterRequest,
    ResetPasswordRequest,
    RevokeAllSessionsRequest,
    SessionList,
    SessionSummary,
    SsoProviderCreateRequest,
    SsoProviderList,
    SsoProviderUpdateRequest,
    SsoProviderView,
    SsoStartResponse,
    UserSummary,
)
from .service import (
    accept_invitation,
    as_user_context,
    create_api_key,
    create_invitation,
    create_sso_provider,
    decrypt_sso_secret,
    delete_sso_provider,
    disable_mfa,
    enforce_email_rate_limit,
    enforce_login_rate_limit,
    find_org_by_slug,
    get_sso_provider,
    list_api_keys,
    list_invitations,
    list_sessions,
    list_sso_providers,
    login_user,
    pick_sso_provider,
    provision_sso_user,
    regenerate_recovery_codes,
    register_user,
    request_password_reset,
    reset_password,
    revoke_all_sessions,
    revoke_api_key,
    revoke_invitation,
    revoke_session,
    rotate_session,
    set_mfa_policy,
    start_mfa_enrollment,
    update_sso_provider,
    verify_mfa_enrollment,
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


def _actor(principal: Principal) -> dict[str, str]:
    if principal.kind == "api_key":
        return {"type": "api_key", "id": str(principal.api_key_id)}
    return {"type": "user", "id": str(principal.user_id)}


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
        await append_access_event(
            conn,
            org_id=result.org_id,
            project_id=await default_project_id(conn, result.org_id),
            actor={"type": "user", "id": str(result.user_id)},
            action="auth.register",
            resource=f"user:{result.user_id}",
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
        await append_access_event(
            conn,
            org_id=result.org_id,
            project_id=await default_project_id(conn, result.org_id),
            actor={"type": "user", "id": str(result.user_id)},
            action="auth.login",
            resource=f"user:{result.user_id}",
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
            await append_access_event(
                conn,
                org_id=principal.org_id,
                project_id=principal.project_id or await default_project_id(conn, principal.org_id),
                actor={"type": "user", "id": str(principal.user_id)},
                action="auth.logout",
                resource=f"session:{principal.session_id}",
            )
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
            conn,
            settings,
            payload,
            org_id=principal.org_id,
            created_by=principal_creator_id(principal),
        )
        await append_access_event(
            conn,
            org_id=principal.org_id,
            project_id=principal.project_id or await default_project_id(conn, principal.org_id),
            actor=_actor(principal),
            action="api_key.created",
            resource=f"api_key:{row['id']}",
        )
    return ApiKeyCreated.model_validate({**row, "key": full_key, "key_last4": last4})


@router.delete("/v1/api-keys/{key_id}", status_code=204)
async def api_keys_revoke(
    key_id: uuid.UUID, principal: ApiKeyManageDep, request: Request
) -> Response:
    settings = _settings(request)
    async with tenant_connection(settings, org_id=principal.org_id) as conn:
        found = await revoke_api_key(conn, principal.org_id, key_id)
        if found:
            await append_access_event(
                conn,
                org_id=principal.org_id,
                project_id=principal.project_id or await default_project_id(conn, principal.org_id),
                actor=_actor(principal),
                action="api_key.revoked",
                resource=f"api_key:{key_id}",
            )
    if not found:
        raise NotFound("API key not found")
    return Response(status_code=204)


# --- MFA and sessions ---------------------------------------------------------


def _require_session_user(principal: Principal) -> uuid.UUID:
    if principal.kind != "session" or principal.user_id is None:
        raise Forbidden("this action requires a signed-in user")
    return principal.user_id


async def _log_security_event(
    conn: DbConnection, principal: Principal, action: str, resource: str
) -> None:
    await append_access_event(
        conn,
        org_id=principal.org_id,
        project_id=principal.project_id or await default_project_id(conn, principal.org_id),
        actor=_actor(principal),
        action=action,
        resource=resource,
        request_id=current_request_id(),
    )


@router.post("/v1/auth/mfa/enroll", response_model=MfaEnrollResponse)
async def mfa_enroll(request: Request, principal: PrincipalDep) -> MfaEnrollResponse:
    """Start TOTP enrollment: returns the secret and otpauth:// URI exactly once."""
    user_id = _require_session_user(principal)
    settings = _settings(request)
    async with tenant_connection(settings, org_id=principal.org_id) as conn:
        secret, uri = await start_mfa_enrollment(conn, settings, user_id)
    return MfaEnrollResponse(secret=secret, otpauth_uri=uri)


@router.post("/v1/auth/mfa/verify", response_model=MfaVerifyResponse)
async def mfa_verify(
    payload: MfaVerifyRequest, request: Request, principal: PrincipalDep
) -> MfaVerifyResponse:
    """Confirm enrollment with a TOTP code and return one-time recovery codes."""
    user_id = _require_session_user(principal)
    settings = _settings(request)
    async with tenant_connection(settings, org_id=principal.org_id) as conn:
        codes = await verify_mfa_enrollment(conn, settings, user_id, payload.code)
        await _log_security_event(conn, principal, "mfa.enabled", f"user:{user_id}")
    return MfaVerifyResponse(recovery_codes=codes)


@router.post("/v1/auth/mfa/disable", status_code=204)
async def mfa_disable(
    payload: MfaDisableRequest, request: Request, principal: PrincipalDep
) -> Response:
    """Disable MFA. Requires the account password and a TOTP or recovery code."""
    user_id = _require_session_user(principal)
    settings = _settings(request)
    async with tenant_connection(settings, org_id=principal.org_id) as conn:
        await disable_mfa(conn, settings, user_id, payload.password, payload.code)
        await _log_security_event(conn, principal, "mfa.disabled", f"user:{user_id}")
    return Response(status_code=204)


@router.post("/v1/auth/mfa/recovery-codes", response_model=MfaRecoveryCodesResponse)
async def mfa_recovery_codes(
    payload: MfaRecoveryCodesRequest, request: Request, principal: PrincipalDep
) -> MfaRecoveryCodesResponse:
    """Replace all recovery codes; the old codes stop working immediately."""
    user_id = _require_session_user(principal)
    settings = _settings(request)
    async with tenant_connection(settings, org_id=principal.org_id) as conn:
        codes = await regenerate_recovery_codes(
            conn, settings, user_id, payload.password, payload.code
        )
        await _log_security_event(
            conn, principal, "mfa.recovery_codes_regenerated", f"user:{user_id}"
        )
    return MfaRecoveryCodesResponse(recovery_codes=codes)


@router.put("/v1/auth/mfa-policy", response_model=MfaPolicyResponse)
async def mfa_policy(
    payload: MfaPolicyRequest, request: Request, principal: PrincipalDep
) -> MfaPolicyResponse:
    """Require MFA for the given roles in this organization (Owner/Admin)."""
    settings = _settings(request)
    async with tenant_connection(settings, org_id=principal.org_id) as conn:
        roles = await set_mfa_policy(conn, principal.org_id, payload.required_roles)
        await _log_security_event(conn, principal, "mfa.policy_changed", "org:mfa-policy")
    return MfaPolicyResponse(required_roles=roles)


@router.get("/v1/auth/sessions", response_model=SessionList)
async def sessions_list(request: Request, principal: PrincipalDep) -> SessionList:
    user_id = _require_session_user(principal)
    settings = _settings(request)
    session_id = principal.session_id
    assert session_id is not None
    async with tenant_connection(settings, org_id=principal.org_id) as conn:
        rows = await list_sessions(conn, user_id, session_id)
    return SessionList(items=[SessionSummary.model_validate(row) for row in rows])


@router.post("/v1/auth/sessions/revoke-all", status_code=204)
async def sessions_revoke_all(
    payload: RevokeAllSessionsRequest, request: Request, principal: PrincipalDep
) -> Response:
    """Revoke every session for this user (optionally keeping the current one)."""
    user_id = _require_session_user(principal)
    settings = _settings(request)
    async with tenant_connection(settings, org_id=principal.org_id) as conn:
        await revoke_all_sessions(
            conn,
            user_id,
            keep_current=payload.keep_current,
            current_session_id=principal.session_id,
        )
        await _log_security_event(conn, principal, "session.revoked_all", f"user:{user_id}")
    response = Response(status_code=204)
    if not payload.keep_current:
        _clear_auth_cookies(response)
    return response


@router.post("/v1/auth/sessions/rotate", status_code=204)
async def sessions_rotate(request: Request, principal: PrincipalDep) -> Response:
    """Rotate the current session token and CSRF secret; the old tokens stop working."""
    _require_session_user(principal)
    session_id = principal.session_id
    assert session_id is not None
    settings = _settings(request)
    async with tenant_connection(settings, org_id=principal.org_id) as conn:
        token, csrf, expires_at = await rotate_session(conn, session_id)
        await _log_security_event(
            conn, principal, "session.rotated", f"session:{principal.session_id}"
        )
    response = Response(status_code=204)
    _set_auth_cookies(response, settings, token=token, csrf=csrf, expires_at=expires_at)
    return response


# --- OIDC SSO -----------------------------------------------------------------

SSO_STATE_COOKIE = "vl_sso_state"


def _web_base(settings: Settings) -> str:
    origins = settings.cors_origin_list
    return (origins[0] if origins else settings.public_url).rstrip("/")


def _sso_redirect_uri(settings: Settings) -> str:
    return f"{_web_base(settings)}/v1/auth/sso/callback"


def _oidc_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=10.0, follow_redirects=False)


def _provider_view(row) -> SsoProviderView:  # type: ignore[no-untyped-def]
    return SsoProviderView(
        id=row["id"],
        issuer=row["issuer"],
        client_id=row["client_id"],
        scopes=row["scopes"],
        allowed_domains=list(row["allowed_domains"]),
        default_role=row["default_role"],
        group_role_map=row["group_role_map"] or {},
        enabled=row["enabled"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


@router.get("/v1/auth/sso/providers", response_model=SsoProviderList)
async def sso_providers_list(request: Request, principal: PrincipalDep) -> SsoProviderList:
    settings = _settings(request)
    async with tenant_connection(settings, org_id=principal.org_id) as conn:
        rows = await list_sso_providers(conn, principal.org_id)
    return SsoProviderList(items=[_provider_view(row) for row in rows])


@router.post("/v1/auth/sso/providers", status_code=201, response_model=SsoProviderView)
async def sso_provider_create(
    payload: SsoProviderCreateRequest, request: Request, principal: PrincipalDep
) -> SsoProviderView:
    """Configure an OIDC identity provider (Owner/Admin). The secret is never returned."""
    settings = _settings(request)
    async with tenant_connection(settings, org_id=principal.org_id) as conn:
        row = await create_sso_provider(
            conn, settings, get_key_provider(request), principal, payload
        )
        await _log_security_event(
            conn, principal, "sso.provider_created", f"sso_provider:{row['id']}"
        )
    return _provider_view(row)


@router.patch("/v1/auth/sso/providers/{provider_id}", response_model=SsoProviderView)
async def sso_provider_update(
    provider_id: uuid.UUID,
    payload: SsoProviderUpdateRequest,
    request: Request,
    principal: PrincipalDep,
) -> SsoProviderView:
    settings = _settings(request)
    async with tenant_connection(settings, org_id=principal.org_id) as conn:
        row = await update_sso_provider(
            conn, settings, get_key_provider(request), principal, provider_id, payload
        )
        await _log_security_event(
            conn, principal, "sso.provider_updated", f"sso_provider:{provider_id}"
        )
    return _provider_view(row)


@router.delete("/v1/auth/sso/providers/{provider_id}", status_code=204)
async def sso_provider_delete(
    provider_id: uuid.UUID, request: Request, principal: PrincipalDep
) -> Response:
    settings = _settings(request)
    async with tenant_connection(settings, org_id=principal.org_id) as conn:
        await delete_sso_provider(conn, principal, provider_id)
        await _log_security_event(
            conn, principal, "sso.provider_deleted", f"sso_provider:{provider_id}"
        )
    return Response(status_code=204)


@router.get("/v1/auth/sso/start", response_model=SsoStartResponse)
async def sso_start(
    request: Request,
    response: Response,
    org_slug: str = Query(min_length=1, max_length=120),
    domain: str | None = Query(default=None, max_length=255),
) -> SsoStartResponse:
    """Begin OIDC login: discover the IdP and return the authorization URL.

    The state, nonce and PKCE verifier are sealed into a short-lived HttpOnly cookie;
    nothing sensitive is placed in the query string.
    """
    settings = _settings(request)
    async with tenant_connection(settings) as conn:
        org = await find_org_by_slug(conn, org_slug)
    if org is None:
        raise NotFound("organization not found")
    async with tenant_connection(settings, org_id=org["id"]) as conn:
        provider = await pick_sso_provider(conn, org["id"], domain)

    async with _oidc_client() as client:
        config = await oidc.discover(
            provider["issuer"], client, allow_http_localhost=settings.env != "production"
        )
    state, nonce = oidc.new_state_nonce()
    verifier, challenge = oidc.pkce_pair()
    redirect_uri = _sso_redirect_uri(settings)
    sealed = oidc.seal_state(
        settings.session_secret,
        oidc.state_payload(
            state=state,
            org_id=str(org["id"]),
            provider_id=str(provider["id"]),
            nonce=nonce,
            verifier=verifier,
            redirect_uri=redirect_uri,
        ),
    )
    response.set_cookie(
        SSO_STATE_COOKIE,
        sealed,
        max_age=600,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/",
    )
    url = oidc.authorization_url(
        config,
        client_id=provider["client_id"],
        redirect_uri=redirect_uri,
        state=state,
        nonce=nonce,
        code_challenge=challenge,
        scopes=provider["scopes"],
    )
    return SsoStartResponse(authorization_url=url, issuer=config.issuer)


@router.get("/v1/auth/sso/callback")
async def sso_callback(
    request: Request,
    code: str = Query(min_length=1, max_length=4096),
    state: str = Query(min_length=1, max_length=256),
) -> Response:
    """Complete OIDC login: validate state/nonce/PKCE, JIT-provision and open a session."""
    settings = _settings(request)
    sealed = request.cookies.get(SSO_STATE_COOKIE)
    if not sealed:
        raise ValidationFailed("missing SSO state cookie")
    payload = oidc.open_state(settings.session_secret, sealed)
    if not hmac.compare_digest(str(payload.get("id", "")), state):
        raise ValidationFailed("SSO state mismatch")
    org_id = uuid.UUID(str(payload["org_id"]))
    async with tenant_connection(settings, org_id=org_id) as conn:
        provider = await get_sso_provider(conn, org_id, uuid.UUID(str(payload["provider_id"])))
        if not provider["enabled"]:
            raise Forbidden("this SSO provider is disabled")
        secret = await decrypt_sso_secret(conn, get_key_provider(request), provider)
        async with _oidc_client() as client:
            config = await oidc.discover(
                provider["issuer"], client, allow_http_localhost=settings.env != "production"
            )
            tokens = await oidc.exchange_code(
                config,
                client,
                client_id=provider["client_id"],
                client_secret=secret,
                code=code,
                code_verifier=str(payload["verifier"]),
                redirect_uri=str(payload["redirect_uri"]),
            )
            jwks = await oidc.fetch_jwks(config, client)
        claims = oidc.verify_id_token(
            tokens["id_token"],
            jwks,
            issuer=config.issuer,
            client_id=provider["client_id"],
            nonce=str(payload["nonce"]),
        )
        result = await provision_sso_user(
            conn,
            settings,
            provider,
            claims,
            ip=_client_ip(request),
            user_agent=_user_agent(request),
        )
        await append_access_event(
            conn,
            org_id=org_id,
            project_id=await default_project_id(conn, org_id),
            actor={"type": "user", "id": str(result.user_id)},
            action="auth.sso_login",
            resource=f"sso_provider:{provider['id']}",
            request_id=current_request_id(),
        )
    redirect = RedirectResponse(url=f"{_web_base(settings)}/", status_code=302)
    _set_auth_cookies(
        redirect,
        settings,
        token=result.session_token,
        csrf=result.csrf_token,
        expires_at=result.expires_at,
    )
    redirect.delete_cookie(SSO_STATE_COOKIE, path="/")
    return redirect


# --- Invitations and password reset -------------------------------------------


@router.post("/v1/members/invitations", status_code=201, response_model=InvitationView)
async def invite_member(
    payload: InvitationCreateRequest, request: Request, principal: PrincipalDep
) -> InvitationView:
    """Invite a teammate by email. The link is sent by the configured mail backend."""
    settings = _settings(request)
    async with tenant_connection(settings, org_id=principal.org_id) as conn:
        row = await create_invitation(
            conn, settings, request.app.state.email_sender, principal, payload
        )
        await _log_security_event(conn, principal, "member.invited", f"invitation:{row['id']}")
    return InvitationView.model_validate(row)


@router.get("/v1/members/invitations", response_model=InvitationList)
async def invitations_list(request: Request, principal: PrincipalDep) -> InvitationList:
    settings = _settings(request)
    async with tenant_connection(settings, org_id=principal.org_id) as conn:
        rows = await list_invitations(conn, principal.org_id)
    return InvitationList(items=[InvitationView.model_validate(row) for row in rows])


@router.delete("/v1/members/invitations/{invitation_id}", status_code=204)
async def invitation_revoke(
    invitation_id: uuid.UUID, request: Request, principal: PrincipalDep
) -> Response:
    settings = _settings(request)
    async with tenant_connection(settings, org_id=principal.org_id) as conn:
        await revoke_invitation(conn, principal.org_id, invitation_id)
        await _log_security_event(
            conn, principal, "member.invitation_revoked", f"invitation:{invitation_id}"
        )
    return Response(status_code=204)


@router.post("/v1/auth/invitations/accept", response_model=AuthContext)
async def accept_invite(
    payload: AcceptInvitationRequest, request: Request, response: Response
) -> AuthContext:
    """Accept an invitation (public): creates the user if needed and signs them in."""
    settings = _settings(request)
    async with tenant_connection(settings) as conn:
        result = await accept_invitation(
            conn,
            settings,
            token=payload.token,
            password=payload.password,
            name=payload.name,
            ip=_client_ip(request),
            user_agent=_user_agent(request),
        )
        await append_access_event(
            conn,
            org_id=result.org_id,
            project_id=await default_project_id(conn, result.org_id),
            actor={"type": "user", "id": str(result.user_id)},
            action="member.invitation_accepted",
            resource=f"user:{result.user_id}",
            request_id=current_request_id(),
        )
    _set_auth_cookies(
        response,
        settings,
        token=result.session_token,
        csrf=result.csrf_token,
        expires_at=result.expires_at,
    )
    return as_user_context(result)


@router.post("/v1/auth/password/forgot", status_code=202, response_model=EmailAcceptedResponse)
async def forgot_password(
    payload: ForgotPasswordRequest, request: Request
) -> EmailAcceptedResponse:
    """Request a reset link. The response never reveals whether the account exists."""
    settings = _settings(request)
    async with tenant_connection(settings) as conn:
        await enforce_email_rate_limit(conn, settings, ip=_client_ip(request), email=payload.email)
        await request_password_reset(conn, settings, request.app.state.email_sender, payload.email)
    return EmailAcceptedResponse()


@router.post("/v1/auth/password/reset", status_code=204)
async def reset_password_route(payload: ResetPasswordRequest, request: Request) -> Response:
    """Set a new password from a single-use reset token; revokes every session."""
    settings = _settings(request)
    async with tenant_connection(settings) as conn:
        await reset_password(conn, payload.token, payload.password)
    return Response(status_code=204)
