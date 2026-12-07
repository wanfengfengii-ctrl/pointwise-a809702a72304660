import argparse
import json

from bulletin.http import PeerUnavailable
from tests.support import Cluster, send_args


def expect(reply, code=200):
    status, body = reply
    if status != code:
        raise AssertionError((code, status, body))
    return body


def setup(app, back_time='20:25'):
    seed = expect(app.bulletin('/seed', sample='plain'))
    if back_time != '20:25':
        draft = expect(app.bulletin('/get_draft', **seed))
        for item in draft['items']:
            if item['occurrence_id'] == 'B':
                item['local_time'] = back_time
        expect(app.bulletin('/draft', **seed, items=draft['items']))
    link = {'source': 'A', 'target': 'B', 'minutes': 5}
    published = expect(app.bulletin('/publish', **seed, lead_link=link))
    assert published['lead_link'] == link, published
    scope = {'session_id': seed['session_id']}
    a = expect(app.reminder('/take', **scope, occurrence_id='A'))
    b = expect(app.reminder('/take', **scope, occurrence_id='B'))
    return scope, send_args(a, 'SA'), send_args(b, 'SB')


def amend_b(app, scope, minute):
    return app.bulletin('/amend', **scope, occurrence_id='B', request_no='MB', local_time=f'20:{minute:02d}')


def visible_b(app, scope):
    table = expect(app.bulletin('/view', **scope))
    return next(row['actual_minute'] for row in table['arrangements'] if row['occurrence_id'] == 'B')


def check_lead(event, until):
    if until is None:
        assert 'lead_until' not in event and 'lead_target' not in event, event
    else:
        assert (event['lead_target'], event['lead_until']) == ('B', until), event


def send_wins():
    with Cluster() as app:
        scope, a, b = setup(app)
        app.stop('bulletin')
        app.clock.advance_to(10)
        app.reminder_losses.drop_next(after_commit=True, fields={'request_no': 'SA'})
        try:
            app.reminder('/send', **a)
        except PeerUnavailable:
            pass
        else:
            raise AssertionError('expected the first send response to be lost')
        app.restart('reminder')
        first = expect(app.reminder('/receipt', request_no='SA'))
        check_lead(first['event'], 15)
        assert expect(app.reminder('/send', **a)) == first
        app.start('bulletin')
        refused = expect(amend_b(app, scope, 14), 409)
        assert refused['receipt'] == first and visible_b(app, scope) == 25
        app.restart('bulletin')
        assert expect(amend_b(app, scope, 14), 409) == refused
        assert expect(amend_b(app, scope, 15), 409)['status'] == 'wrong_parameters'
        app.clock.advance_to(25)
        back = expect(app.reminder('/send', **b))
        assert expect(app.reminder('/events'))['events'] == [first['event'], back['event']]
        sealed = expect(app.bulletin('/close', **scope, close_no='lead-close'))
        entry = next(item for item in sealed['entries'] if item['arrangement']['occurrence_id'] == 'A')
        assert entry['receipt'] == first
        app.restart('bulletin')
        assert expect(app.bulletin('/read_close', close_no='lead-close')) == sealed
        return refused


def competing_requests(policy, delivered):
    with Cluster() as app:
        scope, a, b = setup(app)
        app.clock.advance_to(18)
        app.reminder_losses.drop_next(after_commit=delivered, fields={'request_no': 'MB'})
        expect(amend_b(app, scope, 22), 202)
        assert visible_b(app, scope) == 25
        app.restart('reminder')
        first = expect(app.reminder('/send', **a))
        if policy == 'amend-first' and delivered:
            check_lead(first['event'], None)
            result = expect(amend_b(app, scope, 22))
            assert visible_b(app, scope) == 22
            app.clock.advance_to(25)
            expect(app.reminder('/send', **b), 409)
        else:
            check_lead(first['event'], 23)
            result = expect(amend_b(app, scope, 22), 409)
            assert result['receipt'] == first and visible_b(app, scope) == 25
            app.clock.advance_to(25)
            expect(app.reminder('/send', **b))
        return result


def postponed(refresh):
    with Cluster() as app:
        scope, a, _ = setup(app, '20:14')
        if refresh:
            app.offer_buffer.hold_next()
            expect(app.reminder('/take', **scope, occurrence_id='A'), 503)
        app.reminder_losses.drop_next(after_commit=True, fields={'request_no': 'MB'})
        expect(amend_b(app, scope, 25), 202)
        assert visible_b(app, scope) == 14
        if refresh:
            expect(amend_b(app, scope, 25))
            expect(app.reminder('/take', **scope, occurrence_id='A'))
            app.offer_buffer.release()
            app.reminder('/take', **scope, occurrence_id='A')
            assert visible_b(app, scope) == 25
        app.clock.advance_to(10)
        first = expect(app.reminder('/send', **a))
        check_lead(first['event'], 15 if refresh else None)
        return first


def check_equal_limit():
    with Cluster() as app:
        scope, a, _ = setup(app)
        app.clock.advance_to(10)
        check_lead(expect(app.reminder('/send', **a))['event'], 15)
        result = expect(amend_b(app, scope, 15))
        assert visible_b(app, scope) == 15
        return result


def check_opportunity_expires():
    with Cluster() as app:
        scope, _, _ = setup(app)
        app.clock.advance_to(18)
        expect(amend_b(app, scope, 22), 202)
        app.clock.advance_to(21)
        result = expect(amend_b(app, scope, 22))
        assert visible_b(app, scope) == 22
        return result


def main():
    parser = argparse.ArgumentParser(description='Exercise the published wait-time agreement')
    parser.add_argument('--policy', required=True, choices=('amend-first', 'lead-first'))
    args = parser.parse_args()
    results = {
        'send_wins': send_wins(),
        'amendment_not_delivered': competing_requests(args.policy, False),
        'amendment_reply_lost': competing_requests(args.policy, True),
        'postponed_unconfirmed': postponed(False),
        'postponed_refreshed': postponed(True),
        'equal_limit': check_equal_limit(),
    }
    if args.policy == 'lead-first':
        results['opportunity_expires'] = check_opportunity_expires()
    print(json.dumps(results, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
