"""Physical-copy isolation acceptance checks; no business modules are imported."""
import ast
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import stat
import subprocess
import sys
import tempfile
from unittest.mock import patch

ROOT = Path(__file__).absolute().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from test_copy_runtime import child_command, run_child
from test_isolation import IsolationError, MARKER, copy_source, linked, local_regular, plain_path, require_isolated_root
from test_copy_inputs import (ANDROID_CDN_DIR, CDN_DIR, CDN_INPUTS, EVIDENCE_HANDOFF,
                              FETCH_COPY, FETCH_SOURCE, GATE_INPUTS, HANDOFF,
                              PATCH_ACTIVE_LUA_COPY, PATCH_ACTIVE_LUA_SOURCE,
                              PEER_LUA_COPY, PEER_LUA_SOURCE)
from test_copy_inventory import TOOLS_PY, tool_exclusion

# Entrypoint and guarded scope; None means module entry, not every nested function.
ENTRIES = {
    'tools/regression_check.py': ('_entry', 'main', 't_peer_lua_callbacks', 't_resource_manual_marker'),
    'tools/test_peer_lua.py': ('run',),
    'tools/test_isolation_probes.py': ('main', 'attendance', 'monthcard'),
    'tools/test_passbuy_response.py': ('main',),
    'tools/test_v022_seed_mail_business.py': ('main',),
    'tools/test_v022_switch_business.py': ('main',),
    'tools/test_isolation_lua.py': ('main', 'run'),
    'tools/verify_historical_contracts.py': ('main', 'run_history', 'checked_source'),
    'tools/_m33verify/gs1_check.py': (None,),
    'tools/_m33verify/gs2_check.py': (None,),
    'tools/_m33verify/gs3_check.py': (None,),
    'tools/_m33verify/gs4_check.py': (None,),
    'tools/_m33verify/gs5_check.py': (None,),
    'tools/_m33verify/gs6_check.py': (None,),
    'tools/_m33verify/gs7_check.py': (None,),
    'tools/_m33verify/s4_combine_dryrun.py': (None,),
    'tools/_m33verify/s2_equip_dryrun.py': (None,),
    'tools/_m33verify/s5_gift_verify.py': (None,),
    'tools/_m33verify/s6_datacell_dryrun.py': (None,),
    'tools/_m33verify/s1_squad_skill.py': (None,),
    'tools/_m33verify/s3_contract_dryrun.py': (None,),
    'tools/_m33verify/s6_envelope.py': (None,),
    'tools/_m33verify/s7_impulse_dryrun.py': (None,),
    'tools/_m33verify/s13_defer_survey.py': (None,),
    'tools/_m33verify/s13_l1_squad_view.py': (None,),
    'tools/_round3/verify_17204.py': (None,),
    'server/chess_gateway.py': ('_enter_offline_test_copy',),
    'tools/verify_plan2.py': ('main', 'load_handlers'),
    'tools/verify_gasha_draw.py': ('main', 'load_handlers'),
    'tools/test_battle_ledger.py': (None,),
    'tools/test_fixwiring.py': (None,),
    'tools/verify_battle_fixes.py': (None,),
    'tools/verify_daily.py': (None,),
    'tools/verify_factory.py': (None,),
    'tools/check_uid_follows_save.py': (None,),
    'tools/split_check.py': ('main',),
    'tools/career_audit.py': (None,),
    'tools/friend_audit.py': (None,),
    'tools/friend_teamguns_check.py': ('main',),
    'tools/simulate_pools.py': (None,),
    'tools/_verify_borrow_counter.py': (None,),
    'tools/_verify_factory_fix.py': (None,),
    'tools/_verify_gasha.py': (None,),
    'tools/_verify_rescue.py': (None,),
    'tools/_verify_sixfix.py': (None,),
    'tools/_hit_gemtoitem.py': (None,),
    'tools/_g6b_probe.py': ('main',),
    'tools/_probe_daily_r14.py': ('main',),
    'tools/test_copy_runtime.py': ('run_child',),
    'tools/verify_resource_manifest.py': ('smoke', 'handler-checks', 'check_isolated_server_import', 'load_gfserver_module'),
}
DYNAMIC = {
    'tools/regression_check.py': ('tools/trim_manifest.py', 'tools/test_peer_lua.py', FETCH_COPY),
    'tools/test_peer_lua.py': (PEER_LUA_COPY,),
    'tools/verify_resource_manifest.py': ('server/gfserver.py',),  # only --isolation-smoke
    'tools/test_copy_runtime.py': ('tools/test_isolation_probes.py', 'tools/test_passbuy_response.py',
                                   *HANDOFF, *EVIDENCE_HANDOFF),
}
CHESS_ENTRIES = {
    'offline': (), 'selftest_board': (), 'selftest_rules': (), 'selftest_team': (),
    'selftest_game': (), '_play_offline_game': (3, False),
    '_selftest_play_game': (None, None, False), '_run_offline_selftest': (),
}
BUSINESS = {'handlers', 'handlers_impl', 'state', 'gfserver', 'event_control', 'chess_gateway', 'mall_admin_store'}
ABS_ROOT = re.compile(r'claude[\\/]+gf[\\/]+gfserver', re.I)
ENV_ROOT = re.compile(
    r'\b(?:(?:os\s*\.\s*)?environ\s*(?:\.\s*(?:get|pop|setdefault)\s*\(|\[)|(?:os\s*\.\s*)?getenv\s*\()'
    r'\s*[\'\"](?=[^\'\"]*(?:\bROOT\b|_ROOT|ROOT_|_REPO|REPO_|_SERVER_DIR|_PROJECT_DIR|_ASSETS_SRC|GF_FRIEND_STATE_FILE|GF_CERT_DIR|GF_CERT\b|GF_KEY\b))[^\'\"]+[\'\"]', re.I)
# Exact source line + text: no broad waiver by file or path pattern.
SCAN_ALLOW = {
    ('tools/verify_historical_contracts.py', 59,
     r"old_root = r'(?i:[A-Z]:\\claude\\gf" + r"\\gfserver)(?=\\(?:server|tools)\b)'"):
        '只读匹配已校验的历史 Git 对象文本；不是路径访问，不指向生产数据',
    ('server/gfserver.py', 68, 'CERT_DIR = os.environ.' + 'get("GF_CERT_DIR") or os.path.join(BASE, "certs")'):
        '副本入口清除覆盖；仅读 TLS 证书目录配置，不指向生产状态',
    ('server/gfserver.py', 4562, 'crt = os.environ.' + 'get("GF_CERT") or os.path.join(CERT_DIR, "server.crt")'):
        'TLS 启动函数仅取证书输入；副本烟测不调用，不指向生产状态',
    ('server/gfserver.py', 4563, 'key = os.environ.' + 'get("GF_KEY") or os.path.join(CERT_DIR, "server.key")'):
        'TLS 启动函数仅取密钥输入；副本烟测不调用，不指向生产状态',
    ('server/local_ui.py', 174,
     "os.environ." + "setdefault('GF_CERT', os.path.join(path, 'certs', 'server.crt'))"):
        '快捷设置子进程启动前仅设 TLS 证书默认路径，不覆盖已设环境变量，不指向生产状态',
    ('server/local_ui.py', 175,
     "os.environ." + "setdefault('GF_KEY', os.path.join(path, 'certs', 'server.key'))"):
        '快捷设置子进程启动前仅设 TLS 私钥默认路径，不覆盖已设环境变量，不指向生产状态',
    ('server/handlers_impl/social.py', 1960, 'FRIEND_STATE_FILE = (os.environ.' + 'get("GF_FRIEND_STATE_FILE")'):
        '该行只读环境；每个接入入口在导入前清除此覆盖，实际状态路径只能使用副本默认值',
}


def need(condition, message):
    if not condition:
        raise AssertionError(message)


def read_source(rel):
    path = ROOT / rel
    need(path.is_relative_to(ROOT) and stat.S_ISREG(plain_path(path).st_mode), f'unsafe source: {rel}')
    return path.read_text(encoding='utf-8-sig')


def modules():
    # Index Python modules only, not repository data or external packages.
    result = {}
    for base in ('tools', 'server', 'server/handlers_impl', 'tools/tests'):
        directory = ROOT / base
        need(stat.S_ISDIR(plain_path(directory).st_mode), f'missing module directory: {base}')
        for path in sorted(directory.glob('*.py')):
            rel = path.relative_to(ROOT).as_posix()
            names = [path.stem]
            if base == 'server/handlers_impl':
                names = ['handlers_impl' if path.stem == '__init__' else f'handlers_impl.{path.stem}']
            for name in names:
                result.setdefault(name, []).append(rel)
    return result


def closure():
    index = modules()
    # Start with every Python source actually copied into the specified trees,
    # not only registered entries, and cross-check the separate copy inventory.
    tools = ROOT / 'tools'
    tool_sources = {p.relative_to(ROOT).as_posix() for p in tools.rglob('*.py') if '__pycache__' not in p.parts}
    need(tool_sources == {'tools/' + p for p in TOOLS_PY}, 'copy tool source inventory differs')
    pending = set(ENTRIES) | tool_sources | {p for paths in index.values() for p in paths}
    sources, trees = {}, {}
    while pending:
        rel = min(pending)
        pending.remove(rel)
        if rel in sources:
            continue
        sources[rel] = text = read_source(rel)
        trees[rel] = tree = ast.parse(text, filename=rel)
        pending.update(DYNAMIC.get(rel, ()))
        for n in ast.walk(tree):
            if isinstance(n, ast.Import):
                names = [a.name for a in n.names]
            elif isinstance(n, ast.ImportFrom):
                name = n.module or ''
                if n.level and rel.startswith('server/handlers_impl/'):
                    name = '.'.join(filter(None, ('handlers_impl', name)))
                names = [name, *(f'{name}.{a.name}' for a in n.names)]
            else:
                continue
            for name in names:
                pending.update(index.get(name, ()))
                pending.update(index.get(name.partition('.')[0], ()))
    return sources, trees


def scan(sources):
    hits = set()
    for rel, text in sorted(sources.items()):
        for pattern in (ABS_ROOT, ENV_ROOT):
            for match in pattern.finditer(text):
                line = text.count('\n', 0, match.start()) + 1
                hits.add((rel, line, text.splitlines()[line - 1].strip()))
    for hit in sorted(hits & SCAN_ALLOW.keys()):
        print(f'  allow {hit[0]}:{hit[1]} {SCAN_ALLOW[hit]}')
    need(hits == SCAN_ALLOW.keys(), 'unexpected/stale match: ' + ', '.join(
        f'{rel}:{line}' for rel, line, _ in sorted(hits ^ SCAN_ALLOW.keys())))
    return f'{len(sources)} Python files; {len(hits)} allowlisted; 0 unexpected'


def marker_check():
    source = copy_source(ROOT)
    need(source != ROOT and ROOT.is_relative_to(source / '.tmp/isolated'), 'not under source isolation boundary')
    marker = json.loads((ROOT / MARKER).read_text(encoding='utf-8'))
    files = size = 0
    for base, dirs, names in os.walk(ROOT, followlinks=False, onerror=raise_error):
        for entry in dirs + names:
            path = Path(base) / entry
            info = path.lstat()
            need(not linked(info), f'linked copy entry: {path.relative_to(ROOT)}')
            need(stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode), 'not a regular file or directory')
            if stat.S_ISREG(info.st_mode):
                files += int(path != ROOT / MARKER)
                size += info.st_size if path != ROOT / MARKER else 0
    # Existing tests may add files to the copy after creation, so do not treat
    # the creation counts as an integrity hash of the mutable test data.
    need(marker['files'] > 0 and marker['bytes'] > 0 and isinstance(marker['skipped'], list), 'invalid inventory marker')
    for field, inventory in (('cdn_inputs', CDN_INPUTS), ('gate_inputs', GATE_INPUTS)):
        records = marker.get(field)
        need(isinstance(records, dict) and records.keys() == inventory.keys(), f'{field}: marker input set differs')
        for rel, digest in records.items():
            path = ROOT / rel
            local_regular(ROOT, path)
            with path.open('rb') as fh:
                need(hashlib.file_digest(fh, 'sha256').hexdigest() == digest, f'{field}: SHA256 differs for {rel}')
    cdn_android = {rel for rel in CDN_INPUTS if Path(rel).parent.as_posix() == ANDROID_CDN_DIR}
    cdn_top = {rel for rel in CDN_INPUTS if Path(rel).parent.as_posix() == CDN_DIR}
    need(cdn_android | cdn_top == set(CDN_INPUTS), 'CDN_INPUTS outside the two authorized directories')
    need({p.relative_to(ROOT).as_posix() for p in (ROOT / ANDROID_CDN_DIR).iterdir()} == cdn_android,
         f'{ANDROID_CDN_DIR} must contain exactly its authorized files in a fresh copy')
    need(cdn_top <= {p.relative_to(ROOT).as_posix() for p in (ROOT / CDN_DIR).iterdir()},
         f'{CDN_DIR} is missing required authorized inputs')
    need({p.relative_to(ROOT).as_posix() for p in (ROOT / '.tmp').iterdir()} == set(GATE_INPUTS),
         '.tmp must contain exactly its authorized files in a fresh copy')
    need(not os.path.lexists(ROOT / PEER_LUA_SOURCE), 'collaborator Lua CLI installed at unsafe depth')
    local_regular(ROOT, ROOT / PEER_LUA_COPY)
    need(not os.path.lexists(ROOT / FETCH_SOURCE), 'host resource downloader CLI was copied')
    local_regular(ROOT, ROOT / FETCH_COPY)
    need(not os.path.lexists(ROOT / PATCH_ACTIVE_LUA_SOURCE), 'host Lua publisher CLI was copied')
    local_regular(ROOT, ROOT / PATCH_ACTIVE_LUA_COPY)
    for base in ('android-server/tools', 'android-server/app/src/main/python'):
        need(not any(p.suffix.casefold() in {'.py', '.pyw', '.sh', '.bat', '.cmd', '.ps1', '.exe', '.dll', '.com', '.jar'}
                     for p in (ROOT / base).rglob('*') if p.is_file()), f'executable Android source: {base}')
    for path in ROOT.iterdir():
        need(not path.is_file() or not tool_exclusion(path.relative_to(ROOT)),
             f'host launcher copied to root: {path.name}')
    for rel in ('tools/gh_mirror_push.py', 'tools/l1_battle_admin.py', 'tools/build_clean_apk.py',
                'tools/resdata_mono.bin',
                'server/content/player/l1.json.pre4507grant.bak', 'server/logs/crashlog.txt'):
        need(not os.path.lexists(ROOT / rel), f'excluded host file was copied: {rel}')
    for path in (ROOT / 'tools').rglob('*'):
        if path.is_file():
            need(not tool_exclusion(path.relative_to(ROOT)), f'unreviewed executable in copy: {path.name}')
    return (f'{files} regular files / {size} bytes, no links; '
            f'{len(CDN_INPUTS)} CDN and {len(GATE_INPUTS)} gate input hashes verified')


def raise_error(exc):
    raise exc


def guard_control():
    source = copy_source(ROOT)
    other = runpy.run_path(str(source / 'tools/test_isolation.py'))
    try:
        other['require_isolated_root']()
    except other['IsolationError']:
        pass
    else:
        raise AssertionError('original worktree was accepted')
    need(require_isolated_root() == ROOT, 'copy root mismatch')
    from make_test_isolation import destination
    try:
        destination(source, ROOT / '.tmp/isolated/nested')
    except IsolationError:
        pass
    else:
        raise AssertionError('copy builder accepted a nested isolation boundary')
    need(all(Path(os.environ[k]) == ROOT / '.tmp' for k in ('TEMP', 'TMP', 'TMPDIR')), 'temp escape')
    # Load the actual copy-local module definitions only, with a synthetic
    # guard failure and sentinel modules that must not be used.
    class Rejected(AssertionError):
        pass

    def rejected(*args):
        raise Rejected

    forbidden = dict.fromkeys(BUSINESS, None)
    for rel, name in (('tools/verify_plan2.py', 'load_handlers'),
                      ('tools/verify_gasha_draw.py', 'load_handlers'),
                      ('tools/verify_resource_manifest.py', 'load_gfserver_module')):
        with patch.dict(sys.modules, forbidden), patch('test_isolation.require_isolated_root', rejected):
            loader = runpy.run_path(str(ROOT / rel))[name]
            try:
                loader()
            except Rejected:
                pass
            else:
                raise AssertionError(f'{rel}:{name} did not fail before business import')
    # Exercise the actual v0.2.2 CLI dispatch, then its direct entry with a
    # synthetic foreign binding and the real copy guard already cached.
    from contextlib import redirect_stdout
    from io import StringIO
    for rel in ('tools/test_v022_seed_mail_business.py', 'tools/test_v022_switch_business.py'):
        with (patch.dict(sys.modules, {**forbidden, 'test_v022_seed_mail_business': None}),
              patch.object(sys, 'path', sys.path[:]), redirect_stdout(StringIO()),
              patch('test_isolation.require_isolated_root', side_effect=Rejected) as guard,
              patch('test_copy_runtime.enter_copy', side_effect=AssertionError('runtime entered before guard')) as enter,
              patch.object(tempfile, 'TemporaryDirectory', side_effect=AssertionError('fixture entered before guard')) as fixture):
            try:
                runpy.run_path(str(ROOT / rel), run_name='__main__')
            except SystemExit as exc:
                need(exc.code == 2, f'{rel}: guard rejection must be a CLI error')
                guard.assert_called_once_with(ROOT)
                enter.assert_not_called()
                fixture.assert_not_called()
            else:
                raise AssertionError(f'{rel}: real entry did not stop at the copy guard')
        main = runpy.run_path(str(ROOT / rel))['main']
        with (patch.dict(sys.modules, forbidden), patch.object(sys, 'path', sys.path[:]),
              patch.dict(main.__globals__, ROOT=source),
              patch('test_copy_runtime.enter_copy', side_effect=AssertionError('runtime entered with foreign root')) as enter):
            try:
                main()
            except IsolationError as exc:
                need('not from its guarded copy' in str(exc), f'{rel}: wrong mixed-root rejection')
                enter.assert_not_called()
            else:
                raise AssertionError(f'{rel}: foreign entry accepted cached copy guard')
    # Model a host entry with the real copy guard already cached. Only its
    # root binding is synthetic: no host script or host data is opened.
    for rel, binding in (('tools/verify_plan2.py', 'GF_DIR'), ('tools/verify_gasha_draw.py', 'GF_DIR'),
                         ('tools/verify_resource_manifest.py', 'ROOT'), ('tools/split_check.py', 'ROOT')):
        module = runpy.run_path(str(ROOT / rel))
        loader = module.get('load_handlers') or module.get('load_gfserver_module') or module['main']
        with patch.dict(sys.modules, forbidden), patch.dict(loader.__globals__, {binding: source}):
            try:
                loader()
            except IsolationError as exc:
                need('not from its guarded copy' in str(exc), f'{rel}: wrong mixed-root rejection')
            else:
                raise AssertionError(f'{rel}: host entry accepted cached copy guard')
    # Execute only the three audited test scripts with synthetic __file__ and
    # forbidden business imports. The path is metadata, not an input to run_path.
    for rel in ('tools/_verify_rescue.py', 'tools/_verify_sixfix.py', 'tools/_hit_gemtoitem.py'):
        # run_path sets __file__ itself, so simulate the outer script root at
        # the first path operation while keeping the real guard module cached.
        with patch.dict(sys.modules, forbidden):
            if rel == 'tools/_hit_gemtoitem.py':
                get_absolute = Path.absolute
                def foreign_absolute(path):
                    return source / rel if path == ROOT / rel else get_absolute(path)
                control = patch.object(Path, 'absolute', foreign_absolute)
            else:
                get_abspath = os.path.abspath
                def foreign_abspath(path):
                    return str(source / rel) if Path(path) == ROOT / rel else get_abspath(path)
                control = patch.object(os.path, 'abspath', foreign_abspath)
            with control, patch.object(sys, 'path', sys.path[:]):
                try:
                    runpy.run_path(str(ROOT / rel))
                except IsolationError as exc:
                    need('not from its guarded copy' in str(exc), f'{rel}: wrong mixed-root rejection')
                else:
                    raise AssertionError(f'{rel}: accepted a foreign script root')
    # Call the real regression dispatcher with a synthetic foreign ROOT and
    # forbidden imports. Guard rejection must happen before selecting a case.
    dispatcher = runpy.run_path(str(ROOT / 'tools/regression_check.py'))['main']
    with patch.dict(sys.modules, forbidden), patch.dict(dispatcher.__globals__, ROOT=str(source)):
        try:
            dispatcher(['--case', '装备锁 lock/unlock 数组与明文 ack'])
        except IsolationError as exc:
            need('not from its guarded copy' in str(exc), 'wrong regression dispatcher rejection')
        else:
            raise AssertionError('regression dispatcher accepted a foreign root')
    # Simulate a redirected business subtree without constructing a link or
    # opening its target. Test the actual guard, not just marker_check().
    original = os.lstat
    def synthetic_lstat(path, *args, **kwargs):
        if Path(path) == ROOT / 'server/handlers_impl':
            return os.stat_result((stat.S_IFLNK, 0, 0, 1, 0, 0, 0, 0, 0, 0))
        return original(path, *args, **kwargs)
    with patch.object(os, 'lstat', synthetic_lstat):
        try:
            require_isolated_root()
        except IsolationError as exc:
            need('linked or redirected copy entry' in str(exc), 'wrong failure for business subtree')
        else:
            raise AssertionError('redirected business subtree accepted')
    def synthetic_log_lstat(path, *args, **kwargs):
        if Path(path) == ROOT / 'logs':
            return os.stat_result((stat.S_IFLNK, 0, 0, 1, 0, 0, 0, 0, 0, 0))
        return original(path, *args, **kwargs)
    with patch.object(os, 'lstat', synthetic_log_lstat), patch.dict(sys.modules, forbidden):
        try:
            dispatcher([])
        except IsolationError as exc:
            need('linked or redirected' in str(exc), 'wrong copy cwd log rejection')
        else:
            raise AssertionError('regression dispatcher accepted redirected cwd logs')
    from unittest.mock import Mock
    from types import ModuleType
    with patch.dict(sys.modules, forbidden), patch.object(sys, 'argv', ['chess_gateway.py', '--selftest']):
        module = runpy.run_path(str(ROOT / 'server/chess_gateway.py'))
        for scope, args in CHESS_ENTRIES.items():
            name = 'main' if scope == 'offline' else scope
            enter = Mock(side_effect=Rejected)
            with patch('test_isolation.require_isolated_root', enter):
                try:
                    module[name](*args)
                except Rejected:
                    enter.assert_called_once_with()
                else:
                    raise AssertionError(f'imported chess {name} did not stop at guard')
    # A module global may retain host state even after its sys.modules slot is gone.
    foreign_state = ModuleType('state')
    foreign_state.__file__ = str(source / 'server/state.py')
    direct = module['selftest_game']
    with patch.dict(direct.__globals__, state=foreign_state):
        try:
            direct()
        except IsolationError as exc:
            need('not from the test copy: state' in str(exc), 'wrong chess state-source rejection')
        else:
            raise AssertionError('chess accepted a retained host state module')
    # Cold sys.modules and a warm private loader cache use the same rule.
    foreign = ModuleType('gfserver')
    foreign.__file__ = str(source / 'server/gfserver.py')
    loader = runpy.run_path(str(ROOT / 'tools/verify_resource_manifest.py'))['load_gfserver_module']
    for modules, cache in (({'gfserver': foreign}, None), ({}, foreign)):
        with patch.dict(sys.modules, modules), patch.dict(loader.__globals__, _GFSERVER_MOD=cache):
            try:
                loader()
            except IsolationError as exc:
                need('not from the test copy: gfserver' in str(exc), 'wrong module-source rejection')
            else:
                raise AssertionError('cached host gfserver accepted')
    return (f'source, linked tree, 2 v0.2.2 CLI/mixed-root pairs, {len(CHESS_ENTRIES)} chess entry paths '
            'and cold/warm foreign modules rejected')


def call_is(node, name):
    return isinstance(node, ast.Call) and (getattr(node.func, 'id', None) == name
                                           or getattr(node.func, 'attr', None) == name)


def imports_business(node):
    if isinstance(node, ast.Import):
        return any(a.name.partition('.')[0] in BUSINESS for a in node.names)
    if isinstance(node, ast.ImportFrom):
        return (node.module or '').partition('.')[0] in BUSINESS
    return (call_is(node, 'import_module') or call_is(node, '__import__')) and any(
        isinstance(a, ast.Constant) and str(a.value).partition('.')[0] in BUSINESS for a in node.args)


def executes(stmt):
    """Lexical execution nodes, excluding uncalled function/class bodies."""
    if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return
    yield stmt
    for n in ast.iter_child_nodes(stmt):
        yield from executes(n)


def guard_binding(tree, guard):
    """Accept only the directly imported guard, not an unrelated attribute or shadow."""
    need(isinstance(guard.func, ast.Name), 'guard call does not use the imported function')
    name = guard.func.id
    bindings = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                if (alias.asname or alias.name.partition('.')[0]) == name:
                    bindings.append(isinstance(node, ast.ImportFrom) and node.module == 'test_isolation'
                                    and node.level == 0 and alias.name == 'require_isolated_root')
        elif (isinstance(node, ast.Name) and node.id == name and not isinstance(node.ctx, ast.Load)
              or isinstance(node, ast.arg) and node.arg == name
              or isinstance(node, (ast.FunctionDef, ast.ClassDef)) and node.name == name):
            bindings.append(False)
    need(bindings and all(bindings), 'guard binding must come exclusively from test_isolation')


def early_guard(body):
    """Find a guard on the continuing path; a guard in an unrelated if is insufficient."""
    earlier = []
    for stmt in body:
        nodes = tuple(executes(stmt))
        earlier.extend(n for n in nodes if imports_business(n))
        if isinstance(stmt, (ast.Expr, ast.Assign)):
            guard = [n for n in nodes if call_is(n, 'require_isolated_root')]
            if guard:
                need(not earlier, f'unguarded business import at line {earlier[0].lineno}' if earlier else '')
                return guard[0]
        if isinstance(stmt, ast.Try) or (isinstance(stmt, ast.If)
                and ast.unparse(stmt.test) == '_GFSERVER_MOD is None'):
            guard = early_guard(stmt.body)
            if guard is not None:
                need(not any(imports_business(n) and n.lineno < guard.lineno for n in earlier), 'import before try guard')
                return guard
    return None


def entry_body(tree, scope):
    if scope is None:
        return tree.body
    conditions = {'offline': 'args.selftest is not None', 'smoke': "sys.argv[1:] == ['--isolation-smoke']",
                  'handler-checks': "sys.argv[1:] == ['--handler-checks']"}
    name = 'main' if scope in conditions else scope
    funcs = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == name]
    need(len(funcs) == 1, f'missing/duplicate entry: {name}')
    if scope in conditions:
        condition = conditions[scope]
        branch = [n for n in funcs[0].body if isinstance(n, ast.If) and ast.unparse(n.test) == condition]
        need(len(branch) == 1, f'missing guarded {scope} branch')
        return branch[0].body
    return funcs[0].body


def chess_entry_wiring(tree):
    helper = '_enter_offline_test_copy'
    declarations = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
                    and n.name == helper]
    need(len(declarations) == 1 and declarations[0] in tree.body and not declarations[0].decorator_list,
         'chess guard helper is not an unwrapped module function')
    for n in ast.walk(tree):
        need(not ((isinstance(n, ast.Name) and n.id == helper and not isinstance(n.ctx, ast.Load))
                  or (isinstance(n, ast.arg) and n.arg == helper)
                  or (isinstance(n, ast.alias) and (n.asname or n.name.partition('.')[0]) == helper)),
             'chess guard helper is shadowed')
    for scope in CHESS_ENTRIES:
        body = entry_body(tree, scope)
        if (body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant)
                and isinstance(body[0].value.value, str)):
            body = body[1:]
        first = body[0] if body else None
        value = first.value if isinstance(first, (ast.Expr, ast.Assign)) else None
        need(isinstance(value, ast.Call) and isinstance(value.func, ast.Name) and value.func.id == helper
             and not value.args and not value.keywords, f'chess {scope}: copy guard must be the first executable statement')
    helper_body = declarations[0].body
    guard = early_guard(helper_body)
    need(guard is not None, 'chess guard helper lost its direct isolation check')
    gates = [n for stmt in helper_body for n in executes(stmt) if call_is(n, 'enter_copy')]
    binds = [n for stmt in helper_body for n in executes(stmt) if call_is(n, '_bind_runtime')]
    need(len(gates) == len(binds) == 1 and guard.lineno < gates[0].lineno < binds[0].lineno,
         'chess runtime must be isolated and checked for foreign modules before binding')


def entry_wiring(trees):
    for rel, scopes in ENTRIES.items():
        tree = trees[rel]
        module_imports = [n for stmt in tree.body for n in executes(stmt) if imports_business(n)]
        need(not module_imports or None in scopes, f'{rel}: unguarded module import')
        for scope in scopes:
            body = entry_body(tree, scope)
            guard = early_guard(body)
            need(guard is not None, f'{rel}:{scope}: missing early guard')
            guard_binding(tree, guard)
            for stmt in body:
                for n in executes(stmt):
                    if (imports_business(n) or any(call_is(n, name) for name in
                                                   ('load_handlers', 'load_gfserver_module', '_bind_runtime', 'run_path',
                                                    'run_history', '_run_offline_selftest', '_play_offline_game'))) and n.lineno < guard.lineno:
                        raise AssertionError(f'{rel}:{n.lineno}: business boundary before guard')
    chess_entry_wiring(trees['server/chess_gateway.py'])
    history = ROOT / 'tools/verify_historical_contracts.py'
    # Verify the actual prepared text of all fixed scripts, without executing
    # any of their imports, asserts or cases. Git reads only the fixed objects.
    archived = runpy.run_path(str(history))
    need(len(archived['SCRIPTS']) == 3, 'expected three fixed historical scripts')
    for path in archived['SCRIPTS']:
        text = archived['guarded_source'](path)
        tree = ast.parse(text, filename=path)
        need(early_guard(tree.body) is not None and ABS_ROOT.search(text) is None, f'unguarded historical source: {path}')
    historic_calls = [n for n in ast.walk(trees['tools/verify_historical_contracts.py']) if call_is(n, 'run_path')]
    need(len(historic_calls) == 3, 'historical run_path registration changed')
    fixture = ROOT / '.tmp/fixture/l1.json'
    source = copy_source(ROOT).as_posix().casefold()
    for mode in ('attendance', 'monthcard', 'lua', 'lua-suite', 'peer-lua', 'probe',
                 'friend-handoff', 'split-handoff', 's6-handoff', 's7-handoff'):
        cmd = child_command(ROOT, mode, fixture if mode in ('attendance', 'monthcard') else None)
        need(cmd[:5] == [sys.executable, '-B', '-X', 'utf8', '-I'], 'child Python flags differ')
        for arg in cmd[5:]:
            spelling = str(arg).replace('\\', '/').casefold()
            need(not spelling.startswith(source + '/') or Path(arg).is_relative_to(ROOT), 'source path in child argv')
            if Path(arg).is_absolute():
                need(Path(arg).is_relative_to(ROOT), 'child command references external path')
    return f'{sum(map(len, ENTRIES.values())) + len(CHESS_ENTRIES)} guarded scopes, 3 fixed scripts, 3 regression commands'


# A small interpreter for the path AST only; do not import/execute business code.
def path_value(node, values):
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.Name):
        return values[node.id]
    if isinstance(node, ast.Attribute) and node.attr in ('parent', 'parents'):
        return getattr(path_value(node.value, values), node.attr)
    if isinstance(node, ast.Subscript):
        return path_value(node.value, values)[path_value(node.slice, values)]
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        return path_value(node.left, values) / path_value(node.right, values)
    if isinstance(node, ast.Call):
        args = [path_value(a, values) for a in node.args]
        funcs = {'Path': Path, 'os.path.abspath': os.path.abspath, 'os.path.dirname': os.path.dirname,
                 'os.path.join': os.path.join, 'state._runtime_path': lambda p: p,
                 '_player_state._runtime_path': lambda p: p}
        name = ast.unparse(node.func)
        if name in funcs:
            return funcs[name](*args)
        if isinstance(node.func, ast.Attribute) and node.func.attr in ('resolve', 'absolute') and not args:
            return path_value(node.func.value, values).absolute()  # probes must not stat the targets
    raise AssertionError(f'unexpected path expression: {ast.unparse(node)}')


def probe_path(trees, rel, keys):
    values = {'__file__': str(ROOT / rel)}
    for key in keys:
        defs = [n.value for n in ast.walk(trees[rel]) if isinstance(n, ast.Assign)
                and any(isinstance(t, ast.Name) and t.id == key for t in n.targets)]
        need(bool(defs), f'{rel}: missing {key}')
        values[key] = path_value(defs[0], values)
    return Path(values[keys[-1]])


# These are the dynamic loader and scratch-write functions in the host
# resource verifier. Their exact AST-selected source must remain reviewed:
# no general allowance for a function name, a mode variable or a local path.
HOST_REVIEW = {
    'load_make_assets': '02e991ecb3891b70e1779efd39504c24e651a1c436341455d3875e09aa64bbf6',
    'load_audio_dat_module': '9166219d7bf30b1f9c58550d9118f19d4a5be33ac9ff65908f5246d7b796c1db',
    'load_audio_index_rows': '2bc13a419eb2d27104ca66ecba30a641734aec1f5243d9a6d05fc29958c16f5b',
    '_load_fetch_resources_android': '9e91ab4b64ce5ca735ee09426dd59888577d48913b5089362e931140bb4ccbc2',
    '_load_fetch_resources_tools': 'ba78530e5d819c381da97b205e73f042cd98a85f8565dbd6dbe6231f9c6e2b03',
    '_open_asset_zip': 'b3fee79ddf00d57e52c227941d59bc7ac4811a95fb4a491e629f4138c82c5575',
    # The initial CDN read is read-only and validates the current pair. Publisher
    # paths, synthetic seed inputs and all packer outputs stay in one .tmp fixture.
    'check_active_lua_pair_publication': 'a06b06287352b911111796ee90fb82e4db5490e6bde3d4256ca7203625466d43',
    # Path normalization uses str.replace, not a filesystem replacement.
    '_release_path_parts': '692315b06adc1721ff1ef399f13031b7cebd78db0c4ffb75c565998efb2867f2',
    # Audio model only writes fixtures under TemporaryDirectory(dir=ROOT / '.tmp').
    'check_audio_cleanup_model': '82f4e4080de9080a6d774165bed6de9dfcb8e800524c6ebc109a4c35d4a6e594',
    '_stream_to_temp': 'f5269334fd05f5a3da92905dc59adab9de924143e238fa362a62e696f5a6421c',
    'check_apk_no_private_keys': '0f5fcfaeadb0e2691946274c04222c7dad640d436685b2ec4c379f90d3fbdd37',
    'check_private_key_scan_container_limits_fail_closed': '85f22cc5659a62cc49ad1108b9f76e2c3f8473398dc1411e941b01708ac23163',
    'check_fetch_base_installed_guard': 'a2730b6613b6a70b8b395907df2f75966fdb4273dd67c27f5ffdde06b9728d62',
    'check_fetch_extra_member_whitelist': 'def099988bd9f32240f94a9136df3739379ce367e293eb1015c8a63733471ea9',
    # Fake download and bad-input cases use named tempfile contexts; CLI subprocess is --help only.
    'check_fetch_error_messages_clean': '782865c9bf84b9895f414138f99048d6cd291672c55150921fa817418113195e',
    '_tiny_tar': '97c7188f00b5c444779969eabaab042121762f95d67972363ddeb1516b9f6fe5',
    'check_fetch_extract_and_cleanup': '405c388fa1c9710017d7361ace29cbb73125d0aede53330a7132c8c67281253c',
    'check_build_clean_apk_contract': '747d5381d6735f22fe4b0722e3adb6d9e738487768bcd7506b3a4fa5f0149e2b',
    # Host dispatch uses repo_test_temp and brackets it with scratch and data inventories.
    '_run_host_checks': 'a5810d70b19632b2f13a64dd1ed303fd9c31398b11ea5367c3399d3358047aeb',
    'main': '1583281553b11d2f53e53479c95ab122bfed190fa5e1da13ccacb53fd4a828c2',
    '_run_checks': '92ed0c55da2a8c1e8270d5a6389d273816d209b2fcb708e5ec89de8bb9c7b1ba',
}


RESOURCE_VERIFIER = 'tools/verify_resource_manifest.py'
MAKE_ASSETS_SOURCE = 'android-server/tools/make_assets.py'
PUBLICATION_COPY_SOURCES = {
    PATCH_ACTIVE_LUA_SOURCE: PATCH_ACTIVE_LUA_COPY,
    MAKE_ASSETS_SOURCE: MAKE_ASSETS_SOURCE + '.source',
}
# Independent of HOST_REVIEW: these grants are not used by the host call allowlist.
# Pin only import-time code and the definitions reached by the publication check.
PUBLICATION_REVIEW = {
    PATCH_ACTIVE_LUA_SOURCE: {
        'module initialization': '9529dcc57c4d3e00516e339aced61d67e913c657204b5fe2a1ab044f2a05fff5',
        'read_candidate_pair': 'fc8e520d8ab0fd76640fd3e50f2e5aac5d5fd3fc83e459c47cc43557093bdaa6',
        'verify_pair find_resdata find_manifest_entry sha1_dashed_bytes':
            'ee714d563f5f2119f6ecd974f2754f905872828563716c6bbf322d0ba8c6aed5',
        'atomic_publish pair_writer': '36ba64984b06e5b2766060d4fdf2a60f4fd95a62a4c3bde139d8200497f86d10',
        'publish_pair recover_pair finish_pair pair_sha256 sha256_hex':
            '909f7753dddbfb2475e9104665b463fa3b51dfea37a79fa41f3b74addafdac0d',
        'patch_bundle': 'a7a34ea3a465175596fb1a8d4048e92e4f839bb1dc50d5bc79b7e1baee1fd046',
        'load_source parse_targets find_container_map snapshot_text_assets ensure_patchlist_mount '
        'read_text_raw plain_from_raw raw_from_plain xor_stream log':
            'f1d437e62bab33e6cf7abe47b4e22ddce51333bf1e32ca0e16a58ace2ebc57f3',
        'load_added_targets install_added_text_assets add_manifest_rows':
            'e93289515c3d5d035816937485f27f1bac674675e182a565982ce83798df6e48',
        'pr3_lua_targets substitute_available install_pr3_lua_targets':
            '5a04abc93b8f4f1991475ce8905a7bfc0fb0c73e00df728bdfcff202e1282838',
        'main': '39160d9eab9450b111f9b6caf882bc9c1726a186bee242b64c15d34db2a836c8',
    },
    MAKE_ASSETS_SOURCE: {
        'module initialization': 'f8eb2e2289003a28c3a9d73e4745c4c340554d9b23be06c22bd4cf79878a94b4',
        # Validate Lua before reading seeds or opening any of the three outputs.
        # The host publication fixture supplies fixed synthetic seeds.
        'main': '77988173f58d75dc00c1b8f8180ee0d8955365ee1ebdcd9beab1a51af26c1f9d',
        'capture_active_lua_pair': '399b9f8064a3cecc902129f0fbce02bfdbf3e5cf963b5d8d2e14c06518bc1a2f',
        'capture_builtin_seeds': 'c221667db319f986b4165faf480432653540fb1ea35545c8b7d278e926568891',
        'build_zip build_code_extra_index': 'e0b4187fb0dbe0755417e5dd57f3cbe3033f21fbc327adf90b9ceb626540388c',
        'want code_want _needs_clean clean_bytes clean_l1 clean_text _clean_obj':
            '062e1c47b0e2629c6471eb28811fa4944520b6345bcab1d2c048d999734dd1fa',
    },
    'tools/trim_manifest.py': {
        'module initialization': '6a52de49d9df9771ff15ef935664c9010c1a6251e48802bef8b8760d056b4d7a',
        'R W parse resdata_item ab_item bytes_item write_resdata_item write_ab_item write_bytes_item serialize':
            'ee07756a107ae595647c03464f9fa907b6384c933c9a5d3e51c7cf2d04c423ec',
    },
    'tools/repo_test_temp.py': {
        'module initialization': '93fb503858f0d5af904662f635579a667a2da56784dfaa6de934ceb2cfeed2a3',
        'repo_test_temp': 'c0b2e0d3fed67392bf3f9e93daad451b1f45c71debb086ce7f01138935be5fca',
    },
}


def resource_boundary_inputs(sources, trees):
    # These two files never enter closure() or the executable copy inventory.
    sources, trees = dict(sources), dict(trees)
    for rel, inert in PUBLICATION_COPY_SOURCES.items():
        sources[rel] = read_source(inert)
        trees[rel] = ast.parse(sources[rel], filename=inert)
    return sources, trees


def resource_ast_digest(nodes):
    def shape(node):
        if isinstance(node, ast.AST):
            # Omit optional empty fields (e.g. type_params on newer Python).
            return type(node).__name__, tuple((k, shape(v)) for k, v in ast.iter_fields(node)
                                               if v is not None and v != [])
        if isinstance(node, list):
            return tuple(map(shape, node))
        return node

    return hashlib.sha256(repr(tuple(map(shape, nodes))).encode('utf-8')).hexdigest()


def binding_name(node):
    if isinstance(node, ast.Name) and not isinstance(node.ctx, ast.Load):
        return node.id
    if isinstance(node, ast.alias):
        return node.asname or node.name.partition('.')[0]
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef,
                         ast.ExceptHandler, ast.MatchAs, ast.MatchStar)):
        return node.name
    if isinstance(node, ast.MatchMapping):
        return node.rest
    return None


def publication_boundary(tree, functions, trees):
    # Bind the reviewed loader and fixture root to their actual module setup.
    paths = {'ROOT', 'TOOLS', 'MAKE_ASSETS', '_MAKE_ASSETS_MOD'}
    imports = {'import importlib', 'import importlib.util', 'import sys', 'import tempfile',
               'from pathlib import Path', 'from repo_test_temp import repo_test_temp'}
    setup = [n for n in tree.body if isinstance(n, ast.If)
             or isinstance(n, ast.Assign) and any(getattr(t, 'id', None) in paths
                                                  or ast.unparse(t) == 'sys.dont_write_bytecode' for t in n.targets)
             or isinstance(n, (ast.Import, ast.ImportFrom)) and ast.unparse(n) in imports]
    need(resource_ast_digest(setup) == 'c77f88a1ac0049e8fda9c6e14c4138aee14749df0e23a7f63a4e136269a6ec9a',
         'host publication loader/fixture path binding changed')
    setup_nodes = {n for stmt in (*setup, functions['load_make_assets']) for n in ast.walk(stmt)}
    import_state = setup_nodes | {n for name in ('check_fetch_error_messages_clean', '_run_host_checks')
                                  for n in ast.walk(functions[name])}
    names = paths | {'Path', 'importlib', 'sys', 'tempfile', 'repo_test_temp'}
    for stmt in tree.body:
        nodes = executes(stmt) if not isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) else (stmt,)
        for n in nodes:
            need(binding_name(n) not in names or n in setup_nodes,
                 f'host publication path/loader rebound at line {getattr(n, "lineno", "?")}')
    for n in ast.walk(tree):
        if isinstance(n, ast.Global):
            need(not names.intersection(n.names) or n in setup_nodes,
                 f'host publication global path/loader rebound at line {n.lineno}')
        if isinstance(n, ast.Attribute) and ast.unparse(n) in {'sys.path', 'sys.modules', 'sys.dont_write_bytecode'}:
            need(n in import_state, f'unreviewed host publication import-state access at line {n.lineno}')

    for rel, reviews in PUBLICATION_REVIEW.items():
        definitions, init = {}, []
        covered = {name for group in reviews if group != 'module initialization' for name in group.split()}
        for index, node in enumerate(trees[rel].body):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                need(node.name not in definitions, f'publication definition rebound: {rel} {node.name}')
                definitions[node.name] = node
                if node.name not in covered:
                    # Uncalled CLI/helper bodies are not pinned, but their definitions must not execute anything.
                    need(isinstance(node, ast.FunctionDef) and not node.decorator_list and node.returns is None
                         and not getattr(node, 'type_params', ())
                         and not any(n.annotation for n in ast.walk(node.args) if isinstance(n, ast.arg))
                         and all(v is None or isinstance(v, ast.Constant) for v in node.args.defaults + node.args.kw_defaults),
                         f'unreviewed import-time definition: {rel} {node.name}')
            elif not (index == 0 and isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant)
                      and isinstance(node.value.value, str)):
                init.append(node)
        # Prevent an unreviewed definition from shadowing an imported module or a path constant.
        for stmt in init:
            for n in ast.walk(stmt):
                name = binding_name(n)
                need(name not in definitions, f'publication initialization/definition collision: {rel} {name}')
        for group, expected in reviews.items():
            nodes = init if group == 'module initialization' else [definitions.get(name) for name in group.split()]
            need(None not in nodes and resource_ast_digest(nodes) == expected,
                 f'publication review required: {rel} {group}')


def resource_registry_uses(tree, functions):
    names = {'CHECKS', 'HANDLER_CHECKS'}
    assignments = [n for n in tree.body if isinstance(n, ast.Assign) and len(n.targets) == 1
                   and isinstance(n.targets[0], ast.Name) and n.targets[0].id in names]
    need([n.targets[0].id for n in assignments] == ['CHECKS', 'HANDLER_CHECKS'],
         'resource registry assignments changed')
    allowed = {n.targets[0] for n in assignments}
    for owner, test in (('_run_host_checks', 'not in'), ('main', 'in')):
        spelling = f'[(name, fn) for name, fn in CHECKS if name {test} HANDLER_CHECKS]'
        uses = [n for n in ast.walk(functions[owner]) if isinstance(n, ast.ListComp) and ast.unparse(n) == spelling]
        need(len(uses) == 1, f'resource registry dispatch changed: {owner}')
        allowed.update(n for n in ast.walk(uses[0]) if isinstance(n, ast.Name) and n.id in names)
    # The dispatched collections have no dynamic namespace access in this module.
    dynamic = {'globals', 'locals', 'vars', '__builtins__', '__dict__', '__globals__', 'exec', 'eval'}
    for n in ast.walk(tree):
        # Include attributes, imported/declared names and literal reflection, not only Name nodes.
        fields = [v for _, v in ast.iter_fields(n)]
        words = (word for value in fields for word in (value if isinstance(value, list) else (value,)))
        if any(isinstance(word, str) and word in names for word in words):
            need(n in allowed, f'unexpected resource registry reference at line {n.lineno}')
        need(not (isinstance(n, ast.Name) and n.id in dynamic
                  or isinstance(n, ast.Attribute) and n.attr in dynamic
                  or isinstance(n, ast.alias) and (n.name in dynamic or n.name == '*')),
             'unreviewed resource registry namespace access')
        need(binding_name(n) != 'frozenset', 'resource registry frozenset rebound')
    return tuple(n.value for n in assignments)


def host_resource_boundary(sources, trees):
    rel = RESOURCE_VERIFIER
    text, tree = sources[rel], trees[rel]
    need(not any(imports_business(n) for stmt in tree.body for n in executes(stmt)), 'host resource module imports business')
    # Audit roots, callbacks (incl. the registered closures) and the dispatch
    # separately. Inspect bodies reachable by local symbol references.
    functions = {}
    for node in tree.body:
        if isinstance(node, ast.FunctionDef):
            need(node.name not in functions, f'host resource function rebound: {node.name}')
            functions[node.name] = node
    check_list, handler_set = resource_registry_uses(tree, functions)
    need(isinstance(check_list, ast.List)
         and all(isinstance(n, ast.Tuple) and len(n.elts) == 2 and isinstance(n.elts[0], ast.Constant)
                 and isinstance(n.elts[0].value, str) for n in check_list.elts)
         and isinstance(handler_set, ast.Call) and ast.unparse(handler_set.func) == 'frozenset'
         and not handler_set.keywords and len(handler_set.args) == 1
         and isinstance(handler_set.args[0], ast.Set) and len(handler_set.args[0].elts) == 3,
         'resource registry shape changed')
    checks = check_list.elts
    callbacks = {n.id for row in checks for n in ast.walk(row.elts[1]) if isinstance(n, ast.Name)}
    dispatch = callbacks | set(HOST_REVIEW)
    need(dispatch <= functions.keys(), 'resource callback/dispatch definition missing')
    # A fixed callback expression must still resolve to its reviewed definition.
    for stmt in tree.body:
        nodes = executes(stmt) if not isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) else (stmt,)
        for n in nodes:
            name = binding_name(n)
            need(name not in dispatch or n is functions[name],
                 f'resource callback/dispatch binding changed: {name}')
    for n in ast.walk(tree):
        if isinstance(n, ast.Global):
            need(not dispatch.intersection(n.names), f'resource callback/dispatch declared global at line {n.lineno}')
        if isinstance(n, ast.Attribute) and not isinstance(n.ctx, ast.Load) and isinstance(n.value, ast.Name):
            need(n.value.id not in dispatch, f'resource callback/dispatch mutated at line {n.lineno}')
    selected = ast.literal_eval(handler_set.args[0])
    registry = [(ast.literal_eval(n.elts[0]), ast.unparse(n.elts[1])) for n in checks]
    labels = [label for label, _ in registry]
    handlers = (
        ('音频 .dat 并发请求全部成功', 'lambda: _isolated_audio_check(check_audio_dat_concurrent_requests)'),
        ('音频 .dat 去重别名回退', 'lambda: _isolated_audio_check(check_audio_dat_dedup_alias_fallback)'),
        ('音频 .dat 索引缺失 404 不喂旧字节', 'lambda: _isolated_audio_check(check_audio_dat_missing_index_404)'),
    )
    need(len(labels) == len(set(labels)) == 79 and selected == {label for label, _ in handlers}
         and tuple(row for row in registry if row[0] in selected) == handlers
         and sum(label not in selected for label in labels) == 76, 'resource registry partition changed')
    publication = ('活跃 Lua 包/清单候选事务恢复与阻断', 'check_active_lua_pair_publication')
    need(registry[1] == publication and sum(cb == publication[1] for _, cb in registry) == 1
         and publication[0] not in selected, 'active Lua publication registration changed')
    # Fixed ordered HEAD baseline, with the manifest label updated to 190327 and
    # the v0.2.4 server.zip 首充两图原件 check added.
    baseline = json.dumps(registry[:1] + registry[2:], ensure_ascii=False, separators=(',', ':'))
    need(hashlib.sha256(baseline.encode('utf-8')).hexdigest() ==
         '2f640fc106c34204caba44efb32f623cb36d494d1724da9a555622cb08785cb2',
         'original resource registry changed')
    for name, digest in HOST_REVIEW.items():
        fn = functions[name]
        code = ast.get_source_segment(text, fn)
        decorators = ['contextmanager'] if name == '_open_asset_zip' else []
        need([ast.unparse(d) for d in fn.decorator_list] == decorators
             and hashlib.sha256(code.encode()).hexdigest() == digest, f'host review required: {rel}:{fn.lineno} {name}')
    need(resource_ast_digest([functions[name] for name in ('check_manifest_entry', 'check_bundle_file')]) ==
         '745945f73e5e63ba095d62d7ae07c851d3932f1c319eed874b0dea9bd3724059',
         'resource registry callback factories changed')
    publication_boundary(tree, functions, trees)
    pending = [('_run_host_checks', functions['_run_host_checks']),
               ('_run_checks', functions['_run_checks'])]
    pending += [('registry', n.elts[1]) for n in checks if ast.literal_eval(n.elts[0]) not in selected]
    seen = set()
    changes = {'write_bytes', 'write_text', 'unlink', 'rename', 'replace', 'mkdir', 'makedirs',
               'rmdir', 'rmtree', 'remove', 'chmod', 'utime', 'link', 'symlink', 'mkstemp',
               'writestr', 'copy', 'copyfile', 'copy2', 'move', 'truncate', 'touch'}
    for owner, scope in pending:
        if owner != 'registry' and owner in seen:
            continue
        seen.add(owner)
        for n in ast.walk(scope):
            need(not imports_business(n), f'host resource business import: {rel}:{n.lineno}' if hasattr(n, 'lineno') else '')
            if isinstance(n, ast.Name) and n.id in functions:
                pending.append((n.id, functions[n.id]))
            if not isinstance(n, ast.Call):
                continue
            name = ast.unparse(n.func)
            leaf = name.rpartition('.')[2]
            if owner in HOST_REVIEW:
                continue
            if ast.unparse(n) in {"section.replace('__GF_AUDIO_SEED_NAMES__', '\\n'.join((r['fileName'] for r in seed)))",
                                  "rel.replace(os.sep, '/')"}:
                continue  # pure string processing
            mode_args = []
            if leaf == 'open':
                if name in ('z.open', 'zf.open', 'outer.open') and len(n.args) == 1:
                    pass  # read from an open archive, no mode provided
                elif name in ('open', 'tarfile.open', 'os.open', 'io.open'):
                    mode_args = n.args[1:2]
                else:
                    mode_args = n.args[:1]
            modes = mode_args + [k.value for k in n.keywords if k.arg in ('mode', 'flags')]
            write_mode = any(not isinstance(m, ast.Constant) or not isinstance(m.value, str)
                             or any(c in m.value for c in 'wax+') for m in modes)
            if name in ('open', 'path.open') and n.args and ast.unparse(n.args[-1]) in ("'rb'", "'r'"):
                write_mode = False
            need(not (leaf in changes or leaf in {'exec_module', 'run_path', 'import_module', '__import__', 'exec', 'eval', 'fdopen'}
                      or leaf == 'open' and write_mode or name == 'os.open'), f'unreviewed host file/loader call: {rel}:{n.lineno} {name}')
    return f'{rel}:{functions["_run_host_checks"].lineno}: 76 artifact checks / 3 copy-only; reviewed temp writers and loader paths'


def resource_registry_controls(sources, trees):
    # The same verifier, with the same inert copy inputs, must first accept reality.
    host_resource_boundary(sources, trees)
    cases = (
        (RESOURCE_VERIFIER, '\nHANDLER_CHECKS = frozenset({',
         '\nCHECKS += [("unexpected", check_manifest_url)]\n\nHANDLER_CHECKS = frozenset({',
         'unexpected resource registry reference at line {}'),
        (PATCH_ACTIVE_LUA_SOURCE, 'def read_candidate_pair(bundle, manifest, backup_dir):\n',
         'def read_candidate_pair(bundle, manifest, backup_dir):\n    raise ValueError("negative control")\n',
         f'publication review required: {PATCH_ACTIVE_LUA_SOURCE} read_candidate_pair'),
        (MAKE_ASSETS_SOURCE, 'def main():\n    captured = capture_active_lua_pair()\n',
         'def main():\n    captured = None\n',
         f'publication review required: {MAKE_ASSETS_SOURCE} main'),
        (PATCH_ACTIVE_LUA_SOURCE, 'def pr3_lua_targets():\n',
         'def pr3_lua_targets():\n    raise SystemExit("negative control")\n',
         f'publication review required: {PATCH_ACTIVE_LUA_SOURCE} '
         'pr3_lua_targets substitute_available install_pr3_lua_targets'),
        (PATCH_ACTIVE_LUA_SOURCE, 'def main():\n    ap = argparse.ArgumentParser()\n',
         'def main():\n    raise SystemExit("negative control")\n    ap = argparse.ArgumentParser()\n',
         f'publication review required: {PATCH_ACTIVE_LUA_SOURCE} main'),
    )
    originals = {rel: (sources[rel], ast.dump(trees[rel], include_attributes=True)) for rel, *_ in cases}
    rejected = 0
    for rel, before, after, expected in cases:
        text = sources[rel]
        need(text.count(before) == 1, f'{rel}: negative control injection point changed')
        expected = expected.format(text.count('\n', 0, text.index(before)) + 2)
        changed = text.replace(before, after, 1)
        changed_tree = ast.parse(changed, filename=rel)
        need(ast.dump(changed_tree) != ast.dump(trees[rel]), f'{rel}: negative control did not change the AST')
        try:
            host_resource_boundary({**sources, rel: changed}, {**trees, rel: changed_tree})
        except AssertionError as exc:
            need(str(exc) == expected, f'{rel}: wrong negative control rejection: {exc}')
            rejected += 1
        else:
            raise AssertionError(f'{rel}: registry/publication negative control was accepted')
    need(all((sources[rel], ast.dump(trees[rel], include_attributes=True)) == original
             for rel, original in originals.items()), 'negative controls changed the original inputs')
    return f'{rejected} rejected'


def full_snapshot_probe():
    from make_test_isolation import snapshot
    with tempfile.TemporaryDirectory(dir=ROOT / '.tmp', prefix='byte_sentinel_') as work:
        root = Path(work)
        content = root / 'server/content'
        data = root / 'server/data'
        content.mkdir(parents=True)
        data.mkdir()
        config = data / 'non_key.cfg'
        config.write_bytes(b'first')
        before = snapshot(include_paths=True, all_regular_bytes=True, root=root)
        config.write_bytes(b'other')
        after = snapshot(include_paths=True, all_regular_bytes=True, root=root)
        name = 'server/data/non_key.cfg'
        need(before['key_sha256'] == after['key_sha256'] and before['paths'][name][4] == after['paths'][name][4]
             and before['all_regular_sha256'][name] != after['all_regular_sha256'][name],
             'full host snapshot cannot detect a same-length non-key data change')
    return 'same-length change to non-key data detected by streaming digest'


def path_probe(trees):
    paths = (
        ('server/state.py', ('_HERE', 'L1_FILE'), 'server/content/player/l1.json'),
        ('server/handlers_impl/battle.py', ('_BATTLE_STATE_PATH',), 'server/data/battle_state.json'),
        ('server/event_control.py', ('BASE', 'DATA_DIR', 'STATE_FILE'), 'server/data/events_state.json'),
        ('server/gfserver.py', ('BASE', 'LOG_DIR'), 'server/logs'),
        ('server/chess_gateway.py', ('BASE', 'LOG_DIR'), 'server/logs'),
        ('server/handlers_impl/common.py', ('_MAIL_PATH',), 'server/content/player/mail.json'),
        ('tools/verify_plan2.py', ('TOOLS_DIR', 'GF_DIR', 'SERVER_DIR', 'L1_FILE'), 'server/content/player/l1.json'),
        ('tools/verify_gasha_draw.py', ('TOOLS_DIR', 'GF_DIR', 'SERVER_DIR', 'L1_FILE'), 'server/content/player/l1.json'),
    )
    for rel, keys, expected in paths:
        path = probe_path(trees, rel, keys)
        need(path.is_relative_to(ROOT) and path == ROOT / expected, f'{rel}:{keys[-1]} leaves copy')
        if expected != 'server/logs':
            local_regular(ROOT, path, missing=True)
        elif os.path.lexists(path):
            need(stat.S_ISDIR(plain_path(path).st_mode), 'logs is not a plain directory')
        else:
            plain_path(path.parent)
        need(path.resolve().is_relative_to(ROOT), f'{rel}:{keys[-1]} resolves outside the copy')
    from test_copy_runtime import enter_copy
    enter_copy(require_isolated_root())
    for rel in ('server/handlers_impl/battle.py', 'server/handlers_impl/battle_settle.py'):
        calls = [n for n in ast.walk(trees[rel]) if call_is(n, 'join') and n.args
                 and isinstance(n.args[0], ast.Constant) and n.args[0].value == 'logs']
        need(calls, f'{rel}: relative log path missing from probe')
        for n in calls:
            path = Path(path_value(n, {})).absolute()
            need(path.is_relative_to(ROOT / 'logs'), f'{rel}:{n.lineno}: relative log escaped copy cwd')
            if path != ROOT / 'logs':
                local_regular(ROOT, path, missing=True)
            elif os.path.lexists(path):
                need(stat.S_ISDIR(plain_path(path).st_mode), 'copy cwd logs is not a plain directory')
    return 'actual L1, battle, events, mail, absolute and cwd-relative logs stay in the copy'


def child_probe():
    overrides = dict.fromkeys(('GF_LUA53_LIB', 'GIT_DIR', 'GIT_WORK_TREE', 'GIT_INDEX_FILE',
                               'GIT_COMMON_DIR', 'GIT_CEILING_DIRECTORIES'), 'must-not-be-inherited')
    with patch.dict(os.environ, overrides):
        cp = run_child('probe', capture_output=True, text=True, encoding='utf-8', timeout=30)
        need(cp.returncode == 0, f'child rc={cp.returncode}: {cp.stderr[-400:]}')
        result = json.loads(cp.stdout)
        need(Path(result['cwd']) == ROOT and not result['gf_lua53_lib'], 'child inherited host cwd or Lua override')
        need(result['git_keys'] == ['GIT_CEILING_DIRECTORIES'] and Path(result['git_ceiling']) == ROOT.parent
             and not result['git_discovered'], 'child Git reached source worktree or inherited Git overrides')
        from test_isolation_lua import CASES
        for mode, expected in [('lua', [CASES['passbuy'][1]]), ('lua-suite', [case[1] for case in CASES.values()])]:
            cp = run_child(mode, capture_output=True, text=True, encoding='utf-8', timeout=180)
            need(cp.returncode == 0, f'{mode} rc={cp.returncode}: {cp.stderr[-800:]} / {cp.stdout[-400:]}')
            need(all(cp.stdout.splitlines().count(text) == 1 for text in expected), f'{mode}: missing Lua summary')
            for text in expected:
                print('  ' + text)
    return 'copy cwd, sanitized environment, Git ceiling, PassBuy and full embedded Lua suite'


def peer_lua_probe():
    cp = run_child('peer-lua', capture_output=True, text=True, encoding='utf-8', timeout=90)
    summary = 'PASS Lua 5.3, 21 + 6 named callbacks invoked, 0 collisions, 0 unexpected errors'
    need(cp.returncode == 0 and cp.stdout.splitlines().count(summary) == 1,
         f'collaborator Lua rc={cp.returncode}: {cp.stderr[-550:]} / {cp.stdout[-300:]}')
    return summary


def source_copy_cleanup_control():
    from make_test_isolation import populate_new
    from test_copy_fs import pinned
    class SyntheticFailure(Exception):
        pass

    with tempfile.TemporaryDirectory(dir=ROOT / '.tmp', prefix='owned_delete_') as folder:
        base = Path(folder)
        dest, other = base / 'owned', base / 'other'
        other.mkdir()
        (other / 'keep').write_text('synthetic', encoding='utf-8')

        def fail(path, *unused):
            (path / 'partial').write_text('synthetic', encoding='utf-8')
            try:
                path.rename(base / 'moved')
            except PermissionError:
                pass  # The actual Windows handle must prevent the replacement.
            else:
                raise AssertionError('owned destination could be renamed during copy')
            raise SyntheticFailure

        with pinned(base), patch('make_test_isolation.populate', fail):
            try:
                populate_new(dest, set(), set(), {}, {base})
            except SyntheticFailure:
                pass
            else:
                raise AssertionError('copy failure did not propagate')
        need(not dest.exists() and (other / 'keep').read_text(encoding='utf-8') == 'synthetic',
             'cleanup removed the wrong directory or left the owned partial copy')
    return 'Windows pinned destination refused rename; cleanup removed only the partial copy'


def fixture_controls():
    from test_isolation_probes import attendance, monthcard, fixture_paths
    with tempfile.TemporaryDirectory(dir=ROOT / '.tmp', prefix='guard_fixture_') as folder:
        scratch = Path(folder)
        local = scratch / 'l1.json'
        local.write_text('{}', encoding='utf-8')
        need(fixture_paths(ROOT, local)[0] == local, 'valid synthetic fixture rejected')
        for fn in (attendance, monthcard):
            try:
                # Existing only in the copy, but outside the allowed fixture subtree.
                fn(ROOT / 'tools/l1.json')
            except IsolationError:
                pass
            else:
                raise AssertionError('direct child helper accepted an out-of-bound fixture')
        log = local.with_suffix('.changes.log')
        log.mkdir()
        for fn in (attendance, monthcard):
            try:
                fn(local)
            except IsolationError:
                pass
            else:
                raise AssertionError('direct child helper accepted a non-regular change log')
        # Exercise the lstat link branch without creating any link or reading a target.
        original_stat = Path.lstat
        def synthetic_lstat(path, *args, **kwargs):
            if path == log:
                return os.stat_result((stat.S_IFLNK, 0, 0, 1, 0, 0, 0, 0, 0, 0))
            return original_stat(path, *args, **kwargs)
        with patch.object(Path, 'lstat', synthetic_lstat):
            try:
                fixture_paths(ROOT, local)
            except IsolationError as exc:
                need('linked or redirected' in str(exc), 'wrong failure for a linked sidecar')
            else:
                raise AssertionError('linked sidecar lstat was accepted')
    return 'direct helpers rejected out-of-bound/non-regular paths; link lstat negative control passed'


def fixture_observer_probe(trees):
    rel = 'tools/regression_check.py'
    tree = trees[rel]
    code = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == '_TempL1')
    observer = next(n for n in code.body if isinstance(n, ast.FunctionDef) and n.name == '_observe_fixture_writes')
    negative = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 't_fixture_write_observer')
    for path, candidate in trees.items():
        for node in ast.walk(candidate):
            if (getattr(node, 'id', '') == '_observe_fixture_writes'
                    or getattr(node, 'attr', '') == '_observe_fixture_writes'
                    or isinstance(node, ast.FunctionDef) and node.name == '_observe_fixture_writes'):
                need(path == rel and any(block.lineno <= node.lineno <= block.end_lineno for block in (code, negative)),
                     f'observer escaped fixture: {path}:{node.lineno}')
            if isinstance(node, ast.Call):
                need(ast.unparse(node.func) not in ('sys.addaudithook', 'isolated_test', 'active_scope'),
                     f'legacy isolation mechanism: {path}:{node.lineno}')
    need(any(isinstance(n, ast.Tuple) and len(n.elts) == 2 and getattr(n.elts[1], 'id', '') == negative.name
             for n in ast.walk(tree)), 'fixture observer negative control is not registered')
    # The isolated negative control is a registered case, not the whole regression.
    # Load the guarded test definitions only (no _entry/business import).
    defs = runpy.run_path(str(ROOT / rel))
    defs[negative.name]()
    return f'{rel}:{observer.lineno}-{observer.end_lineno}; registered negative {negative.name} passed'


def resource_dependency_probe():
    # Execute only the registered synthetic-tar case, not the full regression.
    from test_copy_runtime import enter_copy
    enter_copy(require_isolated_root())
    case = runpy.run_path(str(ROOT / 'tools/regression_check.py'))['t_resource_manual_marker']
    case()
    return 't_resource_manual_marker passed using the exact copied host implementation'


def handoff_probe(trees):
    from make_test_isolation import KEY_FILES, snapshot
    modes = {'tools/friend_teamguns_check.py': ('friend-handoff', 1),
             'tools/split_check.py': ('split-handoff', 2)}
    missing = 0
    for rel, (path, requirement) in HANDOFF.items():
        body = entry_body(trees[rel], 'main')
        guards = [n for stmt in body for n in executes(stmt) if call_is(n, 'local_regular')]
        imports = [n for stmt in body for n in executes(stmt) if imports_business(n)]
        need(guards and imports and guards[0].lineno < imports[0].lineno, f'{rel} validates input too late')
        if local_regular(ROOT, ROOT / path, missing=True) is None:
            before = snapshot()
            mode, rc = modes[rel]
            cp = run_child(mode, capture_output=True, text=True, encoding='utf-8', timeout=45)
            need(snapshot() == before and before['key_sha256'][KEY_FILES[0]] is not None,
                 f'{rel}: copy sentinel changed or L1 missing')
            traced = re.findall(r'^import time:\s*\d+\s*\|\s*\d+\s*\|\s*(\S+)\s*$', cp.stderr, re.M)
            need('test_isolation' in traced and not any(n.split('.')[0] in BUSINESS for n in traced),
                 f'{rel}: import trace missing guard or reached business code')
            need(cp.returncode == rc and '输入缺失，未运行' in cp.stdout and path in cp.stdout,
                 f'{rel}: expected missing-input exit {rc}, got {cp.returncode}')
            print(f'  {rel} exit={rc}: 输入缺失，未运行：{path}（{requirement}）')
            missing += 1
        else:
            print(f'  INPUT PRESENT {rel}: {path}（未执行原用例）')
    return f'{missing} 个交接入口按声明报告输入缺失、未运行（夹具未提供，不在门禁路径上）'


def online_authorization_probe(trees):
    from test_live_probe import LIVE_REQUIRED
    for rel, mode in (('tools/_g6b_probe.py', 'g6b-unapproved'),
                      ('tools/_probe_daily_r14.py', 'r14-unapproved')):
        body = entry_body(trees[rel], 'main')
        authorization = [n for stmt in body for n in executes(stmt) if call_is(n, 'parse_live_probe')]
        imports = [n for stmt in body for n in executes(stmt) if imports_business(n)]
        guard = early_guard(body)
        need(guard and len(authorization) == 1 and imports
             and guard.lineno < authorization[0].lineno < imports[0].lineno,
             f'{rel}: guard and live authorization must precede gfserver import')
        command = child_command(ROOT, mode)
        need(command[1:] == ['-B', '-X', 'utf8', '-I', '-X', 'importtime', str(ROOT / rel)],
             f'{rel}: unauthorized probe must have no script arguments')
        cp = run_child(mode, capture_output=True, text=True, encoding='utf-8', timeout=45)
        traced = re.findall(r'^import time:\s*\d+\s*\|\s*\d+\s*\|\s*(\S+)\s*$', cp.stderr, re.M)
        need('test_isolation' in traced and not any(n.split('.')[0] in BUSINESS for n in traced),
             f'{rel}: missing guard trace or reached business code')
        need(cp.returncode == 2 and cp.stdout.splitlines() == [LIVE_REQUIRED],
             f'{rel}: expected explicit no-live refusal (exit 2), got {cp.returncode}')
        print(f'  {rel} exit={cp.returncode}: {LIVE_REQUIRED}')
    return '2 historical HTTP probes refused without --live before any business import; no network use'


def lupa_probe():
    try:
        import lupa
        from lupa.lua53 import LuaRuntime
        version = LuaRuntime().eval('_VERSION')
        need(version == 'Lua 5.3', f'unexpected runtime: {version}')
        print(f'  lupa.lua53 import OK ({lupa.__version__}; {version}); runtime probe only')
    except Exception as exc:
        raise AssertionError(f'lupa.lua53 unavailable: {exc}') from exc


def process_calls(tree):
    names = {}
    methods = {'run', 'Popen', 'check_call', 'check_output', 'call', 'getoutput', 'getstatusoutput'}
    os_methods = {'system', 'popen', 'spawnl', 'spawnle', 'spawnlp', 'spawnlpe', 'spawnv', 'spawnve',
                  'spawnvp', 'spawnvpe', 'execv', 'execve', 'execvp', 'execvpe', 'posix_spawn', 'posix_spawnp'}
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            names.update({a.asname or a.name: a.name for a in n.names if a.name in ('subprocess', 'os')})
        if isinstance(n, ast.ImportFrom) and n.module in ('subprocess', 'os'):
            names.update({a.asname or a.name: f'{n.module}.{a.name}' for a in n.names})
            need(not any(a.name == '*' for a in n.names), 'star import obscures process inventory')
    allowed = {'subprocess.' + m for m in methods} | {'os.' + m for m in os_methods}
    changed = True
    while changed:
        changed = False
        for n in ast.walk(tree):
            if isinstance(n, ast.Assign):
                value = ast.unparse(n.value)
                base, dot, name = value.partition('.')
                resolved = names.get(base, base) + dot + name
                for target in n.targets:
                    if isinstance(target, ast.Name) and resolved in allowed | {'subprocess', 'os'} and target.id not in names:
                        names[target.id] = resolved
                        changed = True
    for n in ast.walk(tree):
        if isinstance(n, ast.Call):
            base, dot, name = ast.unparse(n.func).partition('.')
            if names.get(base, base) + dot + name in allowed:
                yield n


def git_calls(trees):
    git = {
        'tools/verify_historical_contracts.py': (
            "['git', '--git-dir', git_dir, '--no-pager', 'show', '--no-ext-diff', '--no-textconv', BASE + ':' + path]",
            '只读对象库：固定 BASE:脚本、SHA256 校验；不读索引/工作树'),
        'tools/make_test_isolation.py': (
            "['git', '-C', str(root), 'ls-files', '-z', '-c', '-o', '--exclude-standard']",
            '依赖工作树或索引：仅复制工具通过 -C 显式指定来源根'),
        'tools/test_isolation_probes.py': (
            "['git', 'rev-parse', '--show-toplevel']",
            '依赖工作树定位：cwd=root，显式净化 Git 子进程环境；ceiling 阻止发现宿主'),
    }
    non_git = {
        'tools/test_copy_runtime.py': 'child_command(root, mode, l1)',
        'tools/test_isolation_lua.py': '[str(PANDOC), *args]',
        'tools/verify_resource_manifest.py': "[sys.executable, '-X', 'utf8', '-I', str(path), '--help']",
    }
    found = set()
    for rel, tree in sorted(trees.items()):
        for n in process_calls(tree):
            argv = n.args[0] if n.args else next((k.value for k in n.keywords if k.arg == 'args'), None)
            command = ast.unparse(argv) if argv else ''
            if rel in git and command == git[rel][0]:
                need(rel not in found, f'duplicate Git process {rel}:{n.lineno}')
                options = {k.arg: ast.unparse(k.value) for k in n.keywords}
                expected_env = 'child_env(root)' if rel == 'tools/test_isolation_probes.py' else 'env'
                need(options.get('cwd') == 'root' and options.get('env') == expected_env
                     and options.get('shell') == 'False', f'unchecked Git cwd/env: {rel}:{n.lineno}')
                found.add(rel)
                print(f'  git {rel}:{n.lineno} {git[rel][1]}')
            elif command != non_git.get(rel):
                raise AssertionError(f'unclassified process command {rel}:{n.lineno}')
    need(found == git.keys(), 'Git call inventory changed')
    return '3 classified Git calls; other launches matched by exact argv form'


def main():
    if sys.argv[1:] != ['--selftest']:
        raise SystemExit('usage: verify_test_isolation.py --selftest')
    try:
        require_isolated_root()
    except IsolationError as exc:
        print(f'FAIL a copy: {exc}')
        return 1
    sources = trees = None

    def scan_all():
        nonlocal sources, trees
        sources, trees = closure()
        return scan(sources)

    failures = 0
    checks = (('a copy', marker_check), ('a failed copy', source_copy_cleanup_control),
              ('b scan', scan_all), ('c guard', guard_control),
              ('d entry', lambda: entry_wiring(trees)), ('d handoff', lambda: handoff_probe(trees)),
              ('d online authorization', lambda: online_authorization_probe(trees)),
              ('d host resources', lambda: host_resource_boundary(*resource_boundary_inputs(sources, trees))),
              ('d registry controls', lambda: resource_registry_controls(*resource_boundary_inputs(sources, trees))),
              ('d host byte sentinel', full_snapshot_probe),
              ('d resource dependency', resource_dependency_probe),
              ('e paths', lambda: path_probe(trees)), ('e fixtures', fixture_controls),
              ('e observer', lambda: fixture_observer_probe(trees)),
              ('f child', child_probe), ('f lupa', lupa_probe), ('f peer Lua', peer_lua_probe),
              ('g git', lambda: git_calls(trees)))
    for label, fn in checks:
        try:
            detail = fn()
        except Exception as exc:
            print(f'FAIL {label}: {exc}')
            failures += 1
        else:
            print(f'PASS {label}' + (f': {detail}' if detail else ''))
    print('SCOPE build chain runs in source repo, read-only on server/, guarded by outer sentinel')
    if not failures:
        print('ISOLATION_OK copy guard scan child')
    return int(bool(failures))


if __name__ == '__main__':
    sys.exit(main())
