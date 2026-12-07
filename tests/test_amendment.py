from bulletin.http import PeerUnavailable
from tests.support import HTTPCase, scenario, send_args


class AmendmentTests(HTTPCase):
    def fold_amendment(self, request_no):
        return {'session_id': 'fold-night', 'occurrence_id': 'A', 'request_no': request_no,
                'local_time': '01:45', 'appearance': 2}

    def minute(self, table, occurrence_id='A'):
        return next(row['actual_minute'] for row in table['arrangements'] if row['occurrence_id'] == occurrence_id)

    def test_amend_wins(self):
        initial = self.publish_sample('fold')
        session_id = initial['session_id']
        old = self.take(session_id, 'A')
        old_send = send_args(old, 'old')
        self.app.clock.advance_to(90)
        self.outcome(self.app.reminder('/send', **old_send), 409, 'not_due')
        self.app.offer_buffer.hold_next()
        self.outcome(self.app.reminder('/take', session_id=session_id, occurrence_id='A'), 503, 'unavailable')
        self.app.clock.advance_to(120)
        amendment = self.fold_amendment('move')
        amended = self.ok(self.app.bulletin('/amend', **amendment))
        self.assertEqual(amended['status'], 'confirmed')
        self.assertEqual(amended['old_arrangement_id'], old['arrangement_id'])
        confirmed = self.view(session_id)
        self.assertEqual(self.minute(confirmed), 165)
        self.app.restart('reminder')
        self.app.offer_buffer.release()
        self.outcome(self.app.reminder('/take', session_id=session_id, occurrence_id='A'), 409, 'stale_arrangement')
        self.app.stop('bulletin')
        self.app.clock.advance_to(150)
        rejection = self.outcome(self.app.reminder('/send', **old_send), 409, 'stale_arrangement')
        self.assertEqual(self.receipt('old')['status'], 'not_sent')
        self.assertEqual(self.events(), [])
        self.app.start('bulletin')
        self.assertEqual(self.ok(self.app.bulletin('/amend', **amendment)), amended)
        new = self.take(session_id, 'A')
        self.assertEqual(new['actual_minute'], 165)
        self.assertNotEqual(new['arrangement_id'], old['arrangement_id'])
        new_send = send_args(new, 'new')
        self.outcome(self.app.reminder('/send', **new_send), 409, 'not_due')
        self.app.clock.advance_to(165)
        sent = self.ok(self.app.reminder('/send', **new_send))
        self.assertEqual(sent, self.receipt('new'))
        self.assertEqual(self.events(), [sent['event']])
        self.assertEqual(sent['event']['actual_minute'], 165)
        self.assertEqual(sent['event']['arrangement_id'], amended['arrangement']['arrangement_id'])
        scenario('amend_wins', {'old_minute': 150, 'amend_at': 120, 'new_local': '01:45', 'appearance': 2},
                 165, self.minute(confirmed), ['stale_arrangement', 'new', 165],
                 [rejection['status'], sent['event']['request_no'], sent['event']['actual_minute']],
                 ['bulletin/amend.py', 'bulletin/records.py', 'reminder/eligibility.py', 'reminder/dispatch.py'],
                 'The confirmed amendment precedes the old due minute. 120 + (105 - 60) gives the new due minute 165.')

    def test_amend_wins_delayed_first_take(self):
        table = self.publish_sample('fold')
        session_id = table['session_id']
        self.app.offer_buffer.hold_next()
        self.outcome(self.app.reminder('/take', session_id=session_id, occurrence_id='A'), 503, 'unavailable')
        result = self.ok(self.app.bulletin('/amend', **self.fold_amendment('before-take')))
        self.assertEqual(result['status'], 'confirmed')
        self.app.restart('reminder')
        self.app.offer_buffer.release()
        self.outcome(self.app.reminder('/take', session_id=session_id, occurrence_id='A'), 409, 'stale_arrangement')
        fresh = self.take(session_id, 'A')
        self.assertEqual(fresh['arrangement_id'], result['arrangement']['arrangement_id'])
        self.assertEqual(self.events(), [])

    def test_amend_wins_stop_reply_lost(self):
        initial = self.publish_sample('fold')
        old = self.take('fold-night', 'A')
        amendment = self.fold_amendment('lost-stop')
        self.app.reminder_losses.drop_next(after_commit=True)
        self.outcome(self.app.bulletin('/amend', **amendment), 202, 'pending')
        self.assertEqual(self.view('fold-night'), initial)
        self.outcome(self.app.bulletin('/amend', **{**amendment, 'appearance': 1}), 409, 'wrong_parameters')
        self.app.restart('reminder')
        self.app.restart('bulletin')
        self.app.clock.advance_to(150)
        self.outcome(self.app.reminder('/send', **send_args(old, 'stopped')), 409, 'stale_arrangement')
        self.assertEqual(self.events(), [])
        self.assertEqual(self.view('fold-night'), initial)
        resolved = self.ok(self.app.bulletin('/amend', **amendment))
        self.assertEqual(resolved['status'], 'confirmed')
        self.assertEqual(self.minute(self.view('fold-night')), 165)

    def test_send_wins(self):
        initial = self.publish_sample('fold')
        args = send_args(self.take('fold-night', 'A'), 'lost-send')
        other = self.take('fold-night', 'B')
        self.app.clock.advance_to(150)
        self.app.reminder_losses.drop_next(after_commit=True, fields={'request_no': 'lost-send'})
        with self.assertRaises(PeerUnavailable):
            self.app.reminder('/send', **args)
        published_events = self.events()
        self.assertEqual(len(published_events), 1)
        self.assertEqual(published_events[0]['actual_minute'], 150)
        amendment = self.fold_amendment('after-send')
        self.app.reminder_losses.drop_next()
        self.outcome(self.app.bulletin('/amend', **amendment), 202, 'pending')
        self.assertEqual(self.view('fold-night'), initial)
        self.app.restart('bulletin')
        self.app.restart('reminder')
        conflict = self.outcome(self.app.bulletin('/amend', **amendment), 409, 'conflict')
        original = self.receipt('lost-send')
        self.assertEqual(conflict['receipt'], original)
        self.assertEqual(original['event'], published_events[0])
        self.assertEqual(self.view('fold-night'), initial)
        self.assertEqual(self.ok(self.app.reminder('/send', **args)), original)
        self.outcome(self.app.reminder('/send', **send_args(other, 'lost-send')), 409, 'wrong_parameters')
        self.outcome(self.app.bulletin('/amend', **{**amendment, 'local_time': '01:50'}), 409, 'wrong_parameters')
        self.assertEqual(self.outcome(self.app.bulletin('/amend', **amendment), 409, 'conflict'), conflict)
        self.assertEqual(self.events(), published_events)
        closed = self.ok(self.app.bulletin('/close', session_id='fold-night', close_no='after-conflict'))
        affected = next(entry for entry in closed['entries'] if entry['arrangement']['occurrence_id'] == 'A')
        self.assertEqual(affected['receipt'], original)
        self.assertEqual(affected['amendment_conflicts'], [conflict])

    def test_invalid_amendment_preserves_eligibility(self):
        table = self.publish_sample('fold')
        taken = self.take('fold-night', 'A')
        invalid = {**self.fold_amendment('invalid'), 'appearance': None}
        self.outcome(self.app.bulletin('/amend', **invalid), 400, 'ambiguous_local_time')
        self.assertEqual(self.view('fold-night'), table)
        self.app.clock.advance_to(150)
        sent = self.ok(self.app.reminder('/send', **send_args(taken, 'after-invalid')))
        self.assertEqual(sent['event']['actual_minute'], 150)
