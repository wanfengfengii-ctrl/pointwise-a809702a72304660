import sqlite3
from dataclasses import asdict, dataclass

from program.session import BusinessError


@dataclass(frozen=True)
class ReminderEvent:
    event_id: int
    session_id: str
    occurrence_id: str
    arrangement_id: str
    request_no: str
    title: str
    local_time: str
    appearance: int
    due_minute: int
    actual_minute: int
    message: str
    lead_target: str | None = None
    lead_until: int | None = None

    def wire(self) -> dict:
        result = asdict(self)
        if self.lead_target is None:
            del result['lead_target']
            del result['lead_until']
        return result


def init_events(db: sqlite3.Connection) -> None:
    db.execute('''
        CREATE TABLE IF NOT EXISTS reminder_events (
            event_id INTEGER PRIMARY KEY,
            session_id TEXT NOT NULL,
            occurrence_id TEXT NOT NULL,
            arrangement_id TEXT NOT NULL,
            request_no TEXT NOT NULL UNIQUE,
            title TEXT NOT NULL,
            local_time TEXT NOT NULL,
            appearance INTEGER NOT NULL,
            due_minute INTEGER NOT NULL,
            actual_minute INTEGER NOT NULL CHECK (actual_minute >= due_minute),
            message TEXT NOT NULL,
            lead_target TEXT,
            lead_until INTEGER,
            UNIQUE (session_id, occurrence_id)
        )
    ''')


def append_event(db: sqlite3.Connection, *, session_id: str, occurrence_id: str, arrangement_id: str,
                 request_no: str, title: str, local_time: str, appearance: int,
                 due_minute: int, actual_minute: int, message: str,
                 lead_target: str | None = None, lead_until: int | None = None) -> ReminderEvent:
    cursor = db.execute('''
        INSERT INTO reminder_events (
            session_id, occurrence_id, arrangement_id, request_no, title, local_time,
            appearance, due_minute, actual_minute, message, lead_target, lead_until
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    ''', (session_id, occurrence_id, arrangement_id, request_no, title, local_time,
          appearance, due_minute, actual_minute, message, lead_target, lead_until))
    return read_event(db, cursor.lastrowid)


def _event(row: sqlite3.Row | None) -> ReminderEvent | None:
    return ReminderEvent(**dict(row)) if row is not None else None


def read_event(db: sqlite3.Connection, event_id: int) -> ReminderEvent | None:
    return _event(db.execute('SELECT * FROM reminder_events WHERE event_id = ?', (event_id,)).fetchone())


def event_for_occurrence(db: sqlite3.Connection, session_id: str, occurrence_id: str) -> ReminderEvent | None:
    return _event(db.execute('SELECT * FROM reminder_events WHERE session_id = ? AND occurrence_id = ?',
                             (session_id, occurrence_id)).fetchone())


def list_events(db: sqlite3.Connection, after: object = 0, limit: object = 100) -> list[dict]:
    if type(after) is not int or not 0 <= after <= 2**63 - 1 or type(limit) is not int or not 1 <= limit <= 100:
        raise BusinessError('invalid_event_page')
    rows = db.execute('SELECT * FROM reminder_events WHERE event_id > ? ORDER BY event_id LIMIT ?', (after, limit))
    return [_event(row).wire() for row in rows]
