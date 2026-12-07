from bulletin.records import Arrangement, BulletinStore, Confirmed
from program.draft import load_publication_candidate
from program.sequence import ScheduledOccurrence
from program.session import transaction


def assemble_arrangements(sequence: tuple[ScheduledOccurrence, ...]) -> tuple[Arrangement, ...]:
    return tuple(Arrangement(
        session_id=item.occurrence.session_id,
        occurrence_id=item.occurrence.occurrence_id,
        title=item.occurrence.title,
        host_order=item.occurrence.host_order,
        local_time=item.time.local_time,
        appearance=item.time.appearance,
        actual_minute=item.time.actual_minute,
    ) for item in sequence)


def publish(store: BulletinStore, session_id: str, draft_id: str) -> Confirmed:
    with transaction(store.db):
        sequence = load_publication_candidate(store.db, session_id, draft_id)
        return store.save_publication(session_id, assemble_arrangements(sequence))
