"""Per-tenant monthly LLM explanation budget (DESIGN §9.3 step 9).

Template explanations are free; only non-template generations count. Exceeding
the budget falls back to the template with a visible reason - it never fails
ingest or the explain request.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from ..db import DbConnection, fetchone
from ..settings import Settings


@dataclass(frozen=True)
class BudgetStatus:
    allowed: bool
    used: int
    limit: int
    remaining: int
    reason: str | None = None


async def explanation_budget(
    conn: DbConnection, org_id: uuid.UUID, settings: Settings
) -> BudgetStatus:
    row = await fetchone(
        conn,
        """
        SELECT count(*) AS used FROM explanations
        WHERE org_id = %s AND provider <> 'none'
          AND created_at >= date_trunc('month', now())
        """,
        (org_id,),
    )
    used = int(row["used"]) if row is not None else 0
    limit = settings.llm_monthly_explanation_cap
    allowed = used < limit
    return BudgetStatus(
        allowed=allowed,
        used=used,
        limit=limit,
        remaining=max(0, limit - used),
        reason=None if allowed else "monthly explanation budget exhausted; template used",
    )
