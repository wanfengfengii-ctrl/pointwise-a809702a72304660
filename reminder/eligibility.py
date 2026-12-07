import json
import sqlite3
from dataclasses import asdict, dataclass

from program.session import BusinessError, encode_json, transaction
from reminder.events import event_for_occurrence
from reminder.receipt import receipt


@dataclass(frozen=True)
class Disposition:
    request_no: str
    session_id: str
    occurrence_id: str
    arrangement_id: str
    status: str
    receipt: dict | None = None

    def wire(self) -> dict:
        return asdict(self)


def init_eligibility(db: sqlite3.Connection) -> None:
    db.executescript('''
        CREATE TABLE IF NOT EXISTS stopped_arrangements (
            session_id TEXT NOT NULL,
            occurrence_id TEXT NOT NULL,
            arrangement_id TEXT NOT NULL,
            PRIMARY KEY (session_id, occurrence_id, arrangement_id)
        );
        CREATE TABLE IF NOT EXISTS dispositions (
            request_no TEXT PRIMARY KEY,
            body TEXT NOT NULL
        );
    ''')


def check_eligibility(db: sqlite3.Connection, session_id: str, occurrence_id: str, arrangement_id: str) -> str:
    stopped = db.execute('''
        SELECT 1 FROM stopped_arrangements WHERE session_id = ? AND occurrence_id = ? AND arrangement_id = ?
    ''', (session_id, occurrence_id, arrangement_id)).fetchone()
    if stopped is not None:
        return 'stale_arrangement'
    if event_for_occurrence(db, session_id, occurrence_id) is not None:
        return 'already_sent'
    return 'eligible'


def read_disposition(db: sqlite3.Connection, request_no: str) -> Disposition | None:
    row = db.execute('SELECT body FROM dispositions WHERE request_no = ?', (request_no,)).fetchone()
    return Disposition(**json.loads(row['body'])) if row is not None else None


def settle_old_arrangement(db: sqlite3.Connection, request_no: str, session_id: str,
                           occurrence_id: str, arrangement_id: str) -> Disposition:
    reference = session_id, occurrence_id, arrangement_id
    with transaction(db):
        known = read_disposition(db, request_no)
        if known is not None:
            if (known.session_id, known.occurrence_id, known.arrangement_id) != reference:
                raise BusinessError('wrong_parameters', 409)
            return known
        event = event_for_occurrence(db, session_id, occurrence_id)
        if event is None:
            db.execute('INSERT INTO stopped_arrangements VALUES (?, ?, ?) ON CONFLICT DO NOTHING', reference)
            result = Disposition(request_no, *reference, 'stopped')
        else:
            original = receipt(db, event.request_no)
            if event.arrangement_id != arrangement_id or original['status'] != 'sent':
                return Disposition(request_no, *reference, 'pending')
            result = Disposition(request_no, *reference, 'sent', original)
        db.execute('INSERT INTO dispositions VALUES (?, ?)', (request_no, encode_json(result.wire())))
        return result
