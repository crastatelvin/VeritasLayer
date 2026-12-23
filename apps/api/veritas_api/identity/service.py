"""Authentication and API-key persistence.

All SQL lives here (CONVENTIONS §2). Tenant-scoped statements rely on the
connection's ``app.org_id`` (forced RLS); authentication lookups go through the
narrow SECURITY DEFINER functions in ``0003_auth.sql`` because they happen
before a tenant context exists.
"""

from __future__ import annotations

import hashlib
import re
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import psycopg
from psycopg.types.json import Jsonb

from ..crypto import decrypt_payload, encrypt_payload
from ..db import DbConnection, DbRow, fetchall, fetchone, set_org
from ..errors import (
    Conflict,
    Forbidden,
    NotFound,
    RateLimited,
    Unauthenticated,
    ValidationFailed,
)
from ..settings import Settings
from . import mfa
from .passwords import hash_password, verify_password
from .schemas import (
    ApiKeyCreateRequest,
    AuthContext,
    LoginRequest,
    OrgSummary,
    RegisterRequest,
    UserSummary,
)
from .tokens import api_key_hash, generate_api_key, new_csrf_token, new_session_token, sha256_hex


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
    user = await fetchone(
        conn,
        "SELECT email, name, status, mfa_enabled FROM users WHERE id = %s",
        (row["user_id"],),
    )
    if user is None or user["status"] != "active":
        return None
    org = await fetchone(
        conn, "SELECT name, slug, settings FROM orgs WHERE id = %s", (row["org_id"],)
    )
    membership = await fetchone(
        conn,
        "SELECT role FROM org_memberships WHERE org_id = %s AND user_id = %s",
        (row["org_id"], row["user_id"]),
    )
    if org is None or membership is None:  # pragma: no cover - RLS-guaranteed consistency
        return None
    await _execute(
        conn, "UPDATE sessions SET last_used_at = now() WHERE id = %s", (row["session_id"],)
    )
    required_roles = (org["settings"] or {}).get("mfa_required_roles") or []
    return SessionAuth(
        session_id=row["session_id"],
        user_id=row["user_id"],
        email=user["email"],
        name=user["name"],
        org_id=row["org_id"],
        org_name=org["name"],
        org_slug=org["slug"],
        role=membership["role"],
        csrf_hash=row["csrf_hash"],
        expires_at=row["expires_at"],
        mfa_required=bool(membership["role"] in required_roles and not user["mfa_enabled"]),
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
    org = await fetchone(conn, "SELECT name, slug FROM orgs WHERE id = %s", (row["org_id"],))
    if org is None:  # pragma: no cover - FK guarantees the org exists
        return None
    # Touch last_used_at at most once a minute per key: the hot path authenticates
    # on every evaluation, and a write (plus its WAL fsync) per request is pure
    # overhead that also churns the table for autovacuum. The creator is always
    # resolved so the two-person policy rule keeps its accountable identity.
    key_meta = await fetchone(
        conn,
        """
        WITH touched AS (
            UPDATE api_keys SET last_used_at = now()
            WHERE id = %s
              AND (last_used_at IS NULL OR last_used_at < now() - interval '1 minute')
            RETURNING created_by
        )
        SELECT created_by FROM touched
        UNION ALL
        SELECT created_by FROM api_keys
        WHERE id = %s AND NOT EXISTS (SELECT 1 FROM touched)
        LIMIT 1
        """,
        (row["key_id"], row["key_id"]),
    )
    return ApiKeyAuth(
        key_id=row["key_id"],
        org_id=row["org_id"],
        org_name=org["name"],
        org_slug=org["slug"],
        project_id=row["project_id"],
        scopes=frozenset(row["scopes"]),
        created_by=key_meta["created_by"] if key_meta is not None else None,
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
