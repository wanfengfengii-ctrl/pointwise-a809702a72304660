from dataclasses import dataclass


@dataclass(frozen=True)
class ClockSegment:
    actual_start: int
    actual_end: int
    local_start: int


def project_local_minute(segment: ClockSegment, local_minute: int) -> int | None:
    actual_minute = segment.actual_start + local_minute - segment.local_start
    if segment.actual_start <= actual_minute < segment.actual_end:
        return actual_minute
    return None


def validate_segments(segments: list[ClockSegment]) -> tuple[ClockSegment, ...]:
    if not segments:
        raise ValueError('a calendar needs at least one segment')
    for segment in segments:
        fields = segment.actual_start, segment.actual_end, segment.local_start
        if any(type(value) is not int for value in fields):
            raise ValueError('segment values must be integer minutes')
        duration = segment.actual_end - segment.actual_start
        if duration <= 0 or not 0 <= segment.local_start < 1440:
            raise ValueError('invalid segment bounds')
        if segment.local_start + duration > 1440:
            raise ValueError('segment extends beyond the local day')
    ordered = tuple(sorted(segments, key=lambda segment: segment.actual_start))
    for previous, current in zip(ordered, ordered[1:]):
        if previous.actual_end > current.actual_start:
            raise ValueError('actual-time segments overlap')
    return ordered
