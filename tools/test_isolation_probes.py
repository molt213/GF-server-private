"""Attendance and monthly-card subprocess entrypoints."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).absolute().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from test_isolation import IsolationError, local_regular, require_isolated_root
from test_copy_runtime import child_env, enter_copy


def fixture_paths(root, td):
    td = Path(td)
    if not td.is_relative_to(root / '.tmp') or td.name != 'l1.json':
        raise IsolationError('regression child needs a copy-local L1 fixture')
    tmp, log = td.with_suffix('.json.tmp'), td.with_suffix('.changes.log')
    local_regular(root, td)
    local_regular(root, tmp, missing=True)
    local_regular(root, log, missing=True)
    return td, tmp, log


def attendance(td):
    root = require_isolated_root()
    paths = fixture_paths(root, td)
    td = paths[0]
    enter_copy(root)
    import state
    state.L1_FILE, state.L1_TMP, state.L1_LOG = paths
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
    root = require_isolated_root()
    paths = fixture_paths(root, td)
    td = paths[0]
    enter_copy(root)
    import state
    state.L1_FILE, state.L1_TMP, state.L1_LOG = paths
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


def main():
    root = require_isolated_root()
    if sys.argv[1:] == ['--isolation-probe']:
        # Report the inherited cwd, before enter_copy() could fix it.
        result = subprocess.run(['git', 'rev-parse', '--show-toplevel'], cwd=root,
                                env=child_env(root), capture_output=True, shell=False, timeout=15)
        print(json.dumps({'cwd': os.getcwd(), 'gf_lua53_lib': 'GF_LUA53_LIB' in os.environ,
                          'git_keys': sorted(k for k in os.environ if k.startswith('GIT_')),
                          'git_ceiling': os.environ.get('GIT_CEILING_DIRECTORIES'),
                          'git_discovered': result.returncode == 0}))
        return
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=('attendance', 'monthcard'))
    parser.add_argument('fixture', type=Path)
    args = parser.parse_args()
    {'attendance': attendance, 'monthcard': monthcard}[args.mode](args.fixture)


if __name__ == '__main__':
    main()
