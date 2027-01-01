"""The sales team's dates. They hold exactly what the original ones do."""

import re
from datetime import date

_ISO = re.compile(r"(\d{4})-(\d\d)-(\d\d)")
_DAY_FIRST = re.compile(r"(\d\d)/(\d\d)/(\d{4})")


def day_first(value: str) -> str:
    """`2026-04-03` to `03/04/2026`."""
    found = _ISO.fullmatch(value)
    if found is None:
        raise ValueError(f"not a date: {value!r}")
    year, month, day = found.groups()
    return f"{day}/{month}/{year}"


def from_day_first(value: str) -> str:
    """A date in a request. Raises ValueError for any other format, or a day that does not exist."""
    found = _DAY_FIRST.fullmatch(value)
    if found is None:
        raise ValueError(value)
    day, month, year = map(int, found.groups())
    return date(year, month, day).isoformat()
