import re
from dataclasses import dataclass

from clock.calendar import Calendar


class CivilTimeError(ValueError):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class ResolvedTime:
    local_time: str
    appearance: int
    actual_minute: int


def resolve_civil_time(calendar: Calendar, local_time: object, appearance: object = None) -> ResolvedTime:
    if local_time is None or local_time == '':
        raise CivilTimeError('missing_local_time')
    if not isinstance(local_time, str) or re.fullmatch(r'(?:[01][0-9]|2[0-3]):[0-5][0-9]', local_time) is None:
        raise CivilTimeError('invalid_local_time')
    hour, minute = map(int, local_time.split(':'))
    candidates = calendar.candidates(hour * 60 + minute)
    if not candidates:
        raise CivilTimeError('nonexistent_local_time')
    if appearance is None:
        if len(candidates) != 1:
            raise CivilTimeError('ambiguous_local_time')
        appearance = 1
    if type(appearance) is not int or not 1 <= appearance <= len(candidates):
        raise CivilTimeError('invalid_appearance')
    return ResolvedTime(local_time, appearance, candidates[appearance - 1])
