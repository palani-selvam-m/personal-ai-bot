"""The times the monitoring page looks at, and when something there needs a look. No AI decides."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal

State = Literal["quiet", "good", "slow", "failing"]
Range = Literal["1h", "24h", "7d", "30d"]
# How many parts a range has, and how long each is. Days begin at midnight.
PARTS: dict[Range, tuple[int, timedelta]] = {
    "1h": (12, timedelta(minutes=5)),
    "24h": (24, timedelta(hours=1)),
    "7d": (7, timedelta(days=1)),
    "30d": (30, timedelta(days=1)),
}
ENOUGH = 5  # lookups; fewer say nothing about the speed
TIMES_SLOWER = 2
NOTICEABLE = 1  # second more than usual; less is not worth a look
SOME_FAILED = 3
SHARE_FAILED = 0.1


@dataclass(frozen=True)
class Window:
    """`edges`: where each part begins, and the end of the last one, which is still under way."""

    edges: tuple[datetime, ...]
    now: datetime
    # The same time one range earlier, as far as this one has come.
    earlier: datetime
    earlier_end: datetime

    @property
    def since(self) -> datetime:
        return self.edges[0]


def window(name: Range, now: datetime) -> Window:
    """`now` in the time zone that the days go by."""
    parts, length = PARTS[name]
    if length >= timedelta(days=1):
        last = now.replace(hour=0, minute=0, second=0, microsecond=0)
    else:
        minutes = int(length.total_seconds() // 60)
        last = now.replace(minute=now.minute // minutes * minutes % 60, second=0, microsecond=0)
        now, last = now.astimezone(UTC), last.astimezone(UTC)  # clocks may be put back meanwhile
    edges = tuple(last + length * n for n in range(1 - parts, 2))
    return Window(edges, now, edges[0] - length * parts, now - length * parts)


def state(calls: int, failures: int, typical: float | None, usual: float | None) -> State:
    """`usual`: how long it typically took in the days before."""
    if not calls:
        return "quiet"
    if many_failed(calls, failures):
        return "failing"
    if calls >= ENOUGH and typical is not None and usual is not None:
        if typical > usual * TIMES_SLOWER and typical - usual > NOTICEABLE:
            return "slow"
    return "good"


def many_failed(calls: int, failures: int) -> bool:
    return failures >= SOME_FAILED and failures >= calls * SHARE_FAILED


def attention(apps: list[dict], parts: list[dict]) -> list[dict]:
    """What needs a look: apps that fail or are slow now, and the part with the most failures."""
    found = [
        {"what": "app", **{k: app[k] for k in ("name", "state", "typical", "usual", "failures")}}
        for app in apps
        if app["state"] in ("slow", "failing")
    ]
    bad = [p for p in parts if many_failed(p["requests"], p["failures"])]
    if bad:
        worst = max(bad, key=lambda p: p["failures"])
        found.append({"what": "failures", "failures": worst["failures"], "at": worst["at"],
                      "until": worst["until"]})  # fmt: skip
    return found
