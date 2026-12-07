from tests.support import HTTPCase, scenario, send_args


class HandoverTests(HTTPCase):
    def test_frozen_handover(self):
        table = self.publish_sample('plain')
        session_id = table['session_id']
        first = self.take(session_id, 'A')
        second = self.take(session_id, 'B')
        self.app.clock.advance_to(30)
        original = self.ok(self.app.reminder('/send', **send_args(first, 'a')))
        initial = self.ok(self.app.bulletin('/close', session_id=session_id, close_no='verified'))
        self.assertEqual([entry['status'] for entry in initial['entries']], ['sent', 'not_sent'])
        self.assertEqual(initial['entries'][0]['receipt'], original)
        self.assertIsNone(initial['entries'][1]['receipt'])
        self.assertEqual(self.events(), [original['event']])

        self.app.reminder_losses.drop_next(fields={'occurrence_id': 'B'})
        snapshot = self.ok(self.app.bulletin('/close', session_id=session_id, close_no='unverified'))
        self.assertEqual([entry['arrangement'] for entry in snapshot['entries']], table['arrangements'])
        statuses = [entry['status'] for entry in snapshot['entries']]
        self.assertEqual(statuses, ['sent', 'pending'])
        self.assertEqual(snapshot['entries'][0]['receipt'], original)
        self.assertIsNone(snapshot['entries'][1]['receipt'])
        self.app.restart('bulletin')
        self.app.restart('reminder')
        recovered = self.ok(self.app.bulletin('/close', session_id=session_id, close_no='source-recovered'))
        self.assertEqual(recovered['entries'][1]['status'], 'not_sent')
        sent_later = self.ok(self.app.reminder('/send', **send_args(second, 'b')))
        self.assertEqual(self.events(), [original['event'], sent_later['event']])
        readback = self.ok(self.app.bulletin('/read_close', close_no='unverified'))
        self.assertEqual(readback, snapshot)
        self.assertEqual(self.ok(self.app.bulletin('/close', session_id=session_id, close_no='unverified')), snapshot)
        self.assertEqual(self.ok(self.app.bulletin('/read_close', close_no='verified')), initial)
        self.outcome(self.app.bulletin('/read_close', close_no='missing'), 404, 'unknown_close')
        self.outcome(self.app.bulletin('/close', session_id='another', close_no='unverified'), 409, 'wrong_parameters')
        scenario('frozen_handover', {'clock': 30, 'sent_before_close': ['A'], 'unavailable': ['B']},
                 ['sent', 'pending'], statuses, ['sent', 'pending'],
                 [entry['status'] for entry in readback['entries']],
                 ['reminder/receipt.py', 'handover/reconcile.py', 'handover/seal.py', 'handover/readback.py'],
                 'Only A has a published event at sealing, and the B lookup is interrupted. A later B event cannot change the sealed classifications.')
