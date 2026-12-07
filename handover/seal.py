import sqlite3
from collections.abc import Callable

from bulletin.records import BulletinStore
from handover.entries import HandoverRecord
from handover.readback import read_close
from handover.reconcile import reconcile
from program.session import BusinessError, encode_json, require_id, transaction


def init_handovers(db: sqlite3.Connection) -> None:
    db.execute('''
        CREATE TABLE IF NOT EXISTS handovers (
            close_no TEXT PRIMARY KEY,
            session_id TEXT NOT NULL REFERENCES sessions(session_id),
            snapshot TEXT NOT NULL
        )
    ''')


def _same_session(known: HandoverRecord, session_id: str) -> HandoverRecord:
    if known.session_id != session_id:
        raise BusinessError('wrong_parameters', 409)
    return known


def seal_handover(db: sqlite3.Connection, record: HandoverRecord) -> HandoverRecord:
    with transaction(db):
        prior = read_close(db, record.close_no, missing_ok=True)
        if prior is not None:
            return _same_session(prior, record.session_id)
        db.execute('INSERT INTO handovers VALUES (?, ?, ?)',
                   (record.close_no, record.session_id, encode_json(record.wire())))
        return record


def close(store: BulletinStore, session_id: str, close_no: str,
          lookup: Callable[[dict], dict | None]) -> HandoverRecord:
    session_id = require_id(session_id, 'session_id')
    prior = read_close(store.db, close_no, missing_ok=True)
    if prior is not None:
        return _same_session(prior, session_id)
    record = reconcile(store, session_id, close_no, lookup)
    return seal_handover(store.db, record)
