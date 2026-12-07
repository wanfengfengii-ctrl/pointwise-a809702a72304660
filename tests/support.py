import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock, Thread

from bulletin.http import PeerUnavailable, request_json, serve_bulletin
from reminder.http import serve_reminder


class ManualClock:
    def __init__(self):
        self.minute = 0
        self.lock = Lock()

    def advance_to(self, minute):
        with self.lock:
            if minute < self.minute:
                raise ValueError('actual time cannot run backwards')
            self.minute = minute

    def now(self):
        with self.lock:
            return self.minute


class LinkFailures:
    def __init__(self):
        self.lock = Lock()
        self.before_rules = []
        self.after_rules = []

    def drop_next(self, *, after_commit=False, fields=None):
        rules = self.after_rules if after_commit else self.before_rules
        with self.lock:
            rules.append(dict(fields or {}))

    def _consume(self, rules, body):
        with self.lock:
            for index, match in enumerate(rules):
                if all(body.get(field) == value for field, value in match.items()):
                    rules.pop(index)
                    return True
        return False

    def before(self, body):
        return self._consume(self.before_rules, body)

    def after(self, body):
        return self._consume(self.after_rules, body)


class OfferBuffer:
    """Hold one genuine packet across a restart of its receiving service."""

    def __init__(self):
        self.holding = False
        self.releasing = False
        self.held = None
        self.lock = Lock()

    def hold_next(self):
        with self.lock:
            if self.holding or self.held is not None:
                raise RuntimeError('buffer already occupied')
            self.holding = True

    def release(self):
        with self.lock:
            if self.held is None:
                raise RuntimeError('no packet to deliver')
            self.releasing = True

    def deliver(self, reference, fetch):
        with self.lock:
            if self.releasing and self.held[0] == reference:
                _, packet = self.held
                self.held = None
                self.releasing = False
                return packet
            if self.holding:
                self.held = dict(reference), fetch(reference)
                self.holding = False
                raise PeerUnavailable('delivery interrupted after receiving the offer')
        return fetch(reference)


class Cluster:
    def __init__(self):
        self.clock = ManualClock()
        self.reminder_losses = LinkFailures()
        self.offer_buffer = OfferBuffer()
        self.services = {}
        self.addresses = {}

    def __enter__(self):
        self.work = TemporaryDirectory(prefix='planetarium-')
        self.directory = Path(self.work.name)
        try:
            self.start('bulletin')
            self.start('reminder')
        except BaseException:
            self.__exit__(None, None, None)
            raise
        return self

    def __exit__(self, *_):
        try:
            for name in list(self.services):
                self.stop(name)
        finally:
            self.work.cleanup()

    def start(self, name):
        if name in self.services:
            raise RuntimeError(f'{name} is already running')
        if name == 'bulletin':
            server = serve_bulletin(self.directory / 'bulletin.sqlite3', lambda: self.addresses['reminder'])
        elif name == 'reminder':
            server = serve_reminder(
                self.directory / 'reminder.sqlite3', lambda: self.addresses['bulletin'], clock=self.clock,
                before=self.reminder_losses.before, after=self.reminder_losses.after,
                offer_delivery=self.offer_buffer.deliver,
            )
        else:
            raise ValueError(name)
        thread = Thread(target=server.serve_forever, kwargs={'poll_interval': 0.01}, daemon=True)
        self.addresses[name] = server.url
        self.services[name] = server, thread
        thread.start()

    def stop(self, name):
        server, thread = self.services.pop(name)
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
        if thread.is_alive():
            raise RuntimeError(f'{name} did not stop')

    def restart(self, name):
        self.stop(name)
        self.start(name)

    def bulletin(self, path, **body):
        return request_json(self.addresses['bulletin'], path, body)

    def reminder(self, path, **body):
        return request_json(self.addresses['reminder'], path, body)


def item(occurrence_id, title, host_order, local_time, appearance=None):
    return {'occurrence_id': occurrence_id, 'title': title, 'host_order': host_order,
            'local_time': local_time, 'appearance': appearance}


def send_args(taken, request_no):
    return {**{key: taken[key] for key in ('session_id', 'occurrence_id', 'arrangement_id')},
            'request_no': request_no}


def scenario(case_id, supplied, expected, actual, downstream_expected, downstream_actual, code_paths, oracle):
    print('POINTWISE_SCENARIO ' + json.dumps({
        'case_id': case_id,
        'input': supplied,
        'expected': expected,
        'actual': actual,
        'downstream_expected': downstream_expected,
        'downstream_actual': downstream_actual,
        'code_paths': code_paths,
        'oracle': oracle,
    }, ensure_ascii=False, separators=(',', ':')), flush=True)


class HTTPCase(unittest.TestCase):
    def setUp(self):
        self.app = self.enterContext(Cluster())

    def ok(self, reply):
        status, data = reply
        self.assertEqual(status, 200, data)
        return data

    def outcome(self, reply, status, code):
        actual_status, data = reply
        self.assertEqual(actual_status, status, data)
        self.assertEqual(data['status'], code, data)
        return data

    def seed(self, sample):
        return self.ok(self.app.bulletin('/seed', sample=sample))

    def publish_sample(self, sample):
        return self.ok(self.app.bulletin('/publish', **self.seed(sample)))

    def view(self, session_id):
        return self.ok(self.app.bulletin('/view', session_id=session_id))

    def take(self, session_id, occurrence_id):
        return self.ok(self.app.reminder('/take', session_id=session_id, occurrence_id=occurrence_id))

    def receipt(self, request_no):
        return self.ok(self.app.reminder('/receipt', request_no=request_no))

    def events(self, **page):
        return self.ok(self.app.reminder('/events', **page))['events']


def demo():
    def successful(reply):
        status, data = reply
        if status != 200:
            raise RuntimeError(f'demo request returned {status}: {data}')
        return data

    with Cluster() as app:
        seeded = successful(app.bulletin('/seed', sample='plain'))
        session_id = seeded['session_id']
        published = successful(app.bulletin('/publish', **seeded))
        taken = successful(app.reminder('/take', session_id=session_id, occurrence_id='A'))
        correct = successful(app.bulletin('/amend', session_id=session_id, occurrence_id='B',
                                          request_no='demo-amend', local_time='20:30'))
        app.stop('bulletin')
        app.clock.advance_to(10)
        args = send_args(taken, 'demo-send')
        sent = successful(app.reminder('/send', **args))
        original = successful(app.reminder('/receipt', request_no='demo-send'))
        events = successful(app.reminder('/events'))['events']
        app.start('bulletin')
        final = successful(app.bulletin('/view', session_id=session_id))
        sealed = successful(app.bulletin('/close', session_id=session_id, close_no='demo-close'))
        app.restart('bulletin')
        readback = successful(app.bulletin('/read_close', close_no='demo-close'))
        original_minutes = [row['actual_minute'] for row in published['arrangements']]
        final_minutes = [row['actual_minute'] for row in final['arrangements']]
        classifications = [entry['status'] for entry in sealed['entries']]
        if original_minutes != [10, 25] or final_minutes != [10, 30] or correct['status'] != 'confirmed':
            raise RuntimeError('unexpected published or corrected schedule')
        if (sent != original or events != [original['event']] or original['event']['actual_minute'] != 10
                or classifications != ['sent', 'not_sent'] or sealed != readback):
            raise RuntimeError('unexpected reminder or handover result')
        print(json.dumps({'published': published, 'taken': taken, 'amendment': correct,
                          'receipt': original, 'events': events, 'handover': readback}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    demo()
