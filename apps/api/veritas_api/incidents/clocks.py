"""EU AI Act Art. 73 reporting clocks for incidents.

These are planning aids, not legal advice: the operator decides whether an
incident is reportable and which clock applies. Durations are calendar-day
offsets in UTC (the regulation speaks of days from awareness), so a deadline is
exactly ``awareness_at + N days`` regardless of the local offset or DST at
either end.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

CLOCK_DURATIONS: dict[str, timedelta] = {
    "none": timedelta(0),
    "general": timedelta(days=15),
    "death": timedelta(days=10),
    "widespread": timedelta(days=2),
}

CLOCK_LABELS: dict[str, str] = {
    "none": "No regulatory clock",
    "general": "15 days — general serious incident (Art. 73(2))",
    "death": "10 days — death or serious harm to health (Art. 73(3))",
    "widespread": "2 days — widespread infringement or critical infrastructure (Art. 73(4))",
}

# Default clock suggested by severity; the operator can always override it.
SEVERITY_DEFAULT_CLOCK: dict[str, str] = {
    "low": "general",
    "medium": "general",
    "high": "death",
    "critical": "widespread",
}


def as_utc(value: datetime) -> datetime:
    """Normalize a timestamp to UTC (naive input is treated as UTC)."""
    return value.astimezone(UTC) if value.tzinfo is not None else value.replace(tzinfo=UTC)


def default_clock_for_severity(severity: str) -> str:
    """Suggested Art. 73 clock for a severity (always overridable)."""
    return SEVERITY_DEFAULT_CLOCK.get(severity, "general")


def deadline_for(awareness_at: datetime | None, clock_kind: str) -> datetime | None:
    """Deadline in UTC for an awareness time and clock, or None without one."""
    if awareness_at is None or clock_kind == "none":
        return None
    duration = CLOCK_DURATIONS.get(clock_kind)
    if duration is None:
        raise ValueError(f"unknown Art. 73 clock: {clock_kind!r}")
    return as_utc(awareness_at) + duration


def remaining(deadline_at: datetime | None, now: datetime | None = None) -> timedelta | None:
    """Time left (negative when overdue) until a deadline."""
    if deadline_at is None:
        return None
    current = as_utc(now) if now is not None else datetime.now(UTC)
    return as_utc(deadline_at) - current
