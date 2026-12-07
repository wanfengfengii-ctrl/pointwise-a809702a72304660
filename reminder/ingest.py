import json
import re
import sqlite3
from dataclasses import asdict, dataclass

from bulletin.records import make_arrangement_id
from program.session import BusinessError, encode_json, transaction
from reminder.eligibility import check_eligibility


@dataclass(frozen=True)
class TakenArrangement:
    session_id: str
    occurrence_id: str
    arrangement_id: str
    title: str
    local_time: str
    appearance: int
    actual_minute: int

    def wire(self) -> dict:
        return asdict(self)


def init_taken(db: sqlite3.Connection) -> None:
    db.execute('''
        CREATE TABLE IF NOT EXISTS taken_arrangements (
            session_id TEXT NOT NULL,
            occurrence_id TEXT NOT NULL,
            arrangement_id TEXT NOT NULL,
            body TEXT NOT NULL,
            PRIMARY KEY (session_id, occurrence_id, arrangement_id)
        )
    ''')


def _validate_offer(offer: dict, session_id: str, occurrence_id: str) -> TakenArrangement:
    if offer.get('session_id') != session_id or offer.get('occurrence_id') != occurrence_id:
        raise BusinessError('invalid_offer_identity', 502)
    revision = offer.get('revision')
    arrangement_id = offer.get('arrangement_id')
    title = offer.get('title')
    local_time = offer.get('local_time')
    appearance = offer.get('appearance')
    actual_minute = offer.get('actual_minute')
    if (type(revision) is not int or revision < 1
            or arrangement_id != make_arrangement_id(session_id, occurrence_id, revision)):
        raise BusinessError('invalid_offer_identity', 502)
    if (not isinstance(title, str) or not title.strip()
            or not isinstance(local_time, str) or re.fullmatch(r'(?:[01][0-9]|2[0-3]):[0-5][0-9]', local_time) is None
            or type(appearance) is not int or appearance < 1 or type(actual_minute) is not int):
        raise BusinessError('invalid_offer_content', 502)
    return TakenArrangement(session_id, occurrence_id, arrangement_id, title, local_time, appearance, actual_minute)


def load_taken(db: sqlite3.Connection, session_id: str, occurrence_id: str,
               arrangement_id: str) -> TakenArrangement | None:
    row = db.execute('''
        SELECT body FROM taken_arrangements WHERE session_id = ? AND occurrence_id = ? AND arrangement_id = ?
    ''', (session_id, occurrence_id, arrangement_id)).fetchone()
    return TakenArrangement(**json.loads(row['body'])) if row is not None else None


def take(db: sqlite3.Connection, session_id: str, occurrence_id: str, offer: dict) -> TakenArrangement:
    arrangement = _validate_offer(offer, session_id, occurrence_id)
    identity = session_id, occurrence_id, arrangement.arrangement_id
    with transaction(db):
        state = check_eligibility(db, *identity)
        if state == 'stale_arrangement':
            raise BusinessError(state, 409)
        known = load_taken(db, *identity)
        if known is not None:
            if arrangement != known:
                raise BusinessError('offer_content_conflict', 409)
            return known
        if state != 'eligible':
            raise BusinessError(state, 409)
        db.execute('INSERT INTO taken_arrangements VALUES (?, ?, ?, ?)', (*identity, encode_json(arrangement.wire())))
        return arrangement
