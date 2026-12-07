import json
import re
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass

from clock.calendar import Calendar, build_calendar


class BusinessError(Exception):
    def __init__(self, code: str, http_status: int = 400, **details):
        super().__init__(code)
        self.http_status = http_status
        self.body = {'status': code, **details}


def require_id(value: object, field: str) -> str:
    if not isinstance(value, str) or re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,79}', value) is None:
        raise BusinessError('invalid_identifier', field=field)
    return value


def encode_json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def open_db(path) -> sqlite3.Connection:
    db = sqlite3.connect(path, timeout=5, isolation_level=None)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA foreign_keys = ON')
    return db


@contextmanager
def transaction(db: sqlite3.Connection, *, write: bool = True):
    db.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
    try:
        yield
        db.commit()
    except BaseException:
        db.rollback()
        raise


@dataclass(frozen=True)
class Session:
    session_id: str
    calendar: Calendar

    def wire(self) -> dict:
        return {'session_id': self.session_id, 'segments': self.calendar.wire()}


def init_sessions(db: sqlite3.Connection) -> None:
    db.execute('''
        CREATE TABLE IF NOT EXISTS sessions (
            session_id TEXT PRIMARY KEY,
            segments TEXT NOT NULL
        )
    ''')


def register_session(db: sqlite3.Connection, session_id: str, segments: object, *, preserve: bool = False) -> Session:
    session_id = require_id(session_id, 'session_id')
    row = db.execute('SELECT segments FROM sessions WHERE session_id = ?', (session_id,)).fetchone()
    if row is not None and preserve:
        return Session(session_id, build_calendar(json.loads(row['segments'])))
    try:
        calendar = build_calendar(segments)
    except ValueError as error:
        raise BusinessError('invalid_calendar', detail=str(error)) from error
    serialized = encode_json(calendar.wire())
    if row is None:
        db.execute('INSERT INTO sessions VALUES (?, ?)', (session_id, serialized))
    elif row['segments'] != serialized:
        raise BusinessError('session_calendar_conflict', 409)
    return Session(session_id, calendar)


def get_session(db: sqlite3.Connection, session_id: str) -> Session:
    session_id = require_id(session_id, 'session_id')
    row = db.execute('SELECT segments FROM sessions WHERE session_id = ?', (session_id,)).fetchone()
    if row is None:
        raise BusinessError('unknown_session', 404)
    return Session(session_id, build_calendar(json.loads(row['segments'])))
