from dataclasses import replace

from bulletin.records import Amendment, BulletinStore, Confirmed
from program.session import get_session, require_id, transaction


def view(store: BulletinStore, session_id: str) -> Confirmed:
    get_session(store.db, session_id)
    confirmed = store.read_confirmed(session_id)
    return replace(confirmed, lead_link=store.read_lead_link(session_id))


def offer_arrangement(store: BulletinStore, session_id: str, occurrence_id: str) -> dict:
    occurrence_id = require_id(occurrence_id, 'occurrence_id')
    confirmed = view(store, session_id)
    arrangement = confirmed.for_occurrence(occurrence_id)
    offer = arrangement.wire()
    link = confirmed.lead_link
    if link is not None and link['source'] == occurrence_id:
        target = confirmed.for_occurrence(link['target'])
        offer['lead'] = {
            'target': target.occurrence_id,
            'minutes': link['minutes'],
            'target_minute': target.actual_minute,
            'target_revision': target.revision,
            'target_title': target.title,
        }
    return offer


def read_handover_basis(store: BulletinStore, session_id: str) -> tuple[Confirmed, tuple[Amendment, ...]]:
    with transaction(store.db, write=False):
        return view(store, session_id), store.read_conflicts(session_id)
