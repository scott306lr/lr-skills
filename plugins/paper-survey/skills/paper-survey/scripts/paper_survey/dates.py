"""When papers came out.

A date is a text, 2024-05-03, or 2024-05 or 2024 when no more of it is known. So nothing
can show a month or a day that nobody stated.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable

# A date as people may write it, so 2026-1-31 too: see `padded`.
DATE = re.compile(r"\d{4}(?:-(?:0?[1-9]|1[0-2])(?:-(?:0?[1-9]|[12]\d|3[01]))?)?(?!\d)")


def padded(date: str) -> str:
    """A date that a person wrote, in the form of all others. "" stays as it is."""
    return "-".join(part.zfill(2) for part in date.split("-") if part)


def in_years(date: str) -> float:
    """Where a date is in time, in years as 2026.5, to sort by and to draw at. One that
    lacks its day or its month is in the middle of what it leaves open."""
    year, *rest = map(int, date.split("-"))
    if not rest:
        return year + 0.5
    month, *days = rest
    return year + (month - 1 + (days[0] - 0.5 if days else 15.5) / 31) / 12


def is_after(date: str, day: str) -> bool:
    """Whether a date is surely later than this day."""
    return date > day[: len(date)]


def in_order(dates: Iterable[str]) -> tuple[str, ...]:
    """These dates, the first one first. One that a fuller date fits into, as 2024-05-03
    does into 2024, says nothing more and is left out."""
    known = {date for date in dates if date}
    fullest = [d for d in known if not any(o != d and o.startswith(d) for o in known)]
    return tuple(sorted(fullest, key=lambda date: (in_years(date), date)))


def years_in(dates: Iterable[str]) -> tuple[int, ...]:
    """The years of these dates, each once."""
    return tuple(dict.fromkeys(int(date[:4]) for date in dates))
