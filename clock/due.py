from dataclasses import dataclass

from clock.source import MinuteClock


@dataclass(frozen=True)
class DueCheck:
    due_minute: int
    actual_minute: int

    @property
    def due(self) -> bool:
        return self.actual_minute >= self.due_minute


def check_due(clock: MinuteClock, due_minute: int) -> DueCheck:
    return DueCheck(due_minute, clock.now())
