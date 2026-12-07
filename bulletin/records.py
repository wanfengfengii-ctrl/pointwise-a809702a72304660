import json
import sqlite3
from dataclasses import asdict, dataclass, replace

from program.session import BusinessError, encode_json


def make_arrangement_id(session_id: str, occurrence_id: str, revision: int) -> str:
    return f'{session_id}/{occurrence_id}/{revision}'


def require_arrangement_id(value: object, session_id: str, occurrence_id: str) -> str:
    if isinstance(value, str):
        prefix, separator, revision = value.rpartition('/')
        if (separator and prefix == f'{session_id}/{occurrence_id}' and 1 <= len(revision) <= 18
                and revision.isascii() and revision.isdecimal() and revision[0] != '0'):
            return value
    raise BusinessError('invalid_arrangement_id')


@dataclass(frozen=True)
class Arrangement:
    session_id: str
    occurrence_id: str
    title: str
    host_order: int
    local_time: str
    appearance: int
    actual_minute: int
    revision: int = 1

    @property
    def arrangement_id(self) -> str:
        return make_arrangement_id(self.session_id, self.occurrence_id, self.revision)

    def wire(self) -> dict:
        return {**asdict(self), 'arrangement_id': self.arrangement_id}


@dataclass(frozen=True)
class Confirmed:
    session_id: str
    edition: int
    arrangements: tuple[Arrangement, ...]
    lead_link: dict | None = None

    def for_occurrence(self, occurrence_id: str) -> Arrangement:
        for arrangement in self.arrangements:
            if arrangement.occurrence_id == occurrence_id:
                return arrangement
        raise BusinessError('not_published', 404)

    def wire(self) -> dict:
        result = {'session_id': self.session_id, 'edition': self.edition,
                  'arrangements': [item.wire() for item in self.arrangements]}
        if self.lead_link is not None:
            result['lead_link'] = self.lead_link
        return result


@dataclass(frozen=True)
class Amendment:
    request_no: str
    params: dict
    old: Arrangement
    replacement: Arrangement
    status: str = 'pending'
    edition: int | None = None
    receipt: dict | None = None

    def wire(self) -> dict:
        result = {'request_no': self.request_no, 'status': self.status,
                  'old_arrangement_id': self.old.arrangement_id}
        if self.status == 'confirmed':
            result.update(edition=self.edition, arrangement=self.replacement.wire())
        if self.status == 'conflict':
            result['receipt'] = self.receipt
        return result


def _decode_amendment(data: str) -> Amendment:
    body = json.loads(data)
    body['old'] = Arrangement(**body['old'])
    body['replacement'] = Arrangement(**body['replacement'])
    return Amendment(**body)


class BulletinStore:
    def __init__(self, db: sqlite3.Connection):
        self.db = db

    def initialize(self) -> None:
        self.db.executescript('''
            CREATE TABLE IF NOT EXISTS editions (
                session_id TEXT NOT NULL REFERENCES sessions(session_id),
                edition INTEGER NOT NULL,
                arrangements TEXT NOT NULL,
                PRIMARY KEY (session_id, edition)
            );
            CREATE TABLE IF NOT EXISTS amendments (
                request_no TEXT PRIMARY KEY,
                session_id TEXT NOT NULL,
                occurrence_id TEXT NOT NULL,
                state TEXT NOT NULL CHECK (state IN ('pending', 'confirmed', 'conflict')),
                body TEXT NOT NULL,
                FOREIGN KEY (session_id, occurrence_id) REFERENCES occurrences(session_id, occurrence_id)
            );
            CREATE UNIQUE INDEX IF NOT EXISTS one_pending_amendment
                ON amendments(session_id, occurrence_id) WHERE state = 'pending';
            CREATE TABLE IF NOT EXISTS lead_links (
                session_id TEXT PRIMARY KEY,
                source TEXT NOT NULL,
                target TEXT NOT NULL,
                minutes INTEGER NOT NULL
            );
        ''')

    def read_lead_link(self, session_id: str) -> dict | None:
        row = self.db.execute(
            'SELECT source, target, minutes FROM lead_links WHERE session_id = ?', (session_id,)
        ).fetchone()
        if row is None:
            return None
        return {'source': row['source'], 'target': row['target'], 'minutes': row['minutes']}

    def save_lead_link(self, session_id: str, link: dict) -> None:
        self.db.execute('INSERT INTO lead_links VALUES (?, ?, ?, ?)',
                        (session_id, link['source'], link['target'], link['minutes']))

    def read_confirmed(self, session_id: str) -> Confirmed:
        row = self.db.execute('''
            SELECT edition, arrangements FROM editions WHERE session_id = ?
            ORDER BY edition DESC LIMIT 1
        ''', (session_id,)).fetchone()
        if row is None:
            return Confirmed(session_id, 0, ())
        arrangements = tuple(Arrangement(**item) for item in json.loads(row['arrangements']))
        return Confirmed(session_id, row['edition'], arrangements)

    def _append_edition(self, current: Confirmed, arrangements) -> Confirmed:
        ordered = tuple(sorted(arrangements, key=lambda item: (item.actual_minute, item.host_order)))
        confirmed = Confirmed(current.session_id, current.edition + 1, ordered)
        self.db.execute('INSERT INTO editions VALUES (?, ?, ?)', (
            confirmed.session_id, confirmed.edition, encode_json([asdict(item) for item in ordered])
        ))
        return confirmed

    def save_publication(self, session_id: str, candidates: tuple[Arrangement, ...]) -> Confirmed:
        current = self.read_confirmed(session_id)
        proposed = {item.occurrence_id: item for item in candidates}
        for old in current.arrangements:
            candidate = proposed.get(old.occurrence_id)
            if candidate is None or replace(candidate, revision=old.revision) != old:
                raise BusinessError('requires_amendment', 409, occurrence_id=old.occurrence_id)
            proposed[old.occurrence_id] = old
        if len(proposed) == len(current.arrangements):
            return current
        return self._append_edition(current, proposed.values())

    def find_amendment(self, request_no: str) -> Amendment | None:
        row = self.db.execute('SELECT body FROM amendments WHERE request_no = ?', (request_no,)).fetchone()
        return _decode_amendment(row['body']) if row is not None else None

    def save_pending(self, amendment: Amendment) -> None:
        old = amendment.old
        other = self.db.execute('''
            SELECT request_no FROM amendments WHERE session_id = ? AND occurrence_id = ? AND state = 'pending'
        ''', (old.session_id, old.occurrence_id)).fetchone()
        if other is not None:
            raise BusinessError('amendment_in_progress', 409, request_no=other['request_no'])
        self.db.execute('INSERT INTO amendments VALUES (?, ?, ?, ?, ?)', (
            amendment.request_no, old.session_id, old.occurrence_id, amendment.status, encode_json(asdict(amendment))
        ))

    def _save_result(self, amendment: Amendment) -> Amendment:
        self.db.execute('UPDATE amendments SET state = ?, body = ? WHERE request_no = ?', (
            amendment.status, encode_json(asdict(amendment)), amendment.request_no
        ))
        return amendment

    def confirm_replacement(self, amendment: Amendment) -> Amendment:
        current = self.read_confirmed(amendment.old.session_id)
        if current.for_occurrence(amendment.old.occurrence_id) != amendment.old:
            return amendment
        arrangements = [amendment.replacement if item == amendment.old else item for item in current.arrangements]
        confirmed = self._append_edition(current, arrangements)
        return self._save_result(replace(amendment, status='confirmed', edition=confirmed.edition))

    def save_conflict(self, amendment: Amendment, receipt: dict) -> Amendment:
        current = self.read_confirmed(amendment.old.session_id)
        if current.for_occurrence(amendment.old.occurrence_id) != amendment.old:
            return amendment
        return self._save_result(replace(amendment, status='conflict', receipt=receipt))

    def read_conflicts(self, session_id: str) -> tuple[Amendment, ...]:
        rows = self.db.execute('''
            SELECT body FROM amendments WHERE session_id = ? AND state = 'conflict' ORDER BY request_no
        ''', (session_id,))
        return tuple(_decode_amendment(row['body']) for row in rows)
