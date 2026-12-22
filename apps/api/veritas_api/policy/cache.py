"""In-process cache of compiled active policies, invalidated by NOTIFY.

The hot path evaluates only what is already compiled in memory. A cache miss
loads every active policy version applicable to an organization (or a project)
from Postgres and compiles it once. Activation, retirement and rollback send a
transactional ``policy.changed`` NOTIFY carrying the organization id; every API
process listens on that channel and drops its cached engines for the tenant.
The listener also clears the whole cache whenever it (re)connects so a missed
notification cannot leave a stale engine behind after a disconnect.
"""

from __future__ import annotations

import asyncio
import contextlib
import uuid
from dataclasses import dataclass

import psycopg

from ..db import DbConnection, DbRow, fetchall, tenant_connection
from ..log import get_logger
from ..settings import Settings
from .engine import PolicyEngine
from .spec import PolicySpec

__all__ = [
    "POLICY_CHANNEL",
    "ActivePolicies",
    "PolicyCache",
    "apply_policy_notification",
    "fetch_active_policy_rows",
    "load_active_policies",
    "run_policy_listener",
]

POLICY_CHANNEL = "policy.changed"

_log = get_logger("policy.cache")


@dataclass(frozen=True)
class ActivePolicies:
    """Compiled engines for one tenant scope plus active version ids and specs."""

    engine: PolicyEngine
    version_ids: dict[str, uuid.UUID]
    specs: dict[str, PolicySpec]


class PolicyCache:
    """Per-process compiled policy engines keyed by ``(org_id, project_id)``."""

    def __init__(self) -> None:
        self._entries: dict[tuple[uuid.UUID, uuid.UUID | None], ActivePolicies] = {}
        self._lock = asyncio.Lock()

    def peek(self, org_id: uuid.UUID, project_id: uuid.UUID | None) -> ActivePolicies | None:
        return self._entries.get((org_id, project_id))

    def set(self, org_id: uuid.UUID, project_id: uuid.UUID | None, active: ActivePolicies) -> None:
        self._entries[(org_id, project_id)] = active

    def invalidate(self, org_id: uuid.UUID) -> None:
        for key in [key for key in self._entries if key[0] == org_id]:
            self._entries.pop(key, None)

    def invalidate_all(self) -> None:
        self._entries.clear()

    def __len__(self) -> int:
        return len(self._entries)

    async def get_or_load(
        self, settings: Settings, org_id: uuid.UUID, project_id: uuid.UUID | None
    ) -> ActivePolicies:
        """Return cached compiled policies, loading them once on a miss."""
        key = (org_id, project_id)
        cached = self._entries.get(key)
        if cached is not None:
            return cached
        async with self._lock:
            cached = self._entries.get(key)
            if cached is not None:
                return cached
            active = await load_active_policies(settings, org_id, project_id)
            self._entries[key] = active
            return active


async def fetch_active_policy_rows(
    conn: DbConnection, org_id: uuid.UUID, project_id: uuid.UUID | None
) -> list[DbRow]:
    """Every active policy version applicable to ``project_id``.

    Org-wide policies (``project_id IS NULL``) apply everywhere; project-scoped
    policies apply only when the effective project matches. With no effective
    project only org-wide policies are returned.
    """
    return await fetchall(
        conn,
        """
        SELECT p.id AS policy_id, v.id AS version_id, v.spec
        FROM policies p
        JOIN policy_versions v
          ON v.org_id = p.org_id AND v.policy_id = p.id
        WHERE p.org_id = %s
          AND v.status = 'active'
          AND (p.project_id IS NULL OR p.project_id = %s::uuid)
        ORDER BY p.id
        """,
        (org_id, project_id),
    )


async def load_active_policies(
    settings: Settings, org_id: uuid.UUID, project_id: uuid.UUID | None
) -> ActivePolicies:
    """Load and compile every active policy applicable to ``project_id``."""
    async with tenant_connection(settings, org_id=org_id) as conn:
        rows = await fetch_active_policy_rows(conn, org_id, project_id)
    specs: list[PolicySpec] = []
    version_ids: dict[str, uuid.UUID] = {}
    by_id: dict[str, PolicySpec] = {}
    for row in rows:
        spec = PolicySpec.model_validate(row["spec"])
        specs.append(spec)
        by_id[spec.id] = spec
        version_ids[spec.id] = uuid.UUID(str(row["version_id"]))
    return ActivePolicies(engine=PolicyEngine(specs), version_ids=version_ids, specs=by_id)


def apply_policy_notification(cache: PolicyCache, payload: str | None) -> None:
    """Drop an organization's cached engines from a NOTIFY payload."""
    if not payload:
        cache.invalidate_all()
        return
    try:
        org_id = uuid.UUID(payload)
    except ValueError:
        cache.invalidate_all()
        return
    cache.invalidate(org_id)


async def run_policy_listener(
    settings: Settings,
    cache: PolicyCache,
    *,
    reconnect_delay: float = 0.5,
) -> None:
    """Listen for ``policy.changed`` NOTIFY messages until cancelled."""
    while True:
        conn: psycopg.AsyncConnection[object] | None = None
        try:
            conn = await psycopg.AsyncConnection.connect(
                settings.database_url, autocommit=True, connect_timeout=3
            )
            await conn.execute(f'LISTEN "{POLICY_CHANNEL}"')
            # Anything cached before the subscription existed could miss a change.
            cache.invalidate_all()
            while True:
                try:
                    async for notify in conn.notifies(timeout=1.0):
                        apply_policy_notification(cache, notify.payload)
                except TimeoutError:
                    continue
        except asyncio.CancelledError:
            raise
        except Exception:
            _log.warning(
                "policy listener connection lost; reconnecting",
                extra={"event": "policy_listener_reconnect"},
            )
            await asyncio.sleep(reconnect_delay)
        finally:
            if conn is not None:
                with contextlib.suppress(Exception):
                    await conn.close()
