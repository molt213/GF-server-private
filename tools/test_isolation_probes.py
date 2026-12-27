"""Regression subprocess bodies; the child launcher binds the fixture before import."""
import json

from test_isolation import active_scope


def attendance(td):
    active_scope()
    import state
    state.now = lambda: 1798734600
    import handlers_impl.index as i
    from handlers_impl import common
    common.L1_FILE = str(td)
    settled = i.settle_attendance_month_now()
    resp = i.attendance('42', {})
    snap = json.loads(td.read_text(encoding='utf-8'))
    print('TZPROBE:' + json.dumps({
        'len': len(resp['attendance_type1']),
        'first': resp['attendance_type1'][0],
        'last': resp['attendance_type1'][-1],
        'settled': settled,
        'day': resp.get('attendant1', {}).get('attendance_type1_day'),
        'day_persisted': snap['user_record'].get('attendance_type1_day'),
        'days': resp.get('seven_attendance_days'),
        'core': snap['user_info'].get('core'),
        'period': snap['user_record'].get('seven_period_start'),
    }, ensure_ascii=False))


def monthcard(td):
    active_scope()
    import state
    import handlers as h
    from handlers_impl import common
    common.L1_FILE = str(td)
    common._cache.pop('l1', None)
    clock = {'now': 1798732799}
    state.now = lambda: clock['now']
    r1 = h.settle_monthly_cards_now()
    s1 = json.loads(td.read_text(encoding='utf-8'))
    r2 = h.settle_monthly_cards_now()
    clock['now'] = 1798732800
    r3 = h.settle_monthly_cards_now()
    s3 = json.loads(td.read_text(encoding='utf-8'))
    r4 = h.settle_monthly_cards_now()
    clock['now'] = 1798734600
    r5 = h.settle_monthly_cards_now()
    print('MCTZ:' + json.dumps({
        'r1': r1,
        'gem1': s1['user_info'].get('gem'),
        'rec1': s1['user_info'].get('last_monthlycard1_recover_time'),
        'r2': r2,
        'r3': r3,
        'gem3': s3['user_info'].get('gem'),
        'rec3': s3['user_info'].get('last_monthlycard1_recover_time'),
        'r4': r4,
        'r5': r5,
    }, ensure_ascii=False))
