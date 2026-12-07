import json
import re
import sqlite3
from dataclasses import asdict, dataclass, replace

from bulletin.records import make_arrangement_id
from program.session import BusinessError, encode_json, transaction
from reminder.eligibility import check_eligibility


@dataclass(frozen=True)
class LeadBasis:
    target: str
    minutes: int
    target_minute: int
    target_revision: int
    target_title: str


@dataclass(frozen=True)
class TakenArrangement:
    session_id: str
    occurrence_id: str
    arrangement_id: str
    title: str
    local_time: str
    appearance: int
    actual_minute: int
    lead: LeadBasis | None = None

    def wire(self) -> dict:
        result = asdict(self)
        if self.lead is None:
            del result['lead']
        return result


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


def _validate_lead(raw: object, occurrence_id: str) -> LeadBasis | None:
    if raw is None:
        return None
    if not isinstance(raw, dict) or set(raw) != {'target', 'minutes', 'target_minute',
                                                 'target_revision', 'target_title'}:
        raise BusinessError('invalid_offer_content', 502)
    target = raw['target']
    minutes = raw['minutes']
    target_minute = raw['target_minute']
    target_revision = raw['target_revision']
    target_title = raw['target_title']
    if (not isinstance(target, str) or not target or target == occurrence_id
            or type(minutes) is not int or minutes < 1
            or type(target_minute) is not int
            or type(target_revision) is not int or target_revision < 1
            or not isinstance(target_title, str) or not target_title.strip()):
        raise BusinessError('invalid_offer_content', 502)
    return LeadBasis(target, minutes, target_minute, target_revision, target_title)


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
    lead = _validate_lead(offer.get('lead'), occurrence_id)
    return TakenArrangement(session_id, occurrence_id, arrangement_id, title, local_time, appearance,
                            actual_minute, lead)


def _decode_taken(body: str) -> TakenArrangement:
    data = json.loads(body)
    lead = data.get('lead')
    if lead is not None:
        data['lead'] = LeadBasis(**lead)
    return TakenArrangement(**data)


def load_taken(db: sqlite3.Connection, session_id: str, occurrence_id: str,
               arrangement_id: str) -> TakenArrangement | None:
    row = db.execute('''
        SELECT body FROM taken_arrangements WHERE session_id = ? AND occurrence_id = ? AND arrangement_id = ?
    ''', (session_id, occurrence_id, arrangement_id)).fetchone()
    return _decode_taken(row['body']) if row is not None else None


def taken_for_occurrence(db: sqlite3.Connection, session_id: str, occurrence_id: str) -> tuple[TakenArrangement, ...]:
    rows = db.execute('''
        SELECT body FROM taken_arrangements WHERE session_id = ? AND occurrence_id = ? ORDER BY arrangement_id
    ''', (session_id, occurrence_id))
    return tuple(_decode_taken(row['body']) for row in rows)


def _merge_taken(known: TakenArrangement, incoming: TakenArrangement) -> TakenArrangement:
    if replace(known, lead=None) != replace(incoming, lead=None):
        raise BusinessError('offer_content_conflict', 409)
    if incoming.lead is None:
        return known
    if known.lead is None:
        return incoming
    if (incoming.lead.target, incoming.lead.minutes) != (known.lead.target, known.lead.minutes):
        raise BusinessError('offer_content_conflict', 409)
    if incoming.lead.target_revision > known.lead.target_revision:
        return incoming
    return known


def take(db: sqlite3.Connection, session_id: str, occurrence_id: str, offer: dict) -> TakenArrangement:
    arrangement = _validate_offer(offer, session_id, occurrence_id)
    identity = session_id, occurrence_id, arrangement.arrangement_id
    with transaction(db):
        state = check_eligibility(db, *identity)
        if state == 'stale_arrangement':
            raise BusinessError(state, 409)
        known = load_taken(db, *identity)
        if known is not None:
            merged = _merge_taken(known, arrangement)
            if merged != known:
                db.execute('''
                    UPDATE taken_arrangements SET body = ?
                    WHERE session_id = ? AND occurrence_id = ? AND arrangement_id = ?
                ''', (encode_json(merged.wire()), *identity))
            return merged
        if state != 'eligible':
            raise BusinessError(state, 409)
        db.execute('INSERT INTO taken_arrangements VALUES (?, ?, ?, ?)', (*identity, encode_json(arrangement.wire())))
        return arrangement
