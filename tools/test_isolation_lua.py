"""Fixed Pandoc runtime; fixture Lua receives only an in-memory file whitelist."""
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess

from test_isolation import ROOT, _components, _invalid

PANDOC = Path('E:/zcode会话/.zcode/preinstalled-tools/production/bin/pandoc.exe')
RUNNER = 'tools/_isolua/runner.lua'
CASES = {
    'passbuy': (('tools/test_passbuy_response.lua', 'tools/_lua_new/passbuypassbox.lua'), 'LUA_TEST_OK 10 cases'),
    'combat': (('tools/test_combat_settlement.lua', 'tools/_cdn_lua/CommonCombatSettlementController.lua.lua'),
               'SETTLEMENT_LUA_OK 14 cases'),
    'audio': (('tools/test_audio_cleanup.lua',), '19 Lua cases: retry, publish, cached, misplaced magic OK'),
    'negative': ((), 'ISOLUA_NEGATIVE_OK'),
}


def _regular(path):
    _components(path, lambda: _invalid('Lua path is linked or redirected'))
    if not stat.S_ISREG(path.lstat().st_mode):
        _invalid('Lua input is not a regular file')
    return path


def _read(rel):
    path = ROOT / rel
    if '..' in Path(rel).parts or not path.is_relative_to(ROOT / 'tools'):
        _invalid('Lua source outside whitelist')
    with _regular(path).open('rb') as fh:
        data = fh.read(1048577)
    if len(data) > 1048576:
        _invalid('Lua source too large')
    return data


def _launch(scope, args, *, input_bytes=None):
    env = {k: v for k, v in os.environ.items() if k.upper() in ('SYSTEMROOT', 'WINDIR', 'TEMP', 'TMP', 'TMPDIR')}
    env.update(APPDATA=str(scope.work), LOCALAPPDATA=str(scope.work), USERPROFILE=str(scope.work),
               HOME=str(scope.work), PATH=str(PANDOC.parent))
    cp = scope.launch([str(PANDOC), *args], subprocess.run, cwd=ROOT, env=env, shell=False,
                      input=input_bytes, capture_output=True, timeout=35)
    if len(cp.stdout) + len(cp.stderr) >= 8192:
        _invalid('Lua runtime output exceeded budget')
    if cp.returncode != 0:
        _invalid(f'Lua runtime failed ({cp.returncode}): ' + cp.stderr.decode('utf-8', 'replace')[-1000:])
    return cp.stdout.decode('utf-8')


def _preflight(scope):
    _regular(PANDOC)
    text = _launch(scope, ['--version'])
    if 'pandoc 3.13' not in text.splitlines() or 'Scripting engine: Lua 5.4' not in text:
        _invalid('unexpected Pandoc/Lua runtime version')
    if _launch(scope, ['lua', '-e', 'print(_VERSION)']).splitlines() != ['Lua 5.4']:
        _invalid('unexpected Lua interpreter')


def _audio():
    seed = json.loads(_read('tools/audio_seed_rows.json'))
    names = [r['fileName'] for r in seed]
    if len(names) != 986 or len(set(names)) != 986:
        _invalid('unexpected audio fixture name list')
    template = _read('tools/_lua_new/commonaudio_pcall.lua').decode('utf-8')
    body = template.split('-- >>> gf audio stale cleanup begin', 1)[1].split('-- <<< gf audio stale cleanup end', 1)[0]
    if body.count('__GF_AUDIO_SEED_NAMES__') != 1:
        _invalid('audio fixture template missing seed placeholder')
    return body.replace('__GF_AUDIO_SEED_NAMES__', '\n'.join(names)).encode('utf-8')


def _frame(data):
    if isinstance(data, str):
        data = data.encode('utf-8')
    return str(len(data)).encode('ascii') + b'\n' + data


def run(scope, modes):
    _preflight(scope)
    _regular(ROOT / RUNNER)
    forbidden = scope.work / 'fake-production' / 'l1.json'
    forbidden.parent.mkdir(exist_ok=False)
    sentinels = [forbidden, *(forbidden.with_name(name) for name in
                  ('l1.json.tmp', 'l1.changes.log', 'battle_state.json'))]
    for path in sentinels:
        path.write_text('synthetic sentinel', encoding='utf-8')

    def snapshot():
        return [(p.stat().st_size, p.stat().st_mtime_ns, hashlib.sha256(p.read_bytes()).digest())
                for p in sentinels]

    before = snapshot()
    try:
        for mode in modes:
            paths, summary = CASES[mode]
            files = {p: _read(p) for p in paths}
            if mode == 'negative':
                files['tools/synthetic.txt'] = b'synthetic'
            data = _frame(mode) + str(len(files)).encode('ascii') + b'\n'
            for path, content in files.items():
                data += _frame(path) + _frame(content)
            data += _frame(_audio() if mode == 'audio' else b'') + _frame(str(forbidden))
            out = _launch(scope, ['lua', RUNNER], input_bytes=data)
            if out.splitlines().count(summary) != 1:
                _invalid('Lua behavioral summary missing: ' + mode)
            print(out.rstrip('\r\n'))
    finally:
        if snapshot() != before:
            _invalid('synthetic Lua sentinel changed')
