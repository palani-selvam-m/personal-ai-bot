"""When something repeats, written the way cron writes it: minute, hour, day, month, weekday."""

from collections.abc import Iterator
from datetime import datetime, timedelta

from assistant.domain.errors import DomainError

FIELDS = (("minute", 0, 59), ("hour", 0, 23), ("day", 1, 31), ("month", 1, 12), ("weekday", 0, 7))
MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
WEEKDAYS = ("sun", "mon", "tue", "wed", "thu", "fri", "sat")
NAMES = {
    "month": {name: number for number, name in enumerate(MONTHS, 1)},
    "weekday": {name: number for number, name in enumerate(WEEKDAYS)},
}
LOOK_AHEAD = 366  # days


class Cron:
    def __init__(self, text: str) -> None:
        parts = text.lower().split()
        if len(parts) != len(FIELDS):
            raise DomainError(
                f"{text!r} is not a time to repeat at. It needs five parts: minute, hour, day, "
                "month and weekday, such as 0 9 * * 1-5."
            )
        read = [_read(part, *field) for part, field in zip(parts, FIELDS, strict=True)]
        self._minutes, self._hours, self._days, self._months, weekdays = read
        self._weekdays = {day % 7 for day in weekdays}  # Sunday is 0 and 7
        # As in cron: if both are given, either of them is enough.
        self._either = not parts[2].startswith("*") and not parts[4].startswith("*")

    def after(self, moment: datetime) -> Iterator[datetime]:
        """The times after `moment`, in its time zone, for about a year."""
        start = moment.replace(hour=0, minute=0, second=0, microsecond=0)
        for ahead in range(LOOK_AHEAD + 1):
            day = start + timedelta(days=ahead)
            if not self._on(day):
                continue
            for hour in sorted(self._hours):
                for minute in sorted(self._minutes):
                    if (found := day.replace(hour=hour, minute=minute)) > moment:
                        yield found

    def _on(self, day: datetime) -> bool:
        if day.month not in self._months:
            return False
        fits = day.day in self._days, day.isoweekday() % 7 in self._weekdays
        return any(fits) if self._either else all(fits)


def _read(text: str, name: str, low: int, high: int) -> set[int]:
    """One part: *, 5, 1-5, */15, 9-17/2, mon-fri, or several of these with commas."""
    found: set[int] = set()
    for item in text.split(","):
        span, _, step = item.partition("/")
        first, _, last = span.partition("-")
        try:
            by = int(step) if "/" in item else 1
            if span == "*":
                start, end = low, high
            else:
                start = _number(first, name)
                end = _number(last, name) if "-" in span else high if "/" in item else start
        except ValueError:
            raise DomainError(f"{text!r} is not a {name}.") from None
        if by < 1 or not low <= start <= end <= high:
            raise DomainError(f"{text!r} is not a {name} from {low} to {high}.")
        found.update(range(start, end + 1, by))
    return found


def _number(text: str, name: str) -> int:
    return NAMES.get(name, {}).get(text) if text in NAMES.get(name, {}) else int(text)
