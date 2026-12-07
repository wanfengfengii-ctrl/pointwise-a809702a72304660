from bulletin.records import Amendment, BulletinStore, Confirmed
from program.session import get_session, require_id, transaction


def view(store: BulletinStore, session_id: str) -> Confirmed:
    get_session(store.db, session_id)
    return store.read_confirmed(session_id)


def offer_arrangement(store: BulletinStore, session_id: str, occurrence_id: str) -> dict:
    occurrence_id = require_id(occurrence_id, 'occurrence_id')
    return view(store, session_id).for_occurrence(occurrence_id).wire()


def read_handover_basis(store: BulletinStore, session_id: str) -> tuple[Confirmed, tuple[Amendment, ...]]:
    with transaction(store.db, write=False):
        return view(store, session_id), store.read_conflicts(session_id)
