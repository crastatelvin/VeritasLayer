"""Authentication and API-key persistence.

All SQL lives here (CONVENTIONS §2). Tenant-scoped statements rely on the
connection's ``app.org_id`` (forced RLS); authentication lookups go through the
narrow SECURITY DEFINER functions in ``0003_auth.sql`` because they happen
before a tenant context exists.
"""

from __future__ import annotations

import hashlib
import re
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

import psycopg
from psycopg.types.json import Jsonb

from ..crypto import LocalKeyProvider, decrypt_payload, encrypt_payload
from ..db import DbConnection, DbRow, fetchall, fetchone, set_org
from ..errors import (
    Conflict,
    Forbidden,
    NotFound,
    RateLimited,
    Unauthenticated,
    ValidationFailed,
)
from ..ledger.keys import get_or_create_tenant_dek
from ..notifications.mailer import (
    EmailSender,
    OutboundEmail,
    html_with_link,
    send_email,
    text_with_link,
    web_base,
)
from ..ratelimit import fixed_window
from ..settings import Settings
from . import mfa, oidc
from .passwords import hash_password, verify_password
from .schemas import (
    ApiKeyCreateRequest,
    AuthContext,
    InvitationCreateRequest,
    LoginRequest,
    OrgSummary,
    RegisterRequest,
    SsoProviderCreateRequest,
    SsoProviderUpdateRequest,
    UserSummary,
)
from .tokens import api_key_hash, generate_api_key, new_csrf_token, new_session_token, sha256_hex

if TYPE_CHECKING:
    from .dependencies import Principal


@dataclass(frozen=True)
class AuthResult:
    """A freshly authenticated session with the raw cookie tokens (never stored)."""

    user_id: uuid.UUID
    email: str
    name: str
    org_id: uuid.UUID
    org_name: str
    org_slug: str
    role: str
    session_token: str
    csrf_token: str
    expires_at: datetime


@dataclass(frozen=True)
class SessionAuth:
    session_id: uuid.UUID
    user_id: uuid.UUID
    email: str
    name: str
    org_id: uuid.UUID
    org_name: str
    org_slug: str
    role: str
    csrf_hash: str
    expires_at: datetime
    mfa_required: bool = False


@dataclass(frozen=True)
class ApiKeyAuth:
    key_id: uuid.UUID
    org_id: uuid.UUID
    org_name: str
    org_slug: str
    project_id: uuid.UUID | None
    scopes: frozenset[str]
    created_by: uuid.UUID | None = None


async def _fetchone(
    conn: DbConnection, query: str, params: tuple[object, ...] = ()
) -> DbRow | None:
    async with conn.cursor() as cur:
        await cur.execute(query, params)
        return await cur.fetchone()


async def _fetchall(conn: DbConnection, query: str, params: tuple[object, ...] = ()) -> list[DbRow]:
    async with conn.cursor() as cur:
        await cur.execute(query, params)
        return list(await cur.fetchall())


async def _execute(conn: DbConnection, query: str, params: tuple[object, ...] = ()) -> int:
    async with conn.cursor() as cur:
        await cur.execute(query, params)
        return cur.rowcount


def _slugify(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")[:40].strip("-")
    return slug or "org"


def _utcnow() -> datetime:
    return datetime.now(UTC)


async def _create_session(
    conn: DbConnection,
    settings: Settings,
    *,
    user_id: uuid.UUID,
    org_id: uuid.UUID,
    ip: str | None,
    user_agent: str | None,
) -> tuple[str, str, datetime]:
    token = new_session_token()
    csrf = new_csrf_token()
    expires_at = _utcnow() + timedelta(days=settings.session_absolute_days)
    await _execute(
        conn,
        """
        INSERT INTO sessions (user_id, org_id, token_hash, csrf_hash, expires_at, ip, user_agent)
        VALUES (%s, %s, %s, %s, %s, %s::inet, %s)
        """,
        (user_id, org_id, sha256_hex(token), sha256_hex(csrf), expires_at, ip, user_agent),
    )
    return token, csrf, expires_at


async def register_user(
    conn: DbConnection,
    settings: Settings,
    payload: RegisterRequest,
    *,
    org_id: uuid.UUID,
    ip: str | None,
    user_agent: str | None,
) -> AuthResult:
    """Create user, org, owner membership, default project/environment and a session."""
    user_id = uuid.uuid4()
    slug = f"{_slugify(payload.org_name)}-{uuid.uuid4().hex[:6]}"
    try:
        await _execute(
            conn,
            "INSERT INTO orgs (id, name, slug) VALUES (%s, %s, %s)",
            (org_id, payload.org_name.strip(), slug),
        )
        await _execute(
            conn,
            "INSERT INTO users (id, email, password_hash, name) VALUES (%s, %s, %s, %s)",
            (user_id, payload.email, hash_password(payload.password), payload.name.strip()),
        )
        await _execute(
            conn,
            "INSERT INTO org_memberships (org_id, user_id, role) VALUES (%s, %s, 'owner')",
            (org_id, user_id),
        )
        project_id = uuid.uuid4()
        await _execute(
            conn,
            "INSERT INTO projects (id, org_id, name, slug) VALUES (%s, %s, 'Default', 'default')",
            (project_id, org_id),
        )
        await _execute(
            conn,
            """
            INSERT INTO environments (project_id, org_id, name, is_production)
            VALUES (%s, %s, 'production', true)
            """,
            (project_id, org_id),
        )
        token, csrf, expires_at = await _create_session(
            conn, settings, user_id=user_id, org_id=org_id, ip=ip, user_agent=user_agent
        )
    except psycopg.errors.UniqueViolation as exc:
        raise Conflict("email or organization is already registered") from exc

    return AuthResult(
        user_id=user_id,
        email=payload.email,
        name=payload.name.strip(),
        org_id=org_id,
        org_name=payload.org_name.strip(),
        org_slug=slug,
        role="owner",
        session_token=token,
        csrf_token=csrf,
        expires_at=expires_at,
    )


async def login_user(
    conn: DbConnection,
    settings: Settings,
    payload: LoginRequest,
    *,
    ip: str | None,
    user_agent: str | None,
) -> AuthResult:
    user = await fetchone(
        conn,
        """
        SELECT id, email, name, password_hash, status, mfa_enabled,
               mfa_secret_enc, mfa_last_counter
        FROM users WHERE email = %s
        """,
        (payload.email,),
    )
    if user is None or not verify_password(payload.password, user["password_hash"]):
        raise Unauthenticated("invalid email or password")
    if user["status"] != "active":
        raise Unauthenticated("invalid email or password")
    if user["mfa_enabled"] and not await _verify_login_mfa(conn, settings, user, payload):
        raise Unauthenticated("invalid or missing MFA code")

    memberships = await fetchall(
        conn, "SELECT org_id, role, org_name FROM vl_auth_memberships(%s)", (user["id"],)
    )
    if not memberships:
        raise Unauthenticated("invalid email or password")
    if payload.org_id is not None:
        matching = [row for row in memberships if row["org_id"] == payload.org_id]
        if not matching:
            raise Forbidden("not a member of that organization")
        membership = matching[0]
    else:
        membership = memberships[0]

    org_id: uuid.UUID = membership["org_id"]
    await set_org(conn, org_id)
    org = await fetchone(conn, "SELECT slug FROM orgs WHERE id = %s", (org_id,))
    if org is None:  # pragma: no cover - RLS guarantees the membership org exists
        raise Unauthenticated("invalid email or password")
    token, csrf, expires_at = await _create_session(
        conn, settings, user_id=user["id"], org_id=org_id, ip=ip, user_agent=user_agent
    )
    return AuthResult(
        user_id=user["id"],
        email=user["email"],
        name=user["name"],
        org_id=org_id,
        org_name=membership["org_name"],
        org_slug=org["slug"],
        role=membership["role"],
        session_token=token,
        csrf_token=csrf,
        expires_at=expires_at,
    )


async def resolve_session(conn: DbConnection, settings: Settings, token: str) -> SessionAuth | None:
    row = await fetchone(conn, "SELECT * FROM vl_auth_session(%s)", (sha256_hex(token),))
    if row is None or row["revoked_at"] is not None:
        return None
    now = _utcnow()
    idle_expired = now - row["last_used_at"] > timedelta(hours=settings.session_idle_hours)
    if idle_expired or row["expires_at"] <= now:
        await set_org(conn, row["org_id"])
        await _execute(
            conn,
            "UPDATE sessions SET revoked_at = now() WHERE id = %s AND revoked_at IS NULL",
            (row["session_id"],),
        )
        # Commit: the caller raises 401 after this, which would otherwise roll back
        # the revocation and leave an expired session reusable.
        await conn.commit()
        return None

    await set_org(conn, row["org_id"])
    # One round-trip resolves the user, org and membership. last_used_at is
    # refreshed at most once a minute (like API keys): writing it on every
    # request caused a WAL fsync and a row-lock hotspot on the same session
    # under load, while idle expiry only needs minute-level precision.
    context = await fetchone(
        conn,
        """
        WITH touched AS (
            UPDATE sessions SET last_used_at = now()
            WHERE id = %s
              AND (last_used_at IS NULL OR last_used_at < now() - interval '1 minute')
            RETURNING id
        )
        SELECT u.email, u.name, u.status, u.mfa_enabled,
               o.name AS org_name, o.slug AS org_slug, o.settings, m.role
        FROM users u
        JOIN orgs o ON o.id = %s
        JOIN org_memberships m ON m.org_id = o.id AND m.user_id = u.id
        WHERE u.id = %s
        """,
        (row["session_id"], row["org_id"], row["user_id"]),
    )
    if context is None or context["status"] != "active":
        return None
    required_roles = (context["settings"] or {}).get("mfa_required_roles") or []
    return SessionAuth(
        session_id=row["session_id"],
        user_id=row["user_id"],
        email=context["email"],
        name=context["name"],
        org_id=row["org_id"],
        org_name=context["org_name"],
        org_slug=context["org_slug"],
        role=context["role"],
        csrf_hash=row["csrf_hash"],
        expires_at=row["expires_at"],
        mfa_required=bool(context["role"] in required_roles and not context["mfa_enabled"]),
    )


async def revoke_session(conn: DbConnection, session_id: uuid.UUID) -> None:
    await _execute(
        conn,
        "UPDATE sessions SET revoked_at = now() WHERE id = %s AND revoked_at IS NULL",
        (session_id,),
    )


async def resolve_api_key(
    conn: DbConnection, settings: Settings, raw_key: str
) -> ApiKeyAuth | None:
    key_hash = api_key_hash(settings.api_key_pepper, raw_key)
    row = await fetchone(conn, "SELECT * FROM vl_auth_api_key(%s)", (key_hash,))
    if row is None or row["revoked_at"] is not None:
        return None
    now = _utcnow()
    if row["expires_at"] is not None and row["expires_at"] <= now:
        return None
    await set_org(conn, row["org_id"])
    # Touch last_used_at at most once a minute per key: the hot path authenticates
    # on every request, and a write (plus its WAL fsync) per request is pure
    # overhead that also churns the table for autovacuum. The org display fields
    # and accountable creator are resolved in the same round trip so evaluation
    # authentication stays at two statements after the key lookup.
    meta = await fetchone(
        conn,
        """
        WITH touched AS (
            UPDATE api_keys SET last_used_at = now()
            WHERE id = %s
              AND (last_used_at IS NULL OR last_used_at < now() - interval '1 minute')
            RETURNING created_by
        )
        SELECT o.name AS org_name, o.slug AS org_slug,
               COALESCE(
                   (SELECT created_by FROM touched),
                   (SELECT created_by FROM api_keys WHERE id = %s)
               ) AS created_by
        FROM orgs o
        WHERE o.id = %s
        """,
        (row["key_id"], row["key_id"], row["org_id"]),
    )
    if meta is None:  # pragma: no cover - FK guarantees the org exists
        return None
    return ApiKeyAuth(
        key_id=row["key_id"],
        org_id=row["org_id"],
        org_name=meta["org_name"],
        org_slug=meta["org_slug"],
        project_id=row["project_id"],
        scopes=frozenset(row["scopes"]),
        created_by=meta["created_by"],
    )


# --- Login rate limiting -----------------------------------------------------


def _window_start(now: datetime, window_seconds: int) -> datetime:
    epoch = int(now.timestamp())
    return datetime.fromtimestamp(epoch - epoch % window_seconds, tz=UTC)


async def enforce_login_rate_limit(
    conn: DbConnection, settings: Settings, *, ip: str | None, email: str
) -> None:
    """Fixed-window limit per IP and per account hash; commits the counters first.

    The counters are committed before a possible rejection so that failed
    attempts always count (a rolled-back increment would defeat the limit).
    """
    limit = settings.rate_limit_login_per_min
    window_seconds = 60
    window = _window_start(_utcnow(), window_seconds)
    keys = [
        f"login:ip:{sha256_hex(ip or 'unknown')}",
        f"login:acct:{sha256_hex(email)}",
    ]
    counts: list[int] = []
    for key in keys:
        row = await fetchone(
            conn,
            """
            INSERT INTO rate_limits (key, window_start, count) VALUES (%s, %s, 1)
            ON CONFLICT (key, window_start) DO UPDATE SET count = rate_limits.count + 1
            RETURNING count
            """,
            (key, window),
        )
        counts.append(int(row["count"]) if row else 0)
    await _execute(conn, "DELETE FROM rate_limits WHERE window_start < now() - interval '1 day'")
    await conn.commit()
    if any(count > limit for count in counts):
        retry_after = max(
            1, int((window + timedelta(seconds=window_seconds) - _utcnow()).total_seconds())
        )
        raise RateLimited("too many login attempts; try again later", retry_after=retry_after)


# --- API keys ---------------------------------------------------------------


async def list_api_keys(conn: DbConnection, org_id: uuid.UUID, limit: int) -> list[DbRow]:
    return await fetchall(
        conn,
        """
        SELECT id, name, key_prefix, scopes, project_id, expires_at, last_used_at,
               revoked_at, created_at
        FROM api_keys
        WHERE org_id = %s
        ORDER BY created_at DESC, id
        LIMIT %s
        """,
        (org_id, limit),
    )


async def create_api_key(
    conn: DbConnection,
    settings: Settings,
    payload: ApiKeyCreateRequest,
    *,
    org_id: uuid.UUID,
    created_by: uuid.UUID | None,
) -> tuple[DbRow, str, str]:
    """Insert a key. Returns ``(row, full_key, last4)``; the full key is never stored."""
    if payload.project_id is not None:
        project = await fetchone(
            conn,
            "SELECT 1 AS ok FROM projects WHERE id = %s AND org_id = %s",
            (payload.project_id, org_id),
        )
        if project is None:
            raise NotFound("Project not found")
    full_key, prefix, last4, key_hash = generate_api_key(settings.api_key_pepper)
    row = await fetchone(
        conn,
        """
        INSERT INTO api_keys (
            org_id, project_id, name, key_prefix, key_hash, scopes, created_by, expires_at
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
        RETURNING id, name, key_prefix, scopes, project_id, expires_at, last_used_at,
                  revoked_at, created_at
        """,
        (
            org_id,
            payload.project_id,
            payload.name.strip(),
            prefix,
            key_hash,
            payload.scopes,
            created_by,
            payload.expires_at,
        ),
    )
    assert row is not None
    return row, full_key, last4


async def revoke_api_key(conn: DbConnection, org_id: uuid.UUID, key_id: uuid.UUID) -> bool:
    """Revoke a key. Returns False only when it does not exist for this org."""
    updated = await _execute(
        conn,
        """
        UPDATE api_keys SET revoked_at = now()
        WHERE id = %s AND org_id = %s AND revoked_at IS NULL
        """,
        (key_id, org_id),
    )
    if updated:
        return True
    existing = await fetchone(
        conn, "SELECT 1 AS ok FROM api_keys WHERE id = %s AND org_id = %s", (key_id, org_id)
    )
    return existing is not None


# --- MFA ---------------------------------------------------------------------


def _mfa_key(settings: Settings) -> bytes:
    return hashlib.sha256(("mfa:" + settings.session_secret).encode()).digest()


def _mfa_aad(user_id: uuid.UUID) -> bytes:
    return f"mfa:{user_id}".encode()


async def _open_mfa_secret(conn: DbConnection, settings: Settings, row: DbRow) -> str:
    if row["mfa_secret_enc"] is None:
        raise ValidationFailed("MFA is not enrolled")
    raw = decrypt_payload(row["mfa_secret_enc"], _mfa_key(settings), _mfa_aad(row["id"]))
    return raw.decode()


async def _verify_login_mfa(
    conn: DbConnection, settings: Settings, user: DbRow, payload: LoginRequest
) -> bool:
    if payload.recovery_code is not None:
        row = await fetchone(
            conn,
            """
            UPDATE mfa_recovery_codes SET used_at = now()
            WHERE user_id = %s AND code_hash = %s AND used_at IS NULL
            RETURNING id
            """,
            (user["id"], mfa.hash_recovery_code(payload.recovery_code)),
        )
        return row is not None
    if payload.totp_code is None:
        return False
    secret = await _open_mfa_secret(conn, settings, user)
    counter = mfa.verify_totp(secret, payload.totp_code)
    if counter is None or counter <= (user["mfa_last_counter"] or 0):
        return False
    await _execute(
        conn, "UPDATE users SET mfa_last_counter = %s WHERE id = %s", (counter, user["id"])
    )
    return True


async def _replace_recovery_codes(conn: DbConnection, user_id: uuid.UUID) -> list[str]:
    codes = mfa.generate_recovery_codes()
    await _execute(conn, "DELETE FROM mfa_recovery_codes WHERE user_id = %s", (user_id,))
    for code in codes:
        await _execute(
            conn,
            "INSERT INTO mfa_recovery_codes (user_id, code_hash) VALUES (%s, %s)",
            (user_id, mfa.hash_recovery_code(code)),
        )
    return codes


async def start_mfa_enrollment(
    conn: DbConnection, settings: Settings, user_id: uuid.UUID
) -> tuple[str, str]:
    row = await fetchone(conn, "SELECT id, email, mfa_enabled FROM users WHERE id = %s", (user_id,))
    if row is None:
        raise NotFound("User not found")
    if row["mfa_enabled"]:
        raise Conflict("MFA is already enabled")
    secret = mfa.generate_secret()
    sealed = encrypt_payload(secret.encode(), _mfa_key(settings), _mfa_aad(user_id))
    await _execute(conn, "UPDATE users SET mfa_secret_enc = %s WHERE id = %s", (sealed, user_id))
    return secret, mfa.provisioning_uri(secret, email=row["email"])


async def verify_mfa_enrollment(
    conn: DbConnection, settings: Settings, user_id: uuid.UUID, code: str
) -> list[str]:
    row = await fetchone(
        conn,
        "SELECT id, mfa_enabled, mfa_secret_enc FROM users WHERE id = %s",
        (user_id,),
    )
    if row is None:
        raise NotFound("User not found")
    if row["mfa_enabled"]:
        raise Conflict("MFA is already enabled")
    secret = await _open_mfa_secret(conn, settings, row)
    counter = mfa.verify_totp(secret, code)
    if counter is None:
        raise ValidationFailed("invalid TOTP code")
    await _execute(
        conn,
        "UPDATE users SET mfa_enabled = true, mfa_last_counter = %s WHERE id = %s",
        (counter, user_id),
    )
    return await _replace_recovery_codes(conn, user_id)


async def _check_user_proof(
    conn: DbConnection, settings: Settings, user_id: uuid.UUID, password: str, code: str
) -> None:
    row = await fetchone(
        conn,
        """
        SELECT id, password_hash, mfa_enabled, mfa_secret_enc, mfa_last_counter
        FROM users WHERE id = %s
        """,
        (user_id,),
    )
    if row is None:
        raise NotFound("User not found")
    if not verify_password(password, row["password_hash"]):
        raise Unauthenticated("invalid password")
    if not row["mfa_enabled"]:
        return
    secret = await _open_mfa_secret(conn, settings, row)
    counter = mfa.verify_totp(secret, code)
    if counter is not None and counter > (row["mfa_last_counter"] or 0):
        return
    used = await fetchone(
        conn,
        """
        UPDATE mfa_recovery_codes SET used_at = now()
        WHERE user_id = %s AND code_hash = %s AND used_at IS NULL
        RETURNING id
        """,
        (user_id, mfa.hash_recovery_code(code)),
    )
    if used is None:
        raise ValidationFailed("invalid MFA code")


async def disable_mfa(
    conn: DbConnection, settings: Settings, user_id: uuid.UUID, password: str, code: str
) -> None:
    await _check_user_proof(conn, settings, user_id, password, code)
    await _execute(
        conn,
        """
        UPDATE users SET mfa_enabled = false, mfa_secret_enc = NULL, mfa_last_counter = NULL
        WHERE id = %s
        """,
        (user_id,),
    )
    await _execute(conn, "DELETE FROM mfa_recovery_codes WHERE user_id = %s", (user_id,))


async def regenerate_recovery_codes(
    conn: DbConnection, settings: Settings, user_id: uuid.UUID, password: str, code: str
) -> list[str]:
    await _check_user_proof(conn, settings, user_id, password, code)
    return await _replace_recovery_codes(conn, user_id)


async def set_mfa_policy(
    conn: DbConnection, org_id: uuid.UUID, required_roles: list[str]
) -> list[str]:
    row = await fetchone(
        conn,
        """
        UPDATE orgs SET settings = settings || jsonb_build_object('mfa_required_roles', %s::jsonb)
        WHERE id = %s RETURNING settings -> 'mfa_required_roles' AS roles
        """,
        (Jsonb(required_roles), org_id),
    )
    assert row is not None
    return list(row["roles"] or [])


# --- Sessions -----------------------------------------------------------------


async def list_sessions(
    conn: DbConnection, user_id: uuid.UUID, current_session_id: uuid.UUID | None
) -> list[DbRow]:
    rows = await fetchall(
        conn,
        """
        SELECT id, org_id, ip::text AS ip, user_agent, created_at, last_used_at, expires_at
        FROM sessions
        WHERE user_id = %s AND revoked_at IS NULL AND expires_at > now()
        ORDER BY last_used_at DESC, id
        """,
        (user_id,),
    )
    for row in rows:
        row["current"] = row["id"] == current_session_id
    return rows


async def revoke_all_sessions(
    conn: DbConnection,
    user_id: uuid.UUID,
    *,
    keep_current: bool,
    current_session_id: uuid.UUID | None,
) -> int:
    if keep_current and current_session_id is not None:
        return await _execute(
            conn,
            """
            UPDATE sessions SET revoked_at = now()
            WHERE user_id = %s AND revoked_at IS NULL AND id <> %s
            """,
            (user_id, current_session_id),
        )
    return await _execute(
        conn,
        "UPDATE sessions SET revoked_at = now() WHERE user_id = %s AND revoked_at IS NULL",
        (user_id,),
    )


async def rotate_session(conn: DbConnection, session_id: uuid.UUID) -> tuple[str, str, datetime]:
    token = new_session_token()
    csrf = new_csrf_token()
    row = await fetchone(
        conn,
        """
        UPDATE sessions SET token_hash = %s, csrf_hash = %s
        WHERE id = %s AND revoked_at IS NULL
        RETURNING expires_at
        """,
        (sha256_hex(token), sha256_hex(csrf), session_id),
    )
    if row is None:
        raise Unauthenticated("session is no longer valid")
    return token, csrf, row["expires_at"]


# --- SSO providers ------------------------------------------------------------

_SSO_ROLE_RANK = (
    "owner",
    "admin",
    "compliance_officer",
    "approver",
    "developer",
    "auditor",
    "viewer",
)


def _sso_key(settings: Settings) -> bytes:
    return hashlib.sha256(("sso:" + settings.session_secret).encode()).digest()


def _sso_aad(org_id: uuid.UUID, provider_id: uuid.UUID) -> bytes:
    return f"sso-client-secret:{org_id}:{provider_id}".encode()


async def _seal_sso_secret(
    conn: DbConnection,
    key_provider: LocalKeyProvider,
    org_id: uuid.UUID,
    provider_id: uuid.UUID,
    secret: str,
) -> bytes:
    tenant_dek = await get_or_create_tenant_dek(conn, org_id, key_provider)
    return encrypt_payload(secret.encode(), tenant_dek, _sso_aad(org_id, provider_id))


async def decrypt_sso_secret(
    conn: DbConnection, key_provider: LocalKeyProvider, provider: DbRow
) -> str:
    tenant_dek = await get_or_create_tenant_dek(conn, provider["org_id"], key_provider)
    raw = decrypt_payload(
        provider["client_secret_enc"],
        tenant_dek,
        _sso_aad(provider["org_id"], provider["id"]),
    )
    return raw.decode()


async def find_org_by_slug(conn: DbConnection, slug: str) -> DbRow | None:
    return await fetchone(conn, "SELECT id, name, slug FROM vl_org_by_slug(%s)", (slug,))


async def list_sso_providers(conn: DbConnection, org_id: uuid.UUID) -> list[DbRow]:
    return await fetchall(
        conn,
        "SELECT * FROM sso_providers WHERE org_id = %s ORDER BY created_at, id",
        (org_id,),
    )


async def get_sso_provider(conn: DbConnection, org_id: uuid.UUID, provider_id: uuid.UUID) -> DbRow:
    row = await fetchone(
        conn, "SELECT * FROM sso_providers WHERE org_id = %s AND id = %s", (org_id, provider_id)
    )
    if row is None:
        raise NotFound("SSO provider not found")
    return row


async def pick_sso_provider(conn: DbConnection, org_id: uuid.UUID, domain: str | None) -> DbRow:
    providers = await list_sso_providers(conn, org_id)
    enabled = [provider for provider in providers if provider["enabled"]]
    if domain is not None:
        wanted = domain.strip().lower().lstrip("@")
        enabled = [p for p in enabled if wanted in {d.lower() for d in p["allowed_domains"]}]
    if not enabled:
        raise NotFound("no SSO provider is configured for this organization")
    return enabled[0]


async def create_sso_provider(
    conn: DbConnection,
    settings: Settings,
    key_provider: LocalKeyProvider,
    principal: Principal,
    payload: SsoProviderCreateRequest,
) -> DbRow:
    issuer = oidc.check_issuer(payload.issuer, allow_http_localhost=settings.env != "production")
    provider_id = uuid.uuid4()
    sealed = await _seal_sso_secret(
        conn, key_provider, principal.org_id, provider_id, payload.client_secret
    )
    row = await fetchone(
        conn,
        """
        INSERT INTO sso_providers (
            id, org_id, issuer, client_id, client_secret_enc, scopes,
            allowed_domains, default_role, group_role_map, enabled, created_by
        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        RETURNING *
        """,
        (
            provider_id,
            principal.org_id,
            issuer,
            payload.client_id,
            sealed,
            payload.scopes,
            payload.allowed_domains,
            payload.default_role,
            Jsonb(payload.group_role_map),
            payload.enabled,
            principal.user_id,
        ),
    )
    assert row is not None
    return row


async def update_sso_provider(
    conn: DbConnection,
    settings: Settings,
    key_provider: LocalKeyProvider,
    principal: Principal,
    provider_id: uuid.UUID,
    payload: SsoProviderUpdateRequest,
) -> DbRow:
    existing = await get_sso_provider(conn, principal.org_id, provider_id)
    issuer = existing["issuer"]
    if payload.issuer is not None:
        issuer = oidc.check_issuer(
            payload.issuer, allow_http_localhost=settings.env != "production"
        )
    sealed = existing["client_secret_enc"]
    if payload.client_secret is not None:
        sealed = await _seal_sso_secret(
            conn, key_provider, principal.org_id, provider_id, payload.client_secret
        )
    row = await fetchone(
        conn,
        """
        UPDATE sso_providers SET
            issuer = %s,
            client_id = COALESCE(%s, client_id),
            client_secret_enc = %s,
            scopes = COALESCE(%s, scopes),
            allowed_domains = COALESCE(%s, allowed_domains),
            default_role = COALESCE(%s, default_role),
            group_role_map = COALESCE(%s, group_role_map),
            enabled = COALESCE(%s, enabled),
            updated_at = now()
        WHERE org_id = %s AND id = %s
        RETURNING *
        """,
        (
            issuer,
            payload.client_id,
            sealed,
            payload.scopes,
            payload.allowed_domains,
            payload.default_role,
            Jsonb(payload.group_role_map) if payload.group_role_map is not None else None,
            payload.enabled,
            principal.org_id,
            provider_id,
        ),
    )
    assert row is not None
    return row


async def delete_sso_provider(
    conn: DbConnection, principal: Principal, provider_id: uuid.UUID
) -> None:
    deleted = await fetchone(
        conn,
        "DELETE FROM sso_providers WHERE org_id = %s AND id = %s RETURNING id",
        (principal.org_id, provider_id),
    )
    if deleted is None:
        raise NotFound("SSO provider not found")


def mapped_sso_role(provider: DbRow, claims: dict[str, Any]) -> str:
    """Pick the highest-privilege mapped role from the IdP groups (never Owner)."""
    groups = claims.get("groups", [])
    if isinstance(groups, str):
        groups = [groups]
    mapping = provider["group_role_map"] or {}
    best = str(provider["default_role"])
    for group in groups if isinstance(groups, list) else []:
        role = mapping.get(str(group))
        if (
            isinstance(role, str)
            and role in _SSO_ROLE_RANK
            and role != "owner"
            and _SSO_ROLE_RANK.index(role) < _SSO_ROLE_RANK.index(best)
        ):
            best = role
    return best


async def provision_sso_user(
    conn: DbConnection,
    settings: Settings,
    provider: DbRow,
    claims: dict[str, Any],
    *,
    ip: str | None,
    user_agent: str | None,
) -> AuthResult:
    """JIT-provision the SSO subject and open a session in the provider's org."""
    email = str(claims.get("email") or "").strip().lower()
    if not email or "@" not in email:
        raise Unauthenticated("the identity provider did not return an email")
    if claims.get("email_verified") is False:
        raise Forbidden("the identity provider reports the email as unverified")
    domain = email.rsplit("@", 1)[1]
    allowed = {str(item).lower().lstrip("@") for item in provider["allowed_domains"]}
    if domain not in allowed:
        raise Forbidden("email domain is not allowed for this SSO provider")

    org_id: uuid.UUID = provider["org_id"]
    role = mapped_sso_role(provider, claims)
    user = await fetchone(conn, "SELECT id, name, status FROM users WHERE email = %s", (email,))
    if user is None:
        user_id = uuid.uuid4()
        name = str(claims.get("name") or email.split("@")[0])[:120]
        await _execute(
            conn,
            "INSERT INTO users (id, email, password_hash, name) VALUES (%s, %s, %s, %s)",
            (user_id, email, hash_password(secrets.token_urlsafe(32)), name),
        )
    else:
        if user["status"] != "active":
            raise Forbidden("this user is disabled")
        user_id = user["id"]
        name = str(user["name"])
    await set_org(conn, org_id)
    membership = await fetchone(
        conn,
        "SELECT role FROM org_memberships WHERE org_id = %s AND user_id = %s",
        (org_id, user_id),
    )
    if membership is None:
        await _execute(
            conn,
            "INSERT INTO org_memberships (org_id, user_id, role) VALUES (%s, %s, %s)",
            (org_id, user_id, role),
        )
        final_role = role
    else:
        final_role = str(membership["role"])
    org = await fetchone(conn, "SELECT name, slug FROM orgs WHERE id = %s", (org_id,))
    assert org is not None
    token, csrf, expires_at = await _create_session(
        conn, settings, user_id=user_id, org_id=org_id, ip=ip, user_agent=user_agent
    )
    return AuthResult(
        user_id=user_id,
        email=email,
        name=name,
        org_id=org_id,
        org_name=org["name"],
        org_slug=org["slug"],
        role=final_role,
        session_token=token,
        csrf_token=csrf,
        expires_at=expires_at,
    )


# --- Transactional email flows ------------------------------------------------


async def create_invitation(
    conn: DbConnection,
    settings: Settings,
    sender: EmailSender,
    principal: Principal,
    payload: InvitationCreateRequest,
) -> DbRow:
    org = await fetchone(conn, "SELECT name FROM orgs WHERE id = %s", (principal.org_id,))
    assert org is not None
    token = secrets.token_urlsafe(32)
    expires_at = _utcnow() + timedelta(hours=settings.invitation_ttl_hours)
    try:
        row = await fetchone(
            conn,
            """
            INSERT INTO org_invitations (org_id, email, role, token_hash, invited_by, expires_at)
            VALUES (%s, %s, %s, %s, %s, %s)
            RETURNING *
            """,
            (
                principal.org_id,
                payload.email,
                payload.role,
                sha256_hex(token),
                principal.user_id,
                expires_at,
            ),
        )
    except psycopg.errors.UniqueViolation as exc:
        raise Conflict("an invitation for this email is already pending") from exc
    assert row is not None
    link = f"{web_base(settings)}/accept-invite?token={token}"
    body = (
        f"{principal.name or 'An administrator'} invited you to join {org['name']} "
        f"on VeritasLayer as {payload.role}."
    )
    await send_email(
        sender,
        OutboundEmail(
            to=payload.email,
            subject=f"You are invited to {org['name']} on VeritasLayer",
            text=text_with_link(
                f"{body}\nThis invitation expires in {settings.invitation_ttl_hours} hours.",
                link,
            ),
            html_body=html_with_link(body, link, "Accept the invitation"),
            category="invitation",
        ),
    )
    return row


async def list_invitations(conn: DbConnection, org_id: uuid.UUID) -> list[DbRow]:
    return await fetchall(
        conn,
        """
        SELECT * FROM org_invitations
        WHERE org_id = %s AND accepted_at IS NULL AND revoked_at IS NULL
        ORDER BY created_at DESC, id DESC
        """,
        (org_id,),
    )


async def revoke_invitation(
    conn: DbConnection, org_id: uuid.UUID, invitation_id: uuid.UUID
) -> None:
    row = await fetchone(
        conn,
        """
        UPDATE org_invitations SET revoked_at = now()
        WHERE org_id = %s AND id = %s AND accepted_at IS NULL AND revoked_at IS NULL
        RETURNING id
        """,
        (org_id, invitation_id),
    )
    if row is None:
        raise NotFound("Invitation not found")


async def accept_invitation(
    conn: DbConnection,
    settings: Settings,
    *,
    token: str,
    password: str,
    name: str,
    ip: str | None,
    user_agent: str | None,
) -> AuthResult:
    invitation = await fetchone(
        conn, "SELECT * FROM vl_invitation_by_token(%s)", (sha256_hex(token),)
    )
    invalid = ValidationFailed("invalid or expired invitation")
    if (
        invitation is None
        or invitation["accepted_at"] is not None
        or invitation["revoked_at"] is not None
        or invitation["expires_at"] <= _utcnow()
    ):
        raise invalid
    email = str(invitation["email"]).lower()
    user = await fetchone(
        conn,
        "SELECT id, name, status, password_hash FROM users WHERE email = %s",
        (email,),
    )
    if user is None:
        user_id = uuid.uuid4()
        display_name = name.strip()
        await _execute(
            conn,
            "INSERT INTO users (id, email, password_hash, name) VALUES (%s, %s, %s, %s)",
            (user_id, email, hash_password(password), display_name),
        )
    else:
        if user["status"] != "active" or not verify_password(password, user["password_hash"]):
            raise Unauthenticated("invalid invitation")
        user_id = user["id"]
        display_name = str(user["name"])
    org_id: uuid.UUID = invitation["org_id"]
    await set_org(conn, org_id)
    membership = await fetchone(
        conn,
        "SELECT 1 AS found FROM org_memberships WHERE org_id = %s AND user_id = %s",
        (org_id, user_id),
    )
    if membership is not None:
        raise Conflict("already a member of this organization")
    await _execute(
        conn,
        "INSERT INTO org_memberships (org_id, user_id, role) VALUES (%s, %s, %s)",
        (org_id, user_id, invitation["role"]),
    )
    await _execute(
        conn,
        "UPDATE org_invitations SET accepted_at = now() WHERE id = %s AND accepted_at IS NULL",
        (invitation["id"],),
    )
    org = await fetchone(conn, "SELECT name, slug FROM orgs WHERE id = %s", (org_id,))
    assert org is not None
    session_token, csrf, expires_at = await _create_session(
        conn, settings, user_id=user_id, org_id=org_id, ip=ip, user_agent=user_agent
    )
    return AuthResult(
        user_id=user_id,
        email=email,
        name=display_name,
        org_id=org_id,
        org_name=org["name"],
        org_slug=org["slug"],
        role=str(invitation["role"]),
        session_token=session_token,
        csrf_token=csrf,
        expires_at=expires_at,
    )


async def enforce_email_rate_limit(
    conn: DbConnection, settings: Settings, *, ip: str | None, email: str
) -> None:
    keys = [f"email:ip:{sha256_hex(ip or 'unknown')}", f"email:acct:{sha256_hex(email)}"]
    allowed, retry_after = await fixed_window(conn, keys, settings.rate_limit_email_per_min)
    await conn.commit()  # counters must survive a rejection
    if not allowed:
        raise RateLimited("too many email requests; try again later", retry_after=retry_after)


async def request_password_reset(
    conn: DbConnection, settings: Settings, sender: EmailSender, email: str
) -> None:
    """Send a reset link when the account exists; never reveal which case applied."""
    user = await fetchone(conn, "SELECT id, email, status FROM users WHERE email = %s", (email,))
    if user is None or user["status"] != "active":
        return
    token = secrets.token_urlsafe(32)
    await _execute(
        conn,
        """
        INSERT INTO password_reset_tokens (user_id, token_hash, expires_at)
        VALUES (%s, %s, %s)
        """,
        (
            user["id"],
            sha256_hex(token),
            _utcnow() + timedelta(minutes=settings.password_reset_ttl_minutes),
        ),
    )
    link = f"{web_base(settings)}/reset-password?token={token}"
    body = (
        "A password reset was requested for your VeritasLayer account. "
        f"The link expires in {settings.password_reset_ttl_minutes} minutes. "
        "If this was not you, ignore this email."
    )
    await send_email(
        sender,
        OutboundEmail(
            to=str(user["email"]),
            subject="Reset your VeritasLayer password",
            text=text_with_link(body, link),
            html_body=html_with_link(body, link, "Reset your password"),
            category="password_reset",
        ),
    )


async def reset_password(conn: DbConnection, token: str, password: str) -> None:
    row = await fetchone(
        conn,
        """
        SELECT id, user_id, expires_at, used_at FROM password_reset_tokens
        WHERE token_hash = %s
        """,
        (sha256_hex(token),),
    )
    if row is None or row["used_at"] is not None or row["expires_at"] <= _utcnow():
        raise ValidationFailed("invalid or expired reset token")
    await _execute(
        conn,
        "UPDATE users SET password_hash = %s WHERE id = %s",
        (hash_password(password), row["user_id"]),
    )
    await _execute(
        conn,
        "UPDATE password_reset_tokens SET used_at = now() WHERE user_id = %s AND used_at IS NULL",
        (row["user_id"],),
    )
    # Sessions are a tenant table under RLS and there is no tenant context here;
    # the narrow SECURITY DEFINER function revokes every live session for the user.
    await _execute(conn, "SELECT vl_revoke_user_sessions(%s)", (row["user_id"],))


async def notify_approval_requested(
    conn: DbConnection,
    settings: Settings,
    sender: EmailSender,
    *,
    org_id: uuid.UUID,
    approval_id: uuid.UUID,
    title: str,
    required_role: str,
) -> int:
    """Email members who can decide a new approval. Best effort, returns recipients."""
    recipients = await fetchall(
        conn,
        """
        SELECT u.email FROM org_memberships m JOIN users u ON u.id = m.user_id
        WHERE m.org_id = %s AND m.role = %s
        """,
        (org_id, required_role),
    )
    if not recipients:
        recipients = await fetchall(
            conn,
            """
            SELECT u.email FROM org_memberships m JOIN users u ON u.id = m.user_id
            WHERE m.org_id = %s AND m.role IN ('owner', 'admin')
            """,
            (org_id,),
        )
    link = f"{web_base(settings)}/approvals/{approval_id}"
    sent = 0
    for recipient in recipients:
        delivered = await send_email(
            sender,
            OutboundEmail(
                to=str(recipient["email"]),
                subject=f"Approval requested: {title}",
                text=text_with_link(f"An approval is waiting for a {required_role}: {title}", link),
                category="approval",
            ),
        )
        sent += 1 if delivered else 0
    return sent


def as_user_context(result: AuthResult) -> AuthContext:
    return AuthContext(
        auth="session",
        user=UserSummary(id=result.user_id, email=result.email, name=result.name),
        org=OrgSummary(
            id=result.org_id,
            name=result.org_name,
            slug=result.org_slug,
            role=result.role,
        ),
        scopes=[],
        session_expires_at=result.expires_at,
    )
