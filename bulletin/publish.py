from dataclasses import replace

from bulletin.records import Arrangement, BulletinStore, Confirmed
from program.draft import load_publication_candidate
from program.sequence import ScheduledOccurrence
from program.session import BusinessError, transaction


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


def validate_lead_link(raw: object) -> dict:
    if not isinstance(raw, dict) or set(raw) != {'source', 'target', 'minutes'}:
        raise BusinessError('invalid_lead_link')
    source, target, minutes = raw['source'], raw['target'], raw['minutes']
    if not isinstance(source, str) or not isinstance(target, str) or source == target:
        raise BusinessError('invalid_lead_link')
    if type(minutes) is not int or minutes < 1:
        raise BusinessError('invalid_lead_link')
    return {'source': source, 'target': target, 'minutes': minutes}


def check_lead_link_arrangements(link: dict, arrangements: tuple[Arrangement, ...]) -> None:
    by_occurrence = {item.occurrence_id: item for item in arrangements}
    source = by_occurrence.get(link['source'])
    target = by_occurrence.get(link['target'])
    if source is None or target is None or not source.actual_minute < target.actual_minute:
        raise BusinessError('invalid_lead_link')


def publish(store: BulletinStore, session_id: str, draft_id: str, lead_link: object = None) -> Confirmed:
    with transaction(store.db):
        established = store.read_lead_link(session_id)
        first_publication = store.read_confirmed(session_id).edition == 0
        link = established
        if lead_link is not None:
            declared = validate_lead_link(lead_link)
            if established is not None:
                if declared != established:
                    raise BusinessError('lead_link_conflict', 409)
            elif not first_publication:
                raise BusinessError('lead_link_conflict', 409)
            else:
                link = declared
        sequence = load_publication_candidate(store.db, session_id, draft_id)
        candidates = assemble_arrangements(sequence)
        if established is None and link is not None:
            check_lead_link_arrangements(link, candidates)
        confirmed = store.save_publication(session_id, candidates)
        if established is None and link is not None:
            store.save_lead_link(session_id, link)
        return replace(confirmed, lead_link=link)
