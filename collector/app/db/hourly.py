"""Reading a window from an hourly rollup without losing its first, partial hour."""

from __future__ import annotations

from datetime import datetime, timedelta


def first_full_hour(start: datetime) -> datetime:
    """The first hour boundary at or after `start`. A window starting at
    15:30 reads 15:30-16:00 from the raw rows and the rollup's buckets from
    16:00 on: its 15:00 bucket holds events from before the window."""
    floor = start.replace(minute=0, second=0, microsecond=0)
    return floor if floor == start else floor + timedelta(hours=1)
