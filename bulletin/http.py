import argparse
import json
import sqlite3
from contextlib import closing
from http.client import HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener

from bulletin.amend import AmendmentService
from bulletin.publish import publish
from bulletin.records import BulletinStore
from bulletin.visibility import offer_arrangement, view
from handover.readback import read_close
from handover.seal import close, init_handovers
from program.draft import get_draft, import_sample_draft, init_drafts, save_draft
from program.occurrence import init_occurrences
from program.session import BusinessError, encode_json, init_sessions, open_db, register_session, transaction


class PeerUnavailable(Exception):
    """The caller cannot establish the result of a peer request."""


def _reject_constant(value):
    raise ValueError(f'invalid JSON number {value}')


def request_json(base: str, path: str, body: dict) -> tuple[int, dict]:
    request = Request(base.rstrip('/') + path, data=encode_json(body).encode('utf-8'),
                      headers={'Content-Type': 'application/json'}, method='POST')
    opener = build_opener(ProxyHandler({}))
    try:
        try:
            response = opener.open(request, timeout=4)
        except HTTPError as error:
            response = error
        with response:
            status = response.code
            result = json.loads(response.read(), parse_constant=_reject_constant)
    except (HTTPException, URLError, OSError, ValueError) as error:
        raise PeerUnavailable from error
    if not isinstance(result, dict):
        raise PeerUnavailable
    return status, result


class JSONServer(ThreadingHTTPServer):
    def __init__(self, host, port, handler, db_path, peer_address, *, before=None, after=None):
        self.db_path = db_path
        self.peer_address = peer_address
        self.before = before
        self.after = after
        super().__init__((host, port), handler)

    @property
    def url(self) -> str:
        host, port = self.server_address
        return f'http://{host}:{port}'

    def peer(self, path: str, body: dict) -> tuple[int, dict]:
        address = self.peer_address() if callable(self.peer_address) else self.peer_address
        return request_json(address, path, body)


class JSONHandler(BaseHTTPRequestHandler):
    max_body = 1_048_576

    def log_message(self, _format, *args):
        pass

    def _read_body(self) -> dict:
        try:
            length = int(self.headers.get('Content-Length', '0'))
            if not 0 < length <= self.max_body:
                raise ValueError
            raw = self.rfile.read(length)
            if len(raw) != length:
                raise ValueError
            body = json.loads(raw.decode('utf-8'), parse_constant=_reject_constant)
            if not isinstance(body, dict):
                raise ValueError
            # Check that nested values can be persisted and returned as UTF-8 JSON.
            encode_json(body).encode('utf-8')
        except (ValueError, RecursionError) as error:
            raise BusinessError('invalid_json_body') from error
        return body

    def _reply(self, status: int, body: dict) -> None:
        data = encode_json(body).encode('utf-8')
        try:
            self.send_response(status)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True

    def do_POST(self):
        try:
            body = self._read_body()
            if self.server.before is not None and self.server.before(body):
                self.close_connection = True
                return
            with closing(open_db(self.server.db_path)) as db:
                status, result = self.dispatch(db, self.path, body)
            if self.server.after is not None and self.server.after(body):
                self.close_connection = True
                return
        except BusinessError as error:
            status, result = error.http_status, error.body
        except PeerUnavailable:
            status, result = 503, {'status': 'unavailable'}
        except sqlite3.OperationalError as error:
            if error.sqlite_errorcode not in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                raise
            status, result = 503, {'status': 'pending'}
        self._reply(status, result)


def _import_sample(db: sqlite3.Connection, sample: object) -> dict:
    if sample not in ('plain', 'fold'):
        raise BusinessError('unknown_sample', 404)
    path = Path(__file__).resolve().parents[1] / 'samples' / f'{sample}.json'
    definition = json.loads(path.read_text(encoding='utf-8'))
    with transaction(db):
        register_session(db, definition['session_id'], definition['segments'], preserve=True)
        draft = import_sample_draft(db, definition['session_id'], definition['draft_id'], definition['items'])
    return {'session_id': draft.session_id, 'draft_id': draft.draft_id}


class BulletinHandler(JSONHandler):
    def _evidence(self, path: str, reference: dict) -> dict | None:
        try:
            status, body = self.server.peer(path, reference)
        except PeerUnavailable:
            return None
        return body if status == 200 else None

    def dispatch(self, db: sqlite3.Connection, path: str, body: dict) -> tuple[int, dict]:
        store = BulletinStore(db)
        session_id = body.get('session_id')
        occurrence_id = body.get('occurrence_id')
        if path == '/session':
            with transaction(db):
                session = register_session(db, session_id, body.get('segments'))
            return 200, session.wire()
        if path == '/seed':
            return 200, _import_sample(db, body.get('sample'))
        if path == '/draft':
            with transaction(db):
                draft = save_draft(db, session_id, body.get('draft_id'), body.get('items'))
            return 200, draft.wire()
        if path == '/get_draft':
            with transaction(db, write=False):
                draft = get_draft(db, session_id, body.get('draft_id'))
            return 200, draft.wire()
        if path == '/publish':
            return 200, publish(store, session_id, body.get('draft_id'), body.get('lead_link')).wire()
        if path == '/view':
            return 200, view(store, session_id).wire()
        if path == '/offer':
            return 200, offer_arrangement(store, session_id, occurrence_id)
        if path == '/amend':
            service = AmendmentService(store, lambda reference: self._evidence('/settle', reference))
            amendment = service.amend(body)
            status_code = {'pending': 202, 'confirmed': 200, 'conflict': 409}[amendment.status]
            return status_code, amendment.wire()
        if path == '/close':
            record = close(store, session_id, body.get('close_no'),
                           lambda reference: self._evidence('/occurrence_receipt', reference))
            return 200, record.wire()
        if path == '/read_close':
            return 200, read_close(db, body.get('close_no')).wire()
        raise BusinessError('unknown_route', 404)


def serve_bulletin(db_path, reminder_url, *, host='127.0.0.1', port=0, before=None, after=None) -> JSONServer:
    with closing(open_db(db_path)) as db:
        init_sessions(db)
        init_occurrences(db)
        init_drafts(db)
        BulletinStore(db).initialize()
        init_handovers(db)
    return JSONServer(host, port, BulletinHandler, db_path, reminder_url, before=before, after=after)


def main() -> None:
    parser = argparse.ArgumentParser(description='Run the planetarium bulletin service')
    parser.add_argument('--db', required=True)
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--reminder', required=True)
    args = parser.parse_args()
    with serve_bulletin(args.db, args.reminder, port=args.port) as server:
        print(server.url, flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            return


if __name__ == '__main__':
    main()
