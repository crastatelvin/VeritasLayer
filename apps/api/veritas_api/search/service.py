"""Postgres full-text search over redacted projections (DESIGN §9.10).

Searches only text that is already redacted and stored in the tenant database:
decision summaries/types/outcomes, trace names and agent names/versions. Encrypted
payloads are never indexed, and every query runs under forced RLS.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from ..db import DbConnection, DbRow, fetchall

# The GIN expression indexes (0014_search.sql) can only be used when the
# tsquery predicate reaches the index as an index qual. Forced RLS treats
# non-leakproof operators such as tsvector @@ tsquery as security-barrier
# quals, so an inline tenant query scanned the whole hot window. vl_search
# (0023_search_function.sql) runs the same explicitly org-scoped query as the
# schema owner and builds ts_rank/ts_headline only for the final page.
_SEARCH_SQL = """
SELECT kind, id, title, subtitle, project_id, occurred_at, snippet
FROM vl_search(
    %(org_id)s,
    %(q)s,
    %(kind)s,
    %(project_id)s,
    %(from_time)s,
    %(to_time)s,
    %(cursor_ts)s,
    %(cursor_kind)s,
    %(cursor_id)s,
    %(limit)s
)
ORDER BY occurred_at DESC, kind, id
"""


def _result(row: DbRow) -> dict[str, Any]:
    kind = row["kind"]
    return {
        "kind": kind,
        "id": row["id"],
        "title": row["title"],
        "subtitle": row["subtitle"],
        "project_id": row["project_id"],
        "occurred_at": row["occurred_at"],
        "snippet": row["snippet"],
        "href": f"/decisions/{row['id']}" if kind == "decision" else None,
    }


async def search(
    conn: DbConnection,
    org_id: uuid.UUID,
    *,
    query: str,
    kind: str | None,
    project_id: uuid.UUID | None,
    from_time: datetime | None,
    to_time: datetime | None,
    limit: int,
    after: tuple[datetime, str, str] | None,
) -> list[dict[str, Any]]:
    cursor_ts, cursor_kind, cursor_id = after if after is not None else (None, None, None)
    rows = await fetchall(
        conn,
        _SEARCH_SQL,
        {
            "q": query,
            "org_id": org_id,
            "kind": kind,
            "project_id": project_id,
            "from_time": from_time,
            "to_time": to_time,
            "cursor_ts": cursor_ts,
            "cursor_kind": cursor_kind,
            "cursor_id": cursor_id,
            "limit": limit,
        },
    )
    return [_result(row) for row in rows]


__all__ = ["search"]
