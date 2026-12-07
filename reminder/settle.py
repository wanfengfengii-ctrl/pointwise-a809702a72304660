import sqlite3

from clock.source import MinuteClock
from program.session import BusinessError, encode_json, transaction
from reminder.eligibility import Disposition, read_disposition
from reminder.events import event_for_occurrence
from reminder.ingest import taken_for_occurrence
from reminder.policy import LEAD_POLICY
from reminder.receipt import receipt


def _lead_verdict(db: sqlite3.Connection, clock: MinuteClock, session_id: str, lead_source: str,
                  lead_minutes: int, old_minute: int, proposed_minute: int) -> tuple[str, dict | None] | None:
    """Decide how a lead-target amendment interacts with the source's wait commitment.

    Returns None when the amendment may proceed under the original rules, otherwise a
    (status, receipt) pair for a transient disposition that leaves the old arrangement valid.
    """
    lead_event = event_for_occurrence(db, session_id, lead_source)
    if lead_event is not None:
        if lead_event.lead_until is not None and proposed_minute < lead_event.lead_until:
            original = receipt(db, lead_event.request_no)
            if original['status'] == 'sent':
                return 'lead_conflict', original
            return 'pending', None
        return None
    if LEAD_POLICY != 'lead-first':
        return None
    taken = taken_for_occurrence(db, session_id, lead_source)
    if not taken:
        return None
    earliest_send = max(clock.now(), taken[0].actual_minute)
    if earliest_send + lead_minutes <= old_minute and earliest_send + lead_minutes > proposed_minute:
        return 'deferred', None
    return None


def settle_old_arrangement(db: sqlite3.Connection, request_no: str, session_id: str,
                           occurrence_id: str, arrangement_id: str, *,
                           proposed_minute: int | None = None, old_minute: int | None = None,
                           lead_source: str | None = None, lead_minutes: int | None = None,
                           clock: MinuteClock | None = None) -> Disposition:
    reference = session_id, occurrence_id, arrangement_id
    lead_fields = {}
    if lead_source is not None:
        lead_fields = {'proposed_minute': proposed_minute, 'old_minute': old_minute,
                       'lead_source': lead_source, 'lead_minutes': lead_minutes}
    with transaction(db):
        known = read_disposition(db, request_no)
        if known is not None:
            if (known.session_id, known.occurrence_id, known.arrangement_id) != reference:
                raise BusinessError('wrong_parameters', 409)
            return known
        event = event_for_occurrence(db, session_id, occurrence_id)
        if event is None:
            if lead_source is not None:
                verdict = _lead_verdict(db, clock, session_id, lead_source, lead_minutes,
                                        old_minute, proposed_minute)
                if verdict is not None:
                    status, verdict_receipt = verdict
                    return Disposition(request_no, *reference, status, verdict_receipt, **lead_fields)
            db.execute('INSERT INTO stopped_arrangements VALUES (?, ?, ?) ON CONFLICT DO NOTHING', reference)
            result = Disposition(request_no, *reference, 'stopped', None, **lead_fields)
        else:
            original = receipt(db, event.request_no)
            if event.arrangement_id != arrangement_id or original['status'] != 'sent':
                return Disposition(request_no, *reference, 'pending', None, **lead_fields)
            result = Disposition(request_no, *reference, 'sent', original, **lead_fields)
        db.execute('INSERT INTO dispositions VALUES (?, ?)', (request_no, encode_json(result.wire())))
        return result
