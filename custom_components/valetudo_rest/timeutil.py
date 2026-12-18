"""Valetudo stores DND and timer times in UTC; HA shows and sets them in local time."""

from __future__ import annotations

from datetime import UTC, datetime, time
from typing import Any

from homeassistant.util import dt as dt_util


def utc_to_local(hour: int, minute: int) -> tuple[time, int]:
    """UTC hour/minute (today) -> local time and day shift (-1, 0, +1)."""
    now = dt_util.utcnow()
    utc = datetime(now.year, now.month, now.day, hour, minute, tzinfo=UTC)
    local = utc.astimezone(dt_util.get_default_time_zone())
    return local.time().replace(tzinfo=None), (local.date() - utc.date()).days


def local_to_utc(value: time) -> dict[str, int]:
    """Local time (today) -> Valetudo {"hour", "minute"} in UTC."""
    today = dt_util.now().date()
    local = datetime.combine(today, value.replace(tzinfo=None), tzinfo=dt_util.get_default_time_zone())
    utc = local.astimezone(UTC)
    return {"hour": utc.hour, "minute": utc.minute}


def fmt_local(t: dict[str, Any] | None) -> str | None:
    if not t:
        return None
    local, _ = utc_to_local(int(t.get("hour", 0)), int(t.get("minute", 0)))
    return local.strftime("%H:%M")
