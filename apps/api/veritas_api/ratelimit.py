"""Fixed-window rate limiting backed by the ``rate_limits`` table.

Counters are keyed by an opaque bucket string (IP hash, token hash, org id), so
no raw addresses, keys or cookies are stored. The window is a UTC minute-aligned
bucket; rejected requests still count, which keeps the limit effective.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from .db import DbConnection, fetchone


def window_start(now: datetime | None = None, window_seconds: int = 60) -> datetime:
    moment = now or datetime.now(UTC)
    epoch = int(moment.timestamp())
    return datetime.fromtimestamp(epoch - epoch % window_seconds, tz=UTC)


async def fixed_window(
    conn: DbConnection,
    keys: list[str],
    limit: int,
    *,
    window_seconds: int = 60,
) -> tuple[bool, int]:
    """Count this request in every bucket. Returns ``(allowed, retry_after)``."""
    if limit <= 0:
        return True, 0
    start = window_start(window_seconds=window_seconds)
    highest = 0
    for key in keys:
        row = await fetchone(
            conn,
            """
            INSERT INTO rate_limits (key, window_start, count) VALUES (%s, %s, 1)
            ON CONFLICT (key, window_start) DO UPDATE SET count = rate_limits.count + 1
            RETURNING count
            """,
            (key, start),
        )
        highest = max(highest, int(row["count"]) if row is not None else 0)
    if highest > limit:
        retry_after = max(
            1, int((start + timedelta(seconds=window_seconds) - datetime.now(UTC)).total_seconds())
        )
        return False, retry_after
    return True, 0


__all__ = ["fixed_window", "window_start"]
