import time
from typing import Protocol


class MinuteClock(Protocol):
    def now(self) -> int:
        """Return the current actual minute on the service time axis."""


class SystemClock:
    def now(self) -> int:
        return time.time_ns() // 60_000_000_000
