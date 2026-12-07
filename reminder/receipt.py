import sqlite3
from dataclasses import dataclass

from program.session import BusinessError
from reminder.events import ReminderEvent, event_for_occurrence, read_event


@dataclass(frozen=True)
class Receipt:
    request_no: str
    receipt_no: str
    event: ReminderEvent

    def wire(self) -> dict:
        return {'status': 'sent', 'request_no': self.request_no, 'receipt_no': self.receipt_no,
                'event': self.event.wire()}


def init_receipts(db: sqlite3.Connection) -> None:
    db.executescript('''
        CREATE TABLE IF NOT EXISTS send_requests (
            request_no TEXT PRIMARY KEY,
            session_id TEXT NOT NULL,
            occurrence_id TEXT NOT NULL,
            arrangement_id TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS first_receipts (
            request_no TEXT PRIMARY KEY REFERENCES send_requests(request_no),
            event_id INTEGER NOT NULL UNIQUE REFERENCES reminder_events(event_id),
            receipt_no TEXT NOT NULL UNIQUE
        );
    ''')


def bind_send_request(db: sqlite3.Connection, request_no: str, session_id: str,
                      occurrence_id: str, arrangement_id: str) -> None:
    bound = db.execute('''
        SELECT session_id, occurrence_id, arrangement_id FROM send_requests WHERE request_no = ?
    ''', (request_no,)).fetchone()
    supplied = session_id, occurrence_id, arrangement_id
    if bound is None:
        db.execute('INSERT INTO send_requests VALUES (?, ?, ?, ?)', (request_no, *supplied))
    elif tuple(bound) != supplied:
        raise BusinessError('wrong_parameters', 409)


def save_first_receipt(db: sqlite3.Connection, event: ReminderEvent) -> Receipt:
    original = Receipt(event.request_no, f'receipt-{event.event_id}', event)
    db.execute('INSERT INTO first_receipts VALUES (?, ?, ?)', (original.request_no, event.event_id, original.receipt_no))
    return original


def receipt(db: sqlite3.Connection, request_no: str) -> dict:
    row = db.execute('SELECT event_id, receipt_no FROM first_receipts WHERE request_no = ?', (request_no,)).fetchone()
    if row is None:
        return {'status': 'not_sent', 'request_no': request_no}
    event = read_event(db, row['event_id'])
    if event is None or event.request_no != request_no:
        return {'status': 'pending', 'request_no': request_no}
    return Receipt(request_no, row['receipt_no'], event).wire()


def receipt_for_occurrence(db: sqlite3.Connection, session_id: str, occurrence_id: str) -> dict:
    reference = {'session_id': session_id, 'occurrence_id': occurrence_id}
    event = event_for_occurrence(db, session_id, occurrence_id)
    if event is None:
        return {'status': 'not_sent', **reference}
    result = receipt(db, event.request_no)
    if result['status'] != 'sent':
        return {'status': 'pending', **reference}
    return {**result, **reference}
