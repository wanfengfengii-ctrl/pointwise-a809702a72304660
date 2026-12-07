import json
import sqlite3
from dataclasses import asdict, dataclass

from reminder.events import event_for_occurrence


@dataclass(frozen=True)
class Disposition:
    request_no: str
    session_id: str
    occurrence_id: str
    arrangement_id: str
    status: str
    receipt: dict | None = None
    proposed_minute: int | None = None
    old_minute: int | None = None
    lead_source: str | None = None
    lead_minutes: int | None = None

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


def is_stopped(db: sqlite3.Connection, session_id: str, occurrence_id: str, arrangement_id: str) -> bool:
    return db.execute('''
        SELECT 1 FROM stopped_arrangements WHERE session_id = ? AND occurrence_id = ? AND arrangement_id = ?
    ''', (session_id, occurrence_id, arrangement_id)).fetchone() is not None


def check_eligibility(db: sqlite3.Connection, session_id: str, occurrence_id: str, arrangement_id: str) -> str:
    if is_stopped(db, session_id, occurrence_id, arrangement_id):
        return 'stale_arrangement'
    if event_for_occurrence(db, session_id, occurrence_id) is not None:
        return 'already_sent'
    return 'eligible'


def read_disposition(db: sqlite3.Connection, request_no: str) -> Disposition | None:
    row = db.execute('SELECT body FROM dispositions WHERE request_no = ?', (request_no,)).fetchone()
    return Disposition(**json.loads(row['body'])) if row is not None else None
