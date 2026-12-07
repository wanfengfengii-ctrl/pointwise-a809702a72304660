from dataclasses import dataclass

from clock.calendar import Calendar
from clock.resolve import CivilTimeError, ResolvedTime, resolve_civil_time
from program.occurrence import Occurrence
from program.session import BusinessError


@dataclass(frozen=True)
class ScheduledOccurrence:
    occurrence: Occurrence
    time: ResolvedTime


def compile_sequence(calendar: Calendar, inputs: tuple[tuple[Occurrence, object, object], ...]) -> tuple[ScheduledOccurrence, ...]:
    scheduled = []
    for occurrence, local_time, appearance in inputs:
        try:
            resolved = resolve_civil_time(calendar, local_time, appearance)
        except CivilTimeError as error:
            raise BusinessError(error.code, occurrence_id=occurrence.occurrence_id) from error
        scheduled.append(ScheduledOccurrence(occurrence, resolved))
    return tuple(sorted(scheduled, key=lambda item: (item.time.actual_minute, item.occurrence.host_order)))
