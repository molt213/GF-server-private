"""独立历史门：固定提交与源码 SHA256，逐项保留失败，不与现行契约混算。"""
import hashlib
import os
from pathlib import Path
import re
import runpy
import subprocess
import sys
import tempfile

ROOT = Path(__file__).absolute().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from test_isolation import copy_source, require_isolated_root
from test_copy_runtime import child_env, enter_copy

BASE = '41085da7eb5c6278a43978cbdd85077a30577b16'
CASES = ('t_enemy_move_101_blocked_and_collision', 't_enemy_move_103_bfs_and_occupancy',
         't_enemy_turn_endpoints_ledger_timing', 't_daily_weekly_claim_handlers_response_int')
SCRIPTS = {
    'tools/_m33verify/gs4_check.py': 'd9005a1ee6c152b32a38221d7045baaa7010e0c93578f39f494cddfa24631bf3',
    'tools/_m33verify/s4_combine_dryrun.py': '4856deee149ce6490a1d0c56544f854045ec762863effa47b7e7b27ec870912b',
    'tools/regression_check.py': 'ed4cb56068b09bfe7972a77073cc9907f28438fa6eebdfeeb0a943d49c755e42',
}


def checked_source(path):
    root = require_isolated_root()
    # Access only fixed objects; do not use the source's working tree or index.
    source = copy_source(root)
    git_dir = os.path.relpath(source / '.git', start=root)
    if (source / '.git').is_file():
        # Linked Git worktrees keep a text gitdir pointer instead of a directory.
        pointer = (source / '.git').read_text(encoding='utf-8').strip()
        if not pointer.startswith('gitdir: '):
            raise ValueError('invalid source Git worktree pointer')
        git_dir = os.path.relpath(source / pointer.removeprefix('gitdir: '), start=root)
    env = {k: v for k, v in child_env(root).items() if not k.upper().startswith('GIT_')}
    env.update(GIT_OPTIONAL_LOCKS='0', GIT_NO_REPLACE_OBJECTS='1')
    digest = SCRIPTS[path]
    data = subprocess.check_output(
        ['git', '--git-dir', git_dir, '--no-pager', 'show', '--no-ext-diff', '--no-textconv', BASE + ':' + path],
        cwd=root, env=env, shell=False)
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError('历史脚本摘要不符')
    return data.decode('utf-8')


def guarded_source(path):
    source = checked_source(path)
    # Rebind paths only after verifying the original bytes. The archived tests
    # are not edited in Git, and all three get a guard before their first import.
    preamble = 'from test_isolation import require_isolated_root\n_COPY_ROOT = require_isolated_root()\n'
    if path == 'tools/regression_check.py':
        original = 'ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))'
        if source.count(original) != 1:
            raise ValueError('历史回归根定位不符')
        source = source.replace(original, 'ROOT = str(_COPY_ROOT)')
    else:
        old_root = r'(?i:[A-Z]:\\claude\\gf\\gfserver)(?=\\(?:server|tools)\b)'
        # Replace the complete raw path literal, not any assertion or fixture data.
        source, occurrences = re.subn(r'r"' + old_root + r'\\(server|tools)"',
                                       lambda m: f'str(_COPY_ROOT / "{m[1]}")', source)
        if occurrences != (1 if path.endswith('/gs4_check.py') else 2):
            raise ValueError('历史脚本硬编码根数量不符')
    return preamble + source


def stage(work, path):
    target = work / Path(path).name
    target.write_text(guarded_source(path), encoding='utf-8')
    return target


def main():
    root = require_isolated_root()
    enter_copy(root)
    os.environ['GF_UID'] = '42'
    with tempfile.TemporaryDirectory(dir=root / '.tmp', prefix='history_') as folder:
        work = Path(folder)
        gs, dry, snapshot = (stage(work, path) for path in SCRIPTS)
        sentinel = root / 'server/content/player/l1.json'
        sentinel.parent.mkdir(parents=True, exist_ok=True)
        original = work / 'original-l1.json'
        if sentinel.exists():
            sentinel.replace(original)
        try:
            sentinel.write_text('{"user_info":{"id":"42"}}', encoding='utf-8')
            return run_history(snapshot, gs, dry)
        finally:
            if original.exists():
                original.replace(sentinel)
            else:
                sentinel.unlink(missing_ok=True)


def run_history(snapshot, gs, dry):
    require_isolated_root()
    env = runpy.run_path(str(snapshot))
    for name in CASES:
        env['check'](name, env[name])
    print(BASE, 'PASS', env['PASSED'], 'FAIL', env['FAILED'])
    failures = len(env['FAILED'])
    try:
        runpy.run_path(str(gs))
    except SystemExit as exc:
        failures += int(exc.code != 0)
    except Exception as exc:
        print('gs4_check FAIL', repr(exc))
        failures += 1
    try:
        # 原版只打印结果，未设置非零退出码。
        results = runpy.run_path(str(dry))['results']
        failures += int(not results or not all(results))
    except Exception as exc:
        print('s4_combine_dryrun FAIL', repr(exc))
        failures += 1
    print('Historical failures:', failures)
    return int(bool(failures))


if __name__ == '__main__':
    sys.exit(main())
