from tests.support import HTTPCase, scenario, send_args


class ReminderTests(HTTPCase):
    def test_fold_send(self):
        table = self.publish_sample('fold')
        session_id = table['session_id']
        self.assertEqual([(row['occurrence_id'], row['appearance'], row['actual_minute']) for row in table['arrangements']],
                         [('B', 1, 90), ('A', 2, 150)])
        early_item = self.take(session_id, 'B')
        late_item = self.take(session_id, 'A')
        self.assertEqual(late_item['title'], early_item['title'])
        early = send_args(early_item, 'first')
        late = send_args(late_item, 'second')
        self.app.clock.advance_to(90)
        refusal = self.outcome(self.app.reminder('/send', **late), 409, 'not_due')
        self.assertEqual((refusal['due_minute'], refusal['actual_minute']), (150, 90))
        self.assertEqual(self.receipt('second')['status'], 'not_sent')
        self.assertEqual(self.events(), [])
        first = self.ok(self.app.reminder('/send', **early))
        self.assertEqual(first['event']['occurrence_id'], 'B')
        self.assertEqual(first['event']['actual_minute'], 90)
        self.app.clock.advance_to(150)
        second = self.ok(self.app.reminder('/send', **late))
        self.assertEqual(self.receipt('second'), second)
        self.assertEqual(self.ok(self.app.reminder('/send', **late)), second)
        self.assertNotEqual(first['receipt_no'], second['receipt_no'])
        self.assertEqual(second['event']['arrangement_id'], late_item['arrangement_id'])
        self.assertEqual(second['event']['message'], '深空连线 · 01:30（第2次）')
        events = self.events()
        self.assertEqual(events, [first['event'], second['event']])
        observed = [[event['occurrence_id'], event['due_minute'], event['actual_minute']] for event in events]
        expected = [['B', 90, 90], ['A', 150, 150]]
        self.assertEqual(observed, expected)
        self.assertEqual(self.events(limit=1), [first['event']])
        self.assertEqual(self.events(after=first['event']['event_id']), [second['event']])
        scenario('fold_send', {'local_time': '01:30', 'appearances': [1, 2], 'clock': [90, 150]},
                 'not_due', refusal['status'], expected, observed,
                 ['clock/cutover.py', 'bulletin/visibility.py', 'reminder/ingest.py', 'reminder/dispatch.py', 'reminder/events.py'],
                 '01:30 is local minute 90. After the reset it is 120 + (90 - 60) = 150. Count events per occurrence.')

    def test_offline_send(self):
        seeded = self.seed('plain')
        session_id = seeded['session_id']
        self.outcome(self.app.reminder('/take', session_id=session_id, occurrence_id='A'), 404, 'not_published')
        self.ok(self.app.bulletin('/publish', **seeded))
        taken = self.take(session_id, 'A')
        args = send_args(taken, 'offline')
        self.app.stop('bulletin')
        self.app.restart('reminder')
        self.app.clock.advance_to(11)
        original = self.ok(self.app.reminder('/send', **args))
        self.assertEqual(self.receipt('offline'), original)
        self.assertEqual(self.events(), [original['event']])
        self.assertEqual((original['event']['due_minute'], original['event']['actual_minute']), (10, 11))

    def test_changed_no_send(self):
        table = self.publish_sample('plain')
        session_id = table['session_id']
        first = send_args(self.take(session_id, 'A'), 'original')
        changed = send_args(self.take(session_id, 'B'), 'original')
        self.app.clock.advance_to(30)
        original = self.ok(self.app.reminder('/send', **first))
        self.app.restart('reminder')
        self.assertEqual(self.ok(self.app.reminder('/send', **first)), original)
        self.outcome(self.app.reminder('/send', **changed), 409, 'wrong_parameters')
        self.assertEqual(self.receipt('original'), original)
        self.assertEqual(self.events(), [original['event']])
        self.outcome(self.app.reminder('/send', **{**first, 'request_no': 'another'}), 409, 'already_sent')
        self.assertEqual(self.receipt('another')['status'], 'not_sent')
