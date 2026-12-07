from tests.support import HTTPCase, item, scenario, send_args


class ProgramTests(HTTPCase):
    def test_plain_schedule(self):
        seeded = self.seed('plain')
        session_id = seeded['session_id']
        draft = self.ok(self.app.bulletin('/get_draft', **seeded))
        self.assertEqual([row['occurrence_id'] for row in draft['items']], ['B', 'A'])
        published = self.ok(self.app.bulletin('/publish', **seeded))
        self.assertEqual(self.view(session_id), published)
        actual = [[row['occurrence_id'], row['local_time'], row['actual_minute']] for row in published['arrangements']]
        expected = [['A', '20:10', 10], ['B', '20:25', 25]]
        self.assertEqual(actual, expected)
        taken = self.take(session_id, 'A')
        self.assertEqual(taken['arrangement_id'], published['arrangements'][0]['arrangement_id'])
        self.assertEqual(taken['actual_minute'], 10)
        scenario('plain_schedule', draft['items'], expected, actual, 10, taken['actual_minute'],
                 ['program/sequence.py', 'clock/resolve.py', 'bulletin/publish.py', 'reminder/ingest.py'],
                 'The sample starts at local 20:00. Subtract 20:00 and sort 10 before 25 despite the input order.')

    def test_plain_schedule_seed_repeat(self):
        seeded = self.seed('plain')
        session_id = seeded['session_id']
        revised = [item('A', '月面新讲稿', 3, '20:12'), item('B', '星云巡礼', 1, '20:26')]
        saved = self.ok(self.app.bulletin('/draft', **seeded, items=revised))
        published = self.ok(self.app.bulletin('/publish', **seeded))
        self.assertEqual([row['actual_minute'] for row in published['arrangements']], [12, 26])
        moved = self.ok(self.app.bulletin('/amend', session_id=session_id, occurrence_id='B',
                                        request_no='move-b', local_time='20:28'))
        self.assertEqual(moved['arrangement']['actual_minute'], 28)
        taken = self.take(session_id, 'A')
        self.app.clock.advance_to(12)
        original = self.ok(self.app.reminder('/send', **send_args(taken, 'sent-a')))
        sealed = self.ok(self.app.bulletin('/close', session_id=session_id, close_no='before-import'))
        for _ in range(2):
            self.assertEqual(self.seed('plain'), seeded)
        self.assertEqual(self.ok(self.app.bulletin('/get_draft', **seeded)), saved)
        table = self.view(session_id)
        self.assertEqual([row['occurrence_id'] for row in table['arrangements']], ['A', 'B'])
        self.assertEqual([row['host_order'] for row in table['arrangements']], [3, 1])
        self.assertEqual([row['actual_minute'] for row in table['arrangements']], [12, 28])
        self.assertEqual(table['arrangements'][0]['title'], '月面新讲稿')
        self.assertEqual(self.receipt('sent-a'), original)
        self.assertEqual(self.ok(self.app.bulletin('/read_close', close_no='before-import')), sealed)

    def test_plain_schedule_unknown_session_and_ties(self):
        self.outcome(self.app.bulletin('/view', session_id='missing'), 404, 'unknown_session')
        seeded = self.seed('plain')
        tied = [item('A', '月面导览', 2, '20:10'), item('B', '星云巡礼', 1, '20:10')]
        self.ok(self.app.bulletin('/draft', **seeded, items=tied))
        table = self.ok(self.app.bulletin('/publish', **seeded))
        self.assertEqual([(row['occurrence_id'], row['actual_minute']) for row in table['arrangements']],
                         [('B', 10), ('A', 10)])
        self.assertEqual(self.ok(self.app.bulletin('/publish', **seeded)), table)
        tied[0]['local_time'] = '20:11'
        self.ok(self.app.bulletin('/draft', **seeded, items=tied))
        self.outcome(self.app.bulletin('/publish', **seeded), 409, 'requires_amendment')
        self.assertEqual(self.view(seeded['session_id']), table)

    def test_draft_rejects_invalid_occurrence(self):
        seeded = self.seed('plain')
        original = self.ok(self.app.bulletin('/get_draft', **seeded))
        duplicate = [item('A', '第一项', 1, '20:10'), item('A', '另一项', 2, '20:12')]
        self.outcome(self.app.bulletin('/draft', **seeded, items=duplicate), 400, 'duplicate_occurrence_or_order')
        foreign = [{**item('C', '跨场', 1, '20:15'), 'session_id': 'elsewhere'}]
        self.outcome(self.app.bulletin('/draft', **seeded, items=foreign), 400, 'invalid_occurrence_session')
        self.assertEqual(self.ok(self.app.bulletin('/get_draft', **seeded)), original)

    def test_ambiguous_time(self):
        table = self.publish_sample('fold')
        session_id = table['session_id']
        args = {'session_id': session_id, 'draft_id': 'uncertain'}
        for appearance, code in ((None, 'ambiguous_local_time'), (3, 'invalid_appearance'), (True, 'invalid_appearance')):
            with self.subTest(appearance=appearance):
                rows = [item('A', '深空连线', 1, '01:30', appearance), item('B', '深空连线', 2, '01:30', 1)]
                self.ok(self.app.bulletin('/draft', **args, items=rows))
                error = self.outcome(self.app.bulletin('/publish', **args), 400, code)
                self.assertEqual(error['occurrence_id'], 'A')
                self.assertEqual(self.view(session_id), table)
        self.ok(self.app.bulletin('/draft', **args, items=[item('A', '深空连线', 1, None)]))
        self.outcome(self.app.bulletin('/publish', **args), 400, 'missing_local_time')
        self.assertEqual(self.view(session_id), table)

    def test_ambiguous_time_gap(self):
        session_id = 'jump-night'
        segments = [{'actual_start': 0, 'actual_end': 120, 'local_start': 0},
                    {'actual_start': 120, 'actual_end': 240, 'local_start': 180}]
        self.ok(self.app.bulletin('/session', session_id=session_id, segments=segments))
        args = {'session_id': session_id, 'draft_id': 'jump'}
        self.ok(self.app.bulletin('/draft', **args, items=[item('A', '星等', 1, '03:00')]))
        table = self.ok(self.app.bulletin('/publish', **args))
        self.assertEqual(table['arrangements'][0]['actual_minute'], 120)
        self.ok(self.app.bulletin('/draft', **args, items=[item('A', '星等', 1, '02:30')]))
        self.outcome(self.app.bulletin('/publish', **args), 400, 'nonexistent_local_time')
        self.assertEqual(self.view(session_id), table)
        taken = self.take(session_id, 'A')
        self.assertEqual(taken['local_time'], '03:00')
        self.assertEqual(taken['actual_minute'], 120)
