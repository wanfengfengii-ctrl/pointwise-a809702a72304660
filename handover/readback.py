import json
import sqlite3

from handover.entries import HandoverEntry, HandoverRecord
from program.session import BusinessError, require_id


def decode_handover(serialized: str) -> HandoverRecord:
    body = json.loads(serialized)
    entries = tuple(HandoverEntry(item['arrangement'], item['status'], item['receipt'],
                                  tuple(item['amendment_conflicts'])) for item in body['entries'])
    return HandoverRecord(body['close_no'], body['session_id'], body['edition'], entries)


def read_close(db: sqlite3.Connection, close_no: str, *, missing_ok: bool = False) -> HandoverRecord | None:
    close_no = require_id(close_no, 'close_no')
    row = db.execute('SELECT snapshot FROM handovers WHERE close_no = ?', (close_no,)).fetchone()
    if row is not None:
        return decode_handover(row['snapshot'])
    if missing_ok:
        return None
    raise BusinessError('unknown_close', 404)
