import sqlite3

from clock.due import check_due
from clock.source import MinuteClock
from program.session import transaction
from reminder.eligibility import check_eligibility
from reminder.events import append_event
from reminder.ingest import load_taken
from reminder.receipt import bind_send_request, receipt, save_first_receipt


def send(db: sqlite3.Connection, clock: MinuteClock, session_id: str, occurrence_id: str,
         arrangement_id: str, request_no: str) -> dict:
    reference = session_id, occurrence_id, arrangement_id
    with transaction(db):
        bind_send_request(db, request_no, *reference)
        original = receipt(db, request_no)
        if original['status'] != 'not_sent':
            return original
        state = check_eligibility(db, *reference)
        if state != 'eligible':
            return {'status': state, 'request_no': request_no}
        taken = load_taken(db, *reference)
        if taken is None:
            return {'status': 'not_taken', 'request_no': request_no}
        due = check_due(clock, taken.actual_minute)
        if not due.due:
            return {'status': 'not_due', 'request_no': request_no,
                    'due_minute': due.due_minute, 'actual_minute': due.actual_minute}
        event = append_event(
            db, session_id=session_id, occurrence_id=occurrence_id, arrangement_id=arrangement_id,
            request_no=request_no, title=taken.title, local_time=taken.local_time, appearance=taken.appearance,
            due_minute=due.due_minute, actual_minute=due.actual_minute,
            message=f'{taken.title} · {taken.local_time}（第{taken.appearance}次）',
        )
        return save_first_receipt(db, event).wire()
