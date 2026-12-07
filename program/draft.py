import json
import sqlite3
from dataclasses import dataclass

from program.occurrence import Occurrence, register_occurrences
from program.sequence import ScheduledOccurrence, compile_sequence
from program.session import BusinessError, encode_json, get_session, require_id


@dataclass(frozen=True)
class DraftItem:
    occurrence: Occurrence
    local_time: object
    appearance: object

    def wire(self) -> dict:
        return {
            'occurrence_id': self.occurrence.occurrence_id,
            'title': self.occurrence.title,
            'host_order': self.occurrence.host_order,
            'local_time': self.local_time,
            'appearance': self.appearance,
        }


@dataclass(frozen=True)
class Draft:
    session_id: str
    draft_id: str
    items: tuple[DraftItem, ...]

    def wire(self) -> dict:
        return {
            'session_id': self.session_id,
            'draft_id': self.draft_id,
            'items': [item.wire() for item in self.items],
        }


def init_drafts(db: sqlite3.Connection) -> None:
    db.executescript('''
        CREATE TABLE IF NOT EXISTS drafts (
            session_id TEXT NOT NULL REFERENCES sessions(session_id),
            draft_id TEXT NOT NULL,
            PRIMARY KEY (session_id, draft_id)
        );
        CREATE TABLE IF NOT EXISTS draft_items (
            session_id TEXT NOT NULL,
            draft_id TEXT NOT NULL,
            position INTEGER NOT NULL,
            occurrence_id TEXT NOT NULL,
            title TEXT NOT NULL,
            host_order INTEGER NOT NULL,
            local_time TEXT NOT NULL,
            appearance TEXT NOT NULL,
            PRIMARY KEY (session_id, draft_id, position),
            FOREIGN KEY (session_id, draft_id) REFERENCES drafts(session_id, draft_id),
            FOREIGN KEY (session_id, occurrence_id) REFERENCES occurrences(session_id, occurrence_id)
        );
    ''')


def _has_draft(db: sqlite3.Connection, session_id: str, draft_id: str) -> bool:
    return db.execute('SELECT 1 FROM drafts WHERE session_id = ? AND draft_id = ?', (session_id, draft_id)).fetchone() is not None


def save_draft(db: sqlite3.Connection, session_id: str, draft_id: str, items: object) -> Draft:
    draft_id = require_id(draft_id, 'draft_id')
    occurrences = register_occurrences(db, session_id, items)
    draft = Draft(session_id, draft_id, tuple(
        DraftItem(occurrence, item.get('local_time'), item.get('appearance'))
        for occurrence, item in zip(occurrences, items)
    ))
    db.execute('INSERT INTO drafts VALUES (?, ?) ON CONFLICT DO NOTHING', (session_id, draft_id))
    db.execute('DELETE FROM draft_items WHERE session_id = ? AND draft_id = ?', (session_id, draft_id))
    db.executemany('INSERT INTO draft_items VALUES (?, ?, ?, ?, ?, ?, ?, ?)', [
        (session_id, draft_id, position, item.occurrence.occurrence_id, item.occurrence.title,
         item.occurrence.host_order, encode_json(item.local_time), encode_json(item.appearance))
        for position, item in enumerate(draft.items)
    ])
    return draft


def get_draft(db: sqlite3.Connection, session_id: str, draft_id: str) -> Draft:
    get_session(db, session_id)
    draft_id = require_id(draft_id, 'draft_id')
    if not _has_draft(db, session_id, draft_id):
        raise BusinessError('unknown_draft', 404)
    rows = db.execute('''
        SELECT occurrence_id, title, host_order, local_time, appearance
        FROM draft_items WHERE session_id = ? AND draft_id = ? ORDER BY position
    ''', (session_id, draft_id))
    items = tuple(
        DraftItem(Occurrence(session_id, row['occurrence_id'], row['title'], row['host_order']),
                  json.loads(row['local_time']), json.loads(row['appearance']))
        for row in rows
    )
    return Draft(session_id, draft_id, items)


def load_publication_candidate(db: sqlite3.Connection, session_id: str, draft_id: str) -> tuple[ScheduledOccurrence, ...]:
    session = get_session(db, session_id)
    draft = get_draft(db, session_id, draft_id)
    inputs = tuple((item.occurrence, item.local_time, item.appearance) for item in draft.items)
    return compile_sequence(session.calendar, inputs)


def import_sample_draft(db: sqlite3.Connection, session_id: str, draft_id: str, items: list) -> Draft:
    if _has_draft(db, session_id, draft_id):
        return get_draft(db, session_id, draft_id)
    return save_draft(db, session_id, draft_id, items)
