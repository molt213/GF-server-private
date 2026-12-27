"""独立历史门：固定提交与源码 SHA256，逐项保留失败，不与现行契约混算。"""
import hashlib
from pathlib import Path
import runpy
import sys

ROOT = Path(__file__).absolute().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from test_isolation import active_scope, isolated_test
BASE = '41085da7eb5c6278a43978cbdd85077a30577b16'
CASES = ('t_enemy_move_101_blocked_and_collision', 't_enemy_move_103_bfs_and_occupancy',
         't_enemy_turn_endpoints_ledger_timing', 't_daily_weekly_claim_handlers_response_int')


def checked_source(path, digest):
    data = active_scope().git_show(BASE + ':' + path)
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError('历史脚本摘要不符')
    return data.decode('utf-8')


def main():
    seed = {'user_info': {'id': '42'}}
    with isolated_test(ROOT, seed=seed, env={'GF_UID': '42'}) as scope:
        work = scope.work
        # 只重定位旧开发机硬编码路径，哈希与 mtime 哨兵改用隔离存档。
        sentinel = work / 'server/content/player/l1.json'
        sentinel.parent.mkdir(parents=True)
        sentinel.write_text('{"user_info":{"id":"42"}}', encoding='utf-8')
        gs = checked_source('tools/_m33verify/gs4_check.py',
                            'd9005a1ee6c152b32a38221d7045baaa7010e0c93578f39f494cddfa24631bf3')
        dry = checked_source('tools/_m33verify/s4_combine_dryrun.py',
                             '4856deee149ce6490a1d0c56544f854045ec762863effa47b7e7b27ec870912b')
        reg = checked_source('tools/regression_check.py',
                             'ed4cb56068b09bfe7972a77073cc9907f28438fa6eebdfeeb0a943d49c755e42')
        snapshot = work / 'tools' / 'regression_check.py'
        snapshot.parent.mkdir()
        snapshot.write_text(reg, encoding='utf-8')
        for name, source in [('gs4_check.py', gs), ('s4_combine_dryrun.py', dry)]:
            (work / name).write_text(source.replace(r'D:\claude\gf\gfserver', work.as_posix()), encoding='utf-8')
        # 先运行回归，再运行会永久替换 state 的独立脚本；每项异常均为红灯。
        env = runpy.run_path(str(snapshot))
        for name in CASES:
            env['check'](name, env[name])
        print(BASE, 'PASS', env['PASSED'], 'FAIL', env['FAILED'])
        failures = len(env['FAILED'])
        try:
            runpy.run_path(str(work / 'gs4_check.py'))
        except SystemExit as exc:
            failures += int(exc.code != 0)
        except Exception as exc:
            print('gs4_check FAIL', repr(exc))
            failures += 1
        try:
            # 原版只打印结果，未设置非零退出码。
            results = runpy.run_path(str(work / 's4_combine_dryrun.py'))['results']
            failures += int(not results or not all(results))
        except Exception as exc:
            print('s4_combine_dryrun FAIL', repr(exc))
            failures += 1
        print('Historical failures:', failures)
        return int(bool(failures))


if __name__ == '__main__':
    sys.exit(main())
