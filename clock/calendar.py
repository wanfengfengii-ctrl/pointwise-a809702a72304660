from dataclasses import asdict, dataclass

from clock.cutover import ClockSegment, project_local_minute, validate_segments


@dataclass(frozen=True)
class Calendar:
    segments: tuple[ClockSegment, ...]

    def candidates(self, local_minute: int) -> tuple[int, ...]:
        candidates = []
        for segment in self.segments:
            projected = project_local_minute(segment, local_minute)
            if projected is not None:
                candidates.append(projected)
        return tuple(sorted(candidates))

    def wire(self) -> list[dict]:
        return [asdict(segment) for segment in self.segments]


def build_calendar(raw: object) -> Calendar:
    if not isinstance(raw, list):
        raise ValueError('segments must be an array')
    segments = []
    for entry in raw:
        if not isinstance(entry, dict) or set(entry) != {'actual_start', 'actual_end', 'local_start'}:
            raise ValueError('each segment needs actual_start, actual_end and local_start')
        segments.append(ClockSegment(**entry))
    return Calendar(validate_segments(segments))
