"""Process setup for guarded test CLIs, not for production server imports."""
import os
import subprocess
import sys
import tempfile

from pathlib import Path

from test_isolation import IsolationError, local_regular, require_isolated_root

ROOT = Path(__file__).absolute().parents[1]


def require_copy_module(root, name, module):
    # Inspect the recorded origin without opening or statting an out-of-copy path.
    origin = getattr(module, '__file__', None)
    parts = name.split('.')
    base = root / 'server' / Path(*parts)
    candidates = (base.with_suffix('.py'), base / '__init__.py')
    if not isinstance(origin, str) or Path(origin) not in candidates:
        raise IsolationError(f'business module is not from the test copy: {name}')
    try:
        local_regular(root, Path(origin))
    except OSError as exc:
        raise IsolationError(f'business module has no regular copy source: {name}') from exc


def reject_foreign_modules(root):
    # Cover all importable top-level server modules, not just the first handler.
    server = root / 'server'
    names = {p.stem for p in server.glob('*.py')}
    names.update(p.name for p in server.iterdir() if (p / '__init__.py').is_file())
    for name, module in tuple(sys.modules.items()):
        if name.partition('.')[0] in names:
            require_copy_module(root, name, module)


def enter_copy(root):
    if root != ROOT:
        raise IsolationError('test runtime is not from its guarded copy')
    reject_foreign_modules(root)
    os.chdir(root)
    server = str(root / 'server')
    if not sys.path or sys.path[0] != server:
        sys.path.insert(0, server)
    tempfile.tempdir = str(root / '.tmp')
    sys.dont_write_bytecode = True
    # Optional production path overrides must not reattach a copied process to the host.
    for key in ('GF_FRIEND_STATE_FILE', 'GF_CERT_DIR', 'GF_CERT', 'GF_KEY', 'GF_LUA53_LIB'):
        os.environ.pop(key, None)
    os.environ['JAVA_TOOL_OPTIONS'] = f'"-Djava.io.tmpdir={root / ".tmp"}"'
    for key in tuple(os.environ):
        if key.upper().startswith('GIT_'):
            del os.environ[key]
    os.environ['GIT_CEILING_DIRECTORIES'] = root.parent.as_posix()


def child_env(root, **changes):
    env = {k: v for k, v in os.environ.items()
           if not k.upper().startswith('GIT_') and k.upper() not in ('GF_LUA53_LIB', 'PYTHONPATH', 'PYTHONHOME')}
    env['GIT_CEILING_DIRECTORIES'] = root.parent.as_posix()
    return dict(env, **changes)


def child_command(root, mode, fixture=None):
    command = [sys.executable, '-B', '-X', 'utf8', '-I']
    handoffs = {
        'friend-handoff': 'tools/friend_teamguns_check.py', 'split-handoff': 'tools/split_check.py',
        's6-handoff': 'tools/_m33verify/s6_envelope.py', 's7-handoff': 'tools/_m33verify/s7_impulse_dryrun.py',
        'g6b-unapproved': 'tools/_g6b_probe.py', 'r14-unapproved': 'tools/_probe_daily_r14.py',
    }
    if mode in handoffs and fixture is None:
        return command + ['-X', 'importtime', str(root / handoffs[mode])]
    if mode == 'lua' and fixture is None:
        return command + [str(root / 'tools/test_passbuy_response.py')]
    if mode == 'lua-suite' and fixture is None:
        return command + [str(root / 'tools/test_isolation_lua.py'), '--suite']
    if mode == 'peer-lua' and fixture is None:
        return command + [str(root / 'tools/test_peer_lua.py')]
    if mode == 'probe' and fixture is None:
        return command + [str(root / 'tools/test_isolation_probes.py'), '--isolation-probe']
    if mode in ('attendance', 'monthcard') and fixture is not None:
        return command + [str(root / 'tools/test_isolation_probes.py'), mode, str(fixture)]
    raise IsolationError('unknown regression subprocess')


def run_child(mode, *, l1=None, env=None, capture_output=False, text=False, encoding=None, timeout=None):
    root = require_isolated_root(ROOT)
    tz = {'TZ': env['TZ']} if env and 'TZ' in env else {}
    return subprocess.run(child_command(root, mode, l1), cwd=root, env=child_env(root, **tz),
                          shell=False, capture_output=capture_output, text=text,
                          encoding=encoding, timeout=timeout)
