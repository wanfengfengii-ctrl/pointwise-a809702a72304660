from collections.abc import Callable
from dataclasses import replace

from bulletin.records import Amendment, Arrangement, BulletinStore
from clock.resolve import CivilTimeError, resolve_civil_time
from program.session import BusinessError, encode_json, get_session, require_id, transaction


def receipt_matches(receipt: object, arrangement: Arrangement) -> bool:
    if not isinstance(receipt, dict) or receipt.get('status') != 'sent':
        return False
    event = receipt.get('event')
    if not isinstance(event, dict):
        return False
    expected = {
        'session_id': arrangement.session_id,
        'occurrence_id': arrangement.occurrence_id,
        'arrangement_id': arrangement.arrangement_id,
        'title': arrangement.title,
        'local_time': arrangement.local_time,
        'appearance': arrangement.appearance,
        'due_minute': arrangement.actual_minute,
    }
    event_id = event.get('event_id')
    actual = event.get('actual_minute')
    return (
        all(event.get(field) == value for field, value in expected.items())
        and type(event_id) is int and event_id > 0
        and type(actual) is int and actual >= arrangement.actual_minute
        and isinstance(event.get('message'), str) and bool(event['message'])
        and isinstance(event.get('request_no'), str) and bool(event['request_no'])
        and receipt.get('request_no') == event['request_no']
        and receipt.get('receipt_no') == f'receipt-{event_id}'
    )


class AmendmentService:
    def __init__(self, store: BulletinStore, settle: Callable[[dict], dict | None]):
        self.store = store
        self.settle = settle

    def _prepare(self, request_no: str, params: dict) -> Amendment:
        known = self.store.find_amendment(request_no)
        if known is not None:
            if encode_json(known.params) != encode_json(params):
                raise BusinessError('wrong_parameters', 409)
            return known
        session = get_session(self.store.db, params['session_id'])
        old = self.store.read_confirmed(session.session_id).for_occurrence(params['occurrence_id'])
        link = self.store.read_lead_link(session.session_id)
        if link is not None and link['source'] == old.occurrence_id:
            raise BusinessError('lead_source_bound', 409)
        try:
            resolved = resolve_civil_time(session.calendar, params['local_time'], params['appearance'])
        except CivilTimeError as error:
            raise BusinessError(error.code, occurrence_id=old.occurrence_id) from error
        replacement = replace(old, local_time=resolved.local_time, appearance=resolved.appearance,
                              actual_minute=resolved.actual_minute, revision=old.revision + 1)
        amendment = Amendment(request_no, params, old, replacement)
        self.store.save_pending(amendment)
        return amendment

    def _lead_receipt_matches(self, receipt: object, amendment: Amendment, link: dict) -> bool:
        if not isinstance(receipt, dict):
            return False
        source = self.store.read_confirmed(amendment.old.session_id).for_occurrence(link['source'])
        if not receipt_matches(receipt, source):
            return False
        event = receipt.get('event')
        return (isinstance(event, dict)
                and event.get('lead_target') == amendment.old.occurrence_id
                and type(event.get('lead_until')) is int
                and event['lead_until'] > amendment.replacement.actual_minute)

    def amend(self, body: dict) -> Amendment:
        request_no = require_id(body.get('request_no'), 'request_no')
        params = {
            'session_id': require_id(body.get('session_id'), 'session_id'),
            'occurrence_id': require_id(body.get('occurrence_id'), 'occurrence_id'),
            'local_time': body.get('local_time'),
            'appearance': body.get('appearance'),
        }
        with transaction(self.store.db):
            amendment = self._prepare(request_no, params)
            link = self.store.read_lead_link(amendment.old.session_id)
        if amendment.status != 'pending':
            return amendment

        old = amendment.old
        reference = {'request_no': request_no, 'session_id': old.session_id,
                     'occurrence_id': old.occurrence_id, 'arrangement_id': old.arrangement_id}
        if link is not None and old.occurrence_id == link['target']:
            reference.update(proposed_minute=amendment.replacement.actual_minute,
                             old_minute=old.actual_minute,
                             lead_source=link['source'], lead_minutes=link['minutes'])
        disposition = self.settle(reference)

        with transaction(self.store.db):
            current = self.store.find_amendment(request_no)
            if current.status != 'pending':
                return current
            if disposition is None or any(disposition.get(field) != value for field, value in reference.items()):
                return current
            status = disposition.get('status')
            receipt = disposition.get('receipt')
            if status == 'stopped' and receipt is None:
                return self.store.confirm_replacement(current)
            if status == 'sent' and receipt_matches(receipt, old):
                return self.store.save_conflict(current, receipt)
            if (status == 'lead_conflict' and link is not None
                    and self._lead_receipt_matches(receipt, current, link)):
                return self.store.save_conflict(current, receipt)
            return current
