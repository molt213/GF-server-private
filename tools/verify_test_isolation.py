"""Isolation gate. Run --synthetic-only before review; --selftest also imports the
real startup chain under the guard, using only disposable player/battle data.
"""
import ast
import io
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import runpy
from contextlib import contextmanager
from unittest.mock import patch
import tempfile
from contextlib import redirect_stdout

ROOT = Path(__file__).absolute().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from test_isolation import IsolationError, _clean, _components, isolated_test


class ProbeExit(Exception):
    pass


def require(ok, reason):
    if not ok:
        raise AssertionError(reason)


def syntax(rel):
    return ast.parse((ROOT / rel).read_text(encoding="utf-8"), filename=rel)


def fn(tree, name):
    found = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == name]
    require(len(found) == 1, "missing or duplicate entry: " + name)
    return found[0]


def calls(node, name):
    return [n for n in ast.walk(node) if isinstance(n, ast.Call) and (
        getattr(n.func, "id", None) == name or getattr(n.func, "attr", None) == name)]


def within_scope(entry, predicate):
    scopes = [n for n in ast.walk(entry) if isinstance(n, ast.With) and any(
        isinstance(item.context_expr, ast.Call) and getattr(item.context_expr.func, "id", None) == "isolated_test"
        for item in n.items)]
    all_matches = {n for n in ast.walk(entry) if predicate(n)}
    require(len(scopes) == 1 and all_matches and all_matches == {
        n for stmt in scopes[0].body for n in ast.walk(stmt) if predicate(n)},
        "entry not guarded at every business boundary")


def entry_wiring():
    reg = syntax("tools/regression_check.py")
    hist = syntax("tools/verify_historical_contracts.py")
    chess = syntax("server/chess_gateway.py")
    battle = syntax("server/handlers_impl/battle.py")
    isolation = syntax("tools/test_isolation.py")
    resource = syntax("tools/verify_resource_manifest.py")
    require(calls(fn(resource, "load_gfserver_module"), "active_scope"), "unguarded build verifier import")
    registrations = [n.value for n in resource.body if isinstance(n, ast.Assign)
                     and any(getattr(t, 'id', None) == 'CHECKS' for t in n.targets)]
    require(len(registrations) == 1 and {n.args[0].id for n in calls(registrations[0], '_isolated_audio_check')} == {
        'check_audio_dat_concurrent_requests', 'check_audio_dat_dedup_alias_fallback', 'check_audio_dat_missing_index_404'},
        'registered build verifier checks are not isolated')
    loader = fn(resource, 'load_gfserver_module')
    require(isinstance(loader.body[2], ast.Expr) and calls(loader.body[2], 'active_scope')
            and loader.body[2].lineno < calls(loader, 'import_module')[0].lineno,
            'build verifier import not preceded by active guard')
    within_scope(fn(resource, "_isolated_audio_check"), lambda n: isinstance(n, ast.Call)
                 and getattr(n.func, "id", None) == "fn")
    for tree, target in ((reg, "_entry"), (hist, "main"), (chess, "main"), (isolation, "_child")):
        require(any(isinstance(n, ast.If) and "__main__" in ast.unparse(n.test) and calls(n, target)
                    for n in tree.body), "CLI does not dispatch guarded entry")
    def imports_handler(node):
        return isinstance(node, ast.Import) and any(x.name == "handlers" for x in node.names)

    within_scope(fn(reg, "_entry"), imports_handler)
    require(sum(imports_handler(n) for n in ast.walk(reg)) == 1, "regression has another handlers import")
    historical = fn(hist, "main")
    within_scope(historical, lambda n: isinstance(n, ast.Call) and getattr(n.func, "attr", None) == "run_path")
    require(len(calls(historical, "run_path")) == 3 and calls(fn(hist, "checked_source"), "git_show"),
            "historical scripts or git reader not fully registered")
    chess_main = fn(chess, "main")
    offline = [n for n in chess_main.body if isinstance(n, ast.If)
               and ast.unparse(n.test) == 'args.selftest is not None']
    require(len(offline) == 1, 'missing offline CLI branch')
    for name in ('_bind_runtime', '_run_offline_selftest'):
        within_scope(offline[0], lambda n: isinstance(n, ast.Call) and getattr(n.func, 'id', None) == name)
    require(not calls(offline[0], 'selftest_live'), 'offline branch contacts an existing gateway')
    require(all(not calls(stmt, "_bind_runtime") or (isinstance(stmt, ast.If)
                and ast.unparse(stmt.test) == "__name__ != '__main__'")
                for stmt in chess.body if not isinstance(stmt, ast.FunctionDef)),
            "chess standalone binds business state before parsing --selftest")
    for module in ('test_isolation_probes', 'test_isolation_lua'):
        within_scope(fn(isolation, '_child'), lambda n: isinstance(n, ast.ImportFrom) and n.module == module)
    for node in (reg, hist, chess):
        require(not calls(node, "Popen") and not calls(node, "check_output") and not calls(node, "system"),
                "unrouted process launch")
    require(sorted(n.args[0].value for n in calls(reg, "python")) == ["attendance", "lua", "monthcard"],
            "child registration not fully isolated")
    require(not any(isinstance(n, ast.Import) and any(x.name == "subprocess" for x in n.names)
                    for n in ast.walk(reg)), "regression has a direct subprocess import")
    require(calls(fn(resource, 'check_isolated_server_import').body[0], 'active_scope'),
            'build smoke bypasses active guard')
    for name in ("_load_battle_state", "_clear_stale_resume_on_startup"):
        require(any(isinstance(n, ast.Expr) and calls(n, name) for n in battle.body), "missing startup invocation")


def source_entries():
    """Exercise real CLI dispatch with guarded tripwires, not historical programs."""
    from test_isolation import active_scope
    seen = []

    @contextmanager
    def witness(root, **kwargs):
        require(Path(root) == ROOT, 'entry selected the wrong repository')
        seed = dict(kwargs.pop('seed', {}) or {})
        seed['mission_act_info'] = {'mission_id': '90'}
        env = dict(kwargs.pop('env', {}) or {}, GF_RESUME='0')
        with isolated_test(root, seed=seed, env=env, **kwargs) as scope:
            seen.append(scope.work)
            yield scope
            if 'handlers' in sys.modules:
                require('battle: abort mission 0' in scope.l1.with_name('l1.changes.log').read_text(encoding='utf-8'),
                        'entry did not reach real first-import startup cleanup')

    def cli(rel, *args):
        before = sys.path[:]
        try:
            with patch.object(sys, 'argv', [rel, *args]), redirect_stdout(io.StringIO()) as out:
                try:
                    runpy.run_path(str(ROOT / rel), run_name='__main__')
                except SystemExit as exc:
                    require(exc.code == 0, 'guarded entry failed: ' + rel + '\n' + out.getvalue()[-900:])
                return out.getvalue()
        finally:
            sys.path[:] = before

    reg = syntax('tools/regression_check.py')
    registrations = next(n.value for n in reg.body if isinstance(n, ast.Assign)
                         and any(getattr(t, 'id', None) == 'CHECKS' for t in n.targets))
    names = {n.elts[1].id: n.elts[0].value for n in registrations.elts
             if isinstance(n, ast.Tuple) and isinstance(n.elts[1], ast.Name)}
    # Use the original registered cases so both production child launchers and
    # exact fixture assertions are exercised through the CLI, not a duplicate.
    targets = ('t_v023_attendance_next_day_and_prize', 't_v023_month_card_settle_and_autotime')
    with patch('test_isolation.isolated_test', witness):
        for target in targets:
            out = cli('tools/regression_check.py', '--case', names[target])
            require('1 通过 / 0 失败 / 共 1' in out, 'registered timezone regression did not actually run')
        chess = cli('server/chess_gateway.py', '--selftest')
        require('模拟局通过' in chess, 'offline chess CLI did not run its actual game')
        resource = cli('tools/verify_resource_manifest.py', '--isolation-smoke')
        require('RESOURCE_ISOLATION_OK' in resource.splitlines(), 'build verifier smoke did not exercise its import')

        import verify_historical_contracts as historical
        paths = []
        def historical_probe(path):
            scope = active_scope()
            require(Path(path).is_relative_to(scope.work), 'history run_path escaped scope')
            name = Path(path).name
            paths.append(name)
            if name == 'regression_check.py':
                import handlers
                require(handlers.HANDLERS, 'historical first import lacked full registration')
                def check(name, case):
                    require(callable(case) and active_scope() is scope, 'history check outside fixture')
                    case()
                return {name: lambda: True for name in historical.CASES} | {
                    'check': check, 'PASSED': [], 'FAILED': []}
            if name == 'gs4_check.py':
                raise SystemExit(0)
            return {'results': [True]}
        with patch.object(historical, 'isolated_test', witness), \
                patch.object(historical, 'checked_source', side_effect=lambda *args: 'synthetic source'), \
                patch.object(runpy, 'run_path', side_effect=historical_probe), redirect_stdout(io.StringIO()):
            require(historical.main() == 0, 'historical entry failed to dispatch all scripts')
        require(paths == ['regression_check.py', 'gs4_check.py', 's4_combine_dryrun.py'], 'history dispatch changed')
    require(len(seen) == 5 and all(not path.exists() for path in seen), 'entry uses no scope or leaked it')


def startup():
    seed = {"mission_act_info": {"mission_id": "90"}, "user_info": {"id": "42"}}
    battle = {"last_result": {"mission_id": 91, "kind": "win"}}
    with isolated_test(ROOT, seed=seed, battle=battle, env={"GF_RESUME": "0"}) as scope:
        with redirect_stdout(io.StringIO()):
            import handlers
            import state
            from handlers_impl import battle as battle_mod, common, explore
            import gfserver
            import chess_gateway
            import event_control
        event_path = Path(event_control.STATE_FILE)
        require(event_path == scope.work / 'runtime/data/events_state.json', 'event state path escaped')
        require(event_control.load_state()['battlepass'] == 'default', 'event state defaults failed')
        mtime = event_path.stat().st_mtime_ns
        event_path.write_text('{"battlepass":"off"}', encoding='utf-8')
        os.utime(event_path, ns=(mtime + 2_000_000_000, mtime + 2_000_000_000))
        require(event_control.load_state()['battlepass'] == 'off', 'event state fixture/cache failed')
        require(len(handlers.HANDLERS) >= 518, "route registration incomplete")
        require(battle_mod._BATTLE["last_result"]["mission_id"] == 91, "startup did not load fixture battle")
        require(state.load()["mission_act_info"] is None, "first import did not clear stale resume")
        require("battle: abort mission 0" in state.L1_LOG.read_text(encoding="utf-8"), "startup log missing")
        require(not state.L1_TMP.exists(), "startup atomic replacement did not consume tmp")
        require(all(Path(p) == scope.l1 for p in
                    (state.L1_FILE, handlers.L1_FILE, common.L1_FILE, gfserver.L1_FILE, chess_gateway.L1_FILE)),
                "L1 alias not isolated")
        require(Path(explore.MAIL_FILE) == common._MAIL_PATH and handlers._BATTLE_STATE_PATH == battle_mod._BATTLE_STATE_PATH,
                "copied aliases disagree")
        require(all(Path(p).is_relative_to(scope.work) for p in (explore.MAIL_FILE, common._MAIL_TMP,
                    battle_mod._BATTLE_STATE_PATH, gfserver.ANDROID_KEYS_FILE, gfserver.DEDUP_ALIAS_FILE,
                    gfserver.REQUEST_LOG, chess_gateway.LOG_FILE)), "mutable path escaped")
        require(common.l1()["user_info"]["id"] == "42" and chess_gateway.l1_player()["user_info"]["id"] == "42",
                "cache did not read isolated fixture")
        Path(common.MAIL_FILE).write_text('[{"id":"synthetic"}]', encoding="utf-8")
        require(common.mails_content() == [{"id": "synthetic"}], "mail cache did not read isolated fixture")
        common._save_mails()
        Path(gfserver.ANDROID_KEYS_FILE).write_text('["longer","a"]', encoding="utf-8")
        Path(gfserver.DEDUP_ALIAS_FILE).write_text('{"a":"b"}', encoding="utf-8")
        gfserver.load_content_keys()
        gfserver.load_dedup_alias()
        require(gfserver._CONTENT_KEYS == ["longer", "a"] and gfserver._DEDUP_ALIAS == {"a": "b"},
                "resource keys or dedup aliases did not read isolated fixture")
    require(not scope.work.exists(), "startup cleanup leaked")


def synthetic_child(scope, *, fail=False):
    import state
    require(scope.l1.read_text(encoding="utf-8") == '{"child":7}', "wrong child fixture")
    require(Path(tempfile.gettempdir()) == scope.work, "child temp escaped")
    require(all(Path(os.environ[key]) == scope.work for key in ("TMP", "TEMP", "TMPDIR")), "child env escaped")
    state.L1_TMP.write_text('{"child":8}', encoding="utf-8")
    state.L1_TMP.replace(state.L1_FILE)
    state.L1_LOG.write_text("synthetic child", encoding="utf-8")
    if fail:
        # Deliberately swallowed application-level failure must still make the
        # process nonzero, including after reverting the process-local paths.
        try:
            (scope.root / "server/content/player/l1.json").read_bytes()
        except IsolationError:
            return
        raise AssertionError("child allowed synthetic out-of-bound read")
    print("SYNTHETIC_CHILD_OK")


def prep(root):
    (root / ".tmp").mkdir(parents=True)
    (root / "server").mkdir()
    # This fixture is not a repository business module.
    (root / "server/state.py").write_text("FIXTURE = True\n", encoding="utf-8")
    for rel in ("content/player/l1.json", "content/player/l1.json.tmp", "content/player/l1.changes.log",
                "content/player/mail.json", "content/player/mail.json.tmp", "data/battle_state.json",
                "data/android_keys.json", "data/cdn/android_dedup.json", "logs/chess_gateway.log"):
        path = root / "server" / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("synthetic forbidden", encoding="utf-8")


def negatives(root):
    aliases = []
    target = root / "server/content/player/l1.json"
    hardlink = root / "outside-player-name.json"
    os.link(target, hardlink)
    aliases.append(hardlink)
    redirected = root / 'redirected'
    try:
        if os.name == 'nt':
            import _winapi
            _winapi.CreateJunction(str(target.parent), str(redirected))
        else:
            redirected.symlink_to(target.parent, target_is_directory=True)
        require(stat.S_ISLNK(redirected.lstat().st_mode)
                or getattr(redirected.lstat(), 'st_file_attributes', 0) & 1024, 'missing reparse fixture')
        denied_paths(root, aliases, redirected)
    finally:
        if os.path.lexists(redirected):
            if os.name == 'nt':
                redirected.rmdir()
            else:
                redirected.unlink()
        require(hardlink.lstat().st_nlink == 2, 'unexpected synthetic hardlink')
        hardlink.unlink()


def denied_paths(root, aliases, redirected):
    target = root / 'server/content/player/l1.json'
    sibling = root / ".tmp/sibling.json"
    sibling.write_text("synthetic sibling", encoding="utf-8")
    try:
        try:
            with isolated_test(root) as scope:
                local = scope.work / "local"
                local.write_text("synthetic write", encoding="utf-8")
                pri = root / "server"
                ops = [target.read_bytes, target.stat, lambda: target.write_text("blocked"),
                       lambda: os.open(b"synthetic", os.O_RDONLY, dir_fd=9999),
                       lambda: os.replace(local, target), sibling.read_bytes,
                       lambda: sibling.write_text("blocked"),
                       (pri / "content/player/mail.json").read_bytes,
                       (pri / "content/player/mail.json.tmp").read_bytes,
                       (pri / "content/player/l1.json.tmp").read_bytes,
                       (pri / "content/player/l1.changes.log").read_bytes,
                       (pri / "data/battle_state.json").read_bytes,
                       (pri / "data/cdn/android_dedup.json").read_bytes,
                       (pri / "data/android_keys.json").read_bytes,
                       (pri / "logs/chess_gateway.log").read_bytes,
                       (redirected / 'l1.json').read_bytes,
                       lambda: subprocess.run([sys.executable, '-B', '-I', '-c', 'pass'],
                                              cwd=scope.work, shell=False)]
                ops += [p.read_bytes for p in aliases]
                for op in ops:
                    try:
                        op()
                    except IsolationError:
                        continue
                    raise AssertionError("negative case was not blocked")
                require(len(scope.denials) == len(ops), "audit missed a denial")
        except IsolationError as exc:
            require("prohibited operation(s)" in str(exc), "caught denials did not fail closed")
        else:
            raise AssertionError("scope accepted caught denials")
        require(not scope.work.exists(), "negative cleanup leaked")
    finally:
        require(sibling.read_text(encoding='utf-8') == 'synthetic sibling', 'denied sibling write took effect')


def synthetic():
    scratch = ROOT / ".tmp"
    _components(scratch, lambda: require(False, "scratch alias"))
    require(stat.S_ISDIR(scratch.lstat().st_mode), "scratch missing")
    work = Path(tempfile.mkdtemp(dir=scratch, prefix="gf_isolation_verify_"))
    try:
        a, b = work / "a", work / "b"
        prep(a)
        prep(b)
        with isolated_test(b) as scope:
            folder = scope.work / "child_fixture"
            folder.mkdir()
            child = folder / "l1.json"
            child.write_text('{"child":7}', encoding="utf-8")
            cp = scope.python("synthetic", l1=child, capture_output=True, text=True, encoding="utf-8", timeout=30)
            require(cp.returncode == 0 and cp.stdout.splitlines() == ["SYNTHETIC_CHILD_OK"],
                    "isolated child failed: " + cp.stderr[-1200:])
            require(json.loads(child.read_text(encoding="utf-8")) == {"child": 8}, "child did not write fixture")
            require(not list(folder.glob("gf_isolation_*")), "child scope leaked")
            child.write_text('{"child":7}', encoding="utf-8")
            cp = scope.python("synthetic-fail", l1=child, capture_output=True, text=True,
                              encoding="utf-8", timeout=30)
            require(cp.returncode != 0 and "1 prohibited operation(s)" in cp.stderr and not cp.stdout,
                    "swallowed child denial did not force a nonzero exit")
            require(not list(folder.glob("gf_isolation_*")), "failed child scope leaked")
            cp = scope.python('synthetic-lua', capture_output=True, text=True, encoding='utf-8', timeout=120)
            require(cp.returncode == 0 and cp.stdout.splitlines() == ['ISOLUA_NEGATIVE_OK'],
                    f'synthetic Lua prelude failed rc={cp.returncode}: {cp.stdout[-350:]!r} {cp.stderr[-1200:]}')
        before = os.getcwd(), tempfile.tempdir, os.environ.get("TMP"), sys.path[:]
        try:
            with isolated_test(b) as scope:
                raise ProbeExit()
        except ProbeExit:
            require(not scope.work.exists(), "exception cleanup leaked")
        require(before == (os.getcwd(), tempfile.tempdir, os.environ.get("TMP"), sys.path[:]), "scope leaked process state")
        negatives(a)
        with isolated_test(a):
            try:
                with isolated_test(b):
                    raise AssertionError("nested isolation was unexpectedly accepted")
            except IsolationError as exc:
                require("already loaded or scope already active" in str(exc), "wrong nested-entry failure")
        require(not any(m in sys.modules for m in ("state", "handlers", "handlers_impl", "gfserver", "chess_gateway")),
                "business/probe module leaked")
    finally:
        _clean(work)
    require(not work.exists(), "synthetic tree leaked")


def main():
    if sys.argv[1:] not in (["--selftest"], ["--synthetic-only"]):
        raise SystemExit("usage: verify_test_isolation.py --selftest | --synthetic-only")
    entry_wiring()
    synthetic()
    if sys.argv[1] == "--synthetic-only":
        print("SYNTHETIC_OK child exception aliases denied; startup not run")
        return
    startup()
    source_entries()
    with isolated_test(ROOT) as scope:
        cp = scope.python('lua', capture_output=True, text=True, encoding='utf-8', timeout=120)
        require(cp.returncode == 0 and 'LUA_TEST_OK 10 cases' in cp.stdout.splitlines(),
                'regression Lua child failed: ' + cp.stderr[-1200:])
        cp = scope.python('lua-suite', capture_output=True, text=True, encoding='utf-8', timeout=180)
        require(cp.returncode == 0, 'isolated Lua suite failed: ' + cp.stderr[-1500:])
        from test_isolation_lua import CASES
        require(all(cp.stdout.splitlines().count(summary) == 1 for _, summary in CASES.values()),
                'isolated Lua behavioral checks did not all pass')
    print('Lua fixture layer constrained; not a kernel sandbox. Production sentinels are checked externally.')
    print("ISOLATION_OK startup child exception aliases denied")


if __name__ == "__main__":
    main()
