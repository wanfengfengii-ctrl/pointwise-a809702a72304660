import argparse
import sqlite3
from contextlib import closing

from bulletin.http import JSONHandler, JSONServer, PeerUnavailable
from bulletin.records import require_arrangement_id
from clock.source import MinuteClock, SystemClock
from program.session import BusinessError, open_db, require_id, transaction
from reminder.dispatch import send
from reminder.eligibility import init_eligibility
from reminder.events import init_events, list_events
from reminder.ingest import init_taken, take
from reminder.receipt import init_receipts, receipt, receipt_for_occurrence
from reminder.settle import settle_old_arrangement


def _lead_reference(body: dict) -> dict:
    keys = ('proposed_minute', 'old_minute', 'lead_source', 'lead_minutes')
    present = [key for key in keys if key in body]
    if not present:
        return {}
    if len(present) != len(keys):
        raise BusinessError('invalid_lead_reference')
    proposed_minute = body['proposed_minute']
    old_minute = body['old_minute']
    lead_minutes = body['lead_minutes']
    if (type(proposed_minute) is not int or type(old_minute) is not int
            or type(lead_minutes) is not int or lead_minutes < 1):
        raise BusinessError('invalid_lead_reference')
    lead_source = require_id(body['lead_source'], 'lead_source')
    return {'proposed_minute': proposed_minute, 'old_minute': old_minute,
            'lead_source': lead_source, 'lead_minutes': lead_minutes}


class ReminderHandler(JSONHandler):
    def _offer(self, reference: dict) -> dict:
        status, data = self.server.peer('/offer', reference)
        if status == 404:
            raise BusinessError('not_published', 404)
        if status != 200:
            raise PeerUnavailable
        return data

    def dispatch(self, db: sqlite3.Connection, path: str, body: dict) -> tuple[int, dict]:
        if path == '/events':
            return 200, {'events': list_events(db, body.get('after', 0), body.get('limit', 100))}
        if path == '/receipt':
            request_no = require_id(body.get('request_no'), 'request_no')
            result = receipt(db, request_no)
            return (202 if result['status'] == 'pending' else 200), result
        if path not in ('/take', '/send', '/settle', '/occurrence_receipt'):
            raise BusinessError('unknown_route', 404)
        session_id = require_id(body.get('session_id'), 'session_id')
        occurrence_id = require_id(body.get('occurrence_id'), 'occurrence_id')
        if path == '/take':
            reference = {'session_id': session_id, 'occurrence_id': occurrence_id}
            delivery = self.server.offer_delivery
            offer = self._offer(reference) if delivery is None else delivery(reference, self._offer)
            return 200, take(db, session_id, occurrence_id, offer).wire()
        if path == '/occurrence_receipt':
            with transaction(db, write=False):
                result = receipt_for_occurrence(db, session_id, occurrence_id)
            return 200, result
        request_no = require_id(body.get('request_no'), 'request_no')
        arrangement_id = require_arrangement_id(body.get('arrangement_id'), session_id, occurrence_id)
        if path == '/send':
            result = send(db, self.server.clock, session_id, occurrence_id, arrangement_id, request_no)
            status = {'sent': 200, 'pending': 202}.get(result['status'], 409)
            return status, result
        disposition = settle_old_arrangement(db, request_no, session_id, occurrence_id, arrangement_id,
                                             clock=self.server.clock, **_lead_reference(body))
        return 200, disposition.wire()


def serve_reminder(db_path, bulletin_url, *, host='127.0.0.1', port=0, clock: MinuteClock | None = None,
                   before=None, after=None, offer_delivery=None) -> JSONServer:
    with closing(open_db(db_path)) as db:
        init_events(db)
        init_receipts(db)
        init_eligibility(db)
        init_taken(db)
    server = JSONServer(host, port, ReminderHandler, db_path, bulletin_url, before=before, after=after)
    server.clock = SystemClock() if clock is None else clock
    server.offer_delivery = offer_delivery
    return server


def main() -> None:
    parser = argparse.ArgumentParser(description='Run the planetarium reminder service')
    parser.add_argument('--db', required=True)
    parser.add_argument('--port', type=int, default=8766)
    parser.add_argument('--bulletin', required=True)
    args = parser.parse_args()
    with serve_reminder(args.db, args.bulletin, port=args.port) as server:
        print(server.url, flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            return


if __name__ == '__main__':
    main()
