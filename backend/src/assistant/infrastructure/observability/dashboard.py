"""What the monitoring page shows. Worked out once for everyone who has it open."""

import asyncio
import time
from collections import defaultdict
from datetime import datetime
from zoneinfo import ZoneInfo

from assistant.domain.policies.health import Range, attention, state, window
from assistant.infrastructure.live.hub import LiveHub
from assistant.infrastructure.persistence.traces import PostgresTraces

FRESH = 30  # seconds, although nothing was announced: time goes on, and with it the range


class Dashboard:
    def __init__(self, traces: PostgresTraces, live: LiveHub, zone: str) -> None:
        self._traces = traces
        self._live = live
        self._zone = zone
        self._kept: dict[Range, tuple[float, dict]] = {}
        self._one_at_a_time: defaultdict[Range, asyncio.Lock] = defaultdict(asyncio.Lock)
        self._version = 0

    def changed(self) -> None:
        """Something new was saved. Open pages read again, and the first of them works it out."""
        self._version += 1
        self._kept.clear()
        self._live.everyone("activity")

    async def read(self, name: Range) -> dict:
        async with self._one_at_a_time[name]:
            kept = self._kept.get(name)
            if kept is None or time.monotonic() - kept[0] > FRESH:
                version = self._version
                kept = (time.monotonic(), await self._work_out(name))
                if version == self._version:
                    self._kept[name] = kept
        return {**kept[1], "online": self._live.online()}

    async def _work_out(self, name: Range) -> dict:
        now = datetime.now(ZoneInfo(self._zone))
        found = await self._traces.metrics(window(name, now), self._zone)
        for row in (*found["tools"], *found["apps"]):
            row["state"] = state(row["calls"], row["failures"], row["typical"], row["usual"])
        return {
            **found,
            "zone": self._zone,
            "at": now,
            "attention": attention(found["apps"], found["parts"]),
        }
