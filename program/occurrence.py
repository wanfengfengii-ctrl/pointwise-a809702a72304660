import sqlite3
from dataclasses import dataclass

from program.session import BusinessError, get_session, require_id


@dataclass(frozen=True)
class Occurrence:
    session_id: str
    occurrence_id: str
    title: str
    host_order: int


def init_occurrences(db: sqlite3.Connection) -> None:
    db.execute('''
        CREATE TABLE IF NOT EXISTS occurrences (
            session_id TEXT NOT NULL REFERENCES sessions(session_id),
            occurrence_id TEXT NOT NULL,
            PRIMARY KEY (session_id, occurrence_id)
        )
    ''')


def validate_occurrences(session_id: str, items: object) -> tuple[Occurrence, ...]:
    if not isinstance(items, list) or not items:
        raise BusinessError('invalid_draft_items')
    occurrences = []
    seen_ids = set()
    seen_orders = set()
    for item in items:
        if not isinstance(item, dict) or item.get('session_id', session_id) != session_id:
            raise BusinessError('invalid_occurrence_session')
        occurrence_id = require_id(item.get('occurrence_id'), 'occurrence_id')
        title = item.get('title')
        order = item.get('host_order')
        if not isinstance(title, str) or not title.strip() or len(title) > 200:
            raise BusinessError('invalid_title', occurrence_id=occurrence_id)
        if type(order) is not int or not 1 <= order <= 2**31 - 1:
            raise BusinessError('invalid_host_order', occurrence_id=occurrence_id)
        if occurrence_id in seen_ids or order in seen_orders:
            raise BusinessError('duplicate_occurrence_or_order', occurrence_id=occurrence_id)
        seen_ids.add(occurrence_id)
        seen_orders.add(order)
        occurrences.append(Occurrence(session_id, occurrence_id, title, order))
    return tuple(occurrences)


def register_occurrences(db: sqlite3.Connection, session_id: str, items: object) -> tuple[Occurrence, ...]:
    get_session(db, session_id)
    occurrences = validate_occurrences(session_id, items)
    db.executemany('''
        INSERT INTO occurrences (session_id, occurrence_id) VALUES (?, ?)
        ON CONFLICT (session_id, occurrence_id) DO NOTHING
    ''', [(item.session_id, item.occurrence_id) for item in occurrences])
    return occurrences
