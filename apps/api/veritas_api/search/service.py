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

_SEARCH_SQL = """
WITH q AS (SELECT websearch_to_tsquery('english', %(q)s) AS query)
SELECT * FROM (
    SELECT
        'decision' AS kind,
        d.decision_id AS id,
        coalesce(d.summary, d.decision_type) AS title,
        concat_ws(' · ', a.name, d.decision_type, d.outcome) AS subtitle,
        d.project_id,
        d.occurred_at,
        ts_rank(
            to_tsvector(
                'english',
                coalesce(d.summary, '') || ' ' || d.decision_type || ' ' || coalesce(d.outcome, '')
            ),
            q.query
        ) AS rank,
        ts_headline(
            'english',
            coalesce(d.summary, d.decision_type),
            q.query,
            'MaxFragments=2, MaxWords=24, MinWords=6'
        ) AS snippet
    FROM decisions d
    LEFT JOIN agents a ON a.id = d.agent_id AND a.org_id = d.org_id
    CROSS JOIN q
    WHERE d.org_id = %(org_id)s
      AND to_tsvector(
              'english',
              coalesce(d.summary, '') || ' ' || d.decision_type || ' ' || coalesce(d.outcome, '')
          ) @@ q.query
    UNION ALL
    SELECT
        'trace' AS kind,
        t.trace_id AS id,
        coalesce(t.name, t.trace_id) AS title,
        concat_ws(' · ', t.status, ag.name) AS subtitle,
        t.project_id,
        t.started_at AS occurred_at,
        ts_rank(to_tsvector('english', coalesce(t.name, '')), q.query) AS rank,
        ts_headline(
            'english', coalesce(t.name, t.trace_id), q.query,
            'MaxFragments=2, MaxWords=24, MinWords=6'
        ) AS snippet
    FROM traces t
    LEFT JOIN agents ag ON ag.id = t.agent_id AND ag.org_id = t.org_id
    CROSS JOIN q
    WHERE t.org_id = %(org_id)s
      AND to_tsvector('english', coalesce(t.name, '')) @@ q.query
    UNION ALL
    SELECT
        'agent' AS kind,
        a.id::text AS id,
        a.name AS title,
        concat_ws(' · ', a.version, a.risk_class) AS subtitle,
        a.project_id,
        a.created_at AS occurred_at,
        ts_rank(to_tsvector('english', a.name || ' ' || a.version), q.query) AS rank,
        ts_headline(
            'english', a.name || ' ' || a.version, q.query,
            'MaxFragments=2, MaxWords=24, MinWords=6'
        ) AS snippet
    FROM agents a
    CROSS JOIN q
    WHERE a.org_id = %(org_id)s
      AND to_tsvector('english', a.name || ' ' || a.version) @@ q.query
) results
WHERE (%(kind)s::text IS NULL OR kind = %(kind)s)
  AND (%(project_id)s::uuid IS NULL OR project_id = %(project_id)s)
  AND (%(from_time)s::timestamptz IS NULL OR occurred_at >= %(from_time)s)
  AND (%(to_time)s::timestamptz IS NULL OR occurred_at <= %(to_time)s)
  AND (
      %(cursor_ts)s::timestamptz IS NULL
      OR (occurred_at, kind, id) <
         (%(cursor_ts)s, %(cursor_kind)s::text, %(cursor_id)s::text)
  )
ORDER BY occurred_at DESC, kind, id
LIMIT %(limit)s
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
