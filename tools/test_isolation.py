"""Fail-closed paths for trusted repository tests; not a native-code sandbox."""
import importlib
import importlib.machinery
import json
import os
from pathlib import Path
import re
import runpy
import shutil
import stat
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from unittest.mock import patch

ROOT = Path(__file__).absolute().parents[1]
_MODULES = {"state", "handlers", "handlers_impl", "gfserver", "chess_gateway",
            "mall_admin_store", "event_control"}
_PRIVATE_DIRS = ("logs", "backup", "saves", "data/backup_uploads")
_PRIVATE_FILES = frozenset((
    "data/battle_state.json", "data/career_claim_ledger.json",
    "data/quest_claim_ledger.json", "data/quest_claim_ledger.tmp",
    "data/daily_quest_state.json", "data/friend_state.json", "data/friends.json",
    "data/outfit_rate.json", "data/events_state.json", "data/android_keys.json",
    "data/cdn/android_dedup.json", "data/cdn/android_dedup.plan.json",
    "data/cdn/android_dedup.progress.json",
))
_WRITE = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND
_RAW_STAT, _RAW_LSTAT, _RAW_OPEN = os.stat, os.lstat, os.open
_RAW_ACCESS, _RAW_FSTAT = os.access, os.fstat
_RAW_REALPATH, _RAW_READLINK = os.path.realpath, os.readlink
_SOURCE_READ = importlib.machinery.SourceFileLoader.get_data
_BYTECODE_READ = importlib.machinery.SourcelessFileLoader.get_data
_active = None
_installed = False


class IsolationError(AssertionError):
    pass


def _invalid(reason):
    raise IsolationError("test isolation: " + reason)


def _key(path):
    return os.path.normcase(os.path.normpath(os.fsdecode(path)))


def _inside(path, root):
    return path == root or path.startswith(root + os.sep)


def _linked(info):
    return (stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 1024
            or (stat.S_ISREG(info.st_mode) and info.st_nlink != 1))


def _components(path, fail):
    """Check names without following links or probing a reparse point's target."""
    p = Path(path)
    for part in (*reversed(p.parents), p):
        try:
            info = _RAW_LSTAT(part)
        except (FileNotFoundError, NotADirectoryError):
            return
        if _linked(info):
            fail()


def _is_private(rel):
    if rel.startswith("content/player/"):
        return rel != "content/player/products.json"  # read-only shop fixture
    return (rel == "content/player"
            or any(rel == d or rel.startswith(d + "/") for d in _PRIVATE_DIRS)
            or rel in _PRIVATE_FILES or (rel.endswith(".tmp") and rel[:-4] in _PRIVATE_FILES))


def _is_business(name):
    return name.partition(".")[0] in _MODULES or name.startswith("server.")


def _temp_env(env, path):
    env.update(TEMP=str(path), TMP=str(path), TMPDIR=str(path),
               JAVA_TOOL_OPTIONS=f'"-Djava.io.tmpdir={path}"')


class Scope:
    def __init__(self, root, work, boundary):
        self.root, self.work = root, work
        self.server = _key(root / "server")
        self.root_logs = _key(root / "logs")
        self.scratch = _key(root / ".tmp")
        self.readonly_fixture = _key(root / ".tmp/dev_l1_20261215.json")
        self.boundary = _key(boundary)
        self.denials = []
        self.command = None

    def deny(self, event):
        self.denials.append(event)
        _invalid("denied " + event)

    def fd_path(self, fd, event):
        # shutil.rmtree on Linux walks with directory descriptors. Windows
        # uses paths; opaque descriptors are never authorized on that platform.
        if sys.platform.startswith("linux") and fd not in (0, 1, 2):
            try:
                name = _RAW_READLINK(f"/proc/self/fd/{fd}")
                if _inside(_key(name), self.boundary):
                    return name
            except OSError:
                pass
        self.deny(event)

    def check(self, path, event, *, write=False, dir_fd=None):
        if isinstance(path, int):
            if event == "open":
                try:
                    if stat.S_ISFIFO(_RAW_FSTAT(path).st_mode):
                        return  # subprocess capture pipe, not an inherited file
                except OSError:
                    self.deny(event)
            path = self.fd_path(path, event)
        name = os.fsdecode(path)
        if dir_fd is not None and not os.path.isabs(name):
            name = os.path.join(self.fd_path(dir_fd, event), name)
        if os.name == "nt":
            drive, rest = os.path.splitdrive(name)
            if (drive.startswith("\\") or (drive and not rest.startswith(("/", "\\")))
                    or ":" in rest or any(
                        p not in ("", ".", "..") and
                        (p.endswith((" ", ".")) or "~" in p or re.fullmatch(
                            r"(?i:con|prn|aux|nul|com[1-9¹²³]|lpt[1-9¹²³])", p.split(".")[0]))
                        for p in re.split(r"[/\\]", rest))):
                self.deny(event)
        # Reject traversal before normalization could erase a linked component.
        if ".." in Path(name).parts:
            self.deny(event)
        full = _key(os.path.abspath(name))
        if not _inside(full, self.boundary) and (write or (
                _inside(full, self.scratch) and full != self.readonly_fixture)):
            self.deny(event)
        if _inside(full, self.server) and _is_private(os.path.relpath(full, self.server).replace(os.sep, "/")):
            self.deny(event)
        if _inside(full, self.root_logs):
            self.deny(event)
        _components(full, lambda: self.deny(event))

    def runtime_path(self, path):
        rel = os.path.relpath(path, self.root / "server")
        if rel == ".." or rel.startswith(".." + os.sep):
            _invalid("unexpected runtime path")
        canonical = rel.replace(os.sep, '/')
        target = {'content/player/l1.json': self.l1, 'content/player': self.l1.parent}.get(
            canonical, self.work / 'runtime' / rel)
        return str(target) if isinstance(path, str) else target

    def start(self, seed, l1, battle):
        for rel in ("content/player", "logs", "data/cdn", "backup", "saves", "data/backup_uploads"):
            (self.work / "runtime" / rel).mkdir(parents=True, exist_ok=True)
        local = Path(l1) if l1 else self.work / "runtime/content/player/l1.json"
        if not l1:
            local.write_text(json.dumps(seed), encoding="utf-8")
        else:
            self.check(local, "child fixture", write=True)
            if not local.is_file():
                _invalid("missing child fixture")
        (self.work / "runtime/data/events_state.json").write_text('{}', encoding="utf-8")
        if battle is not None:
            (self.work / "runtime/data/battle_state.json").write_text(json.dumps(battle), encoding="utf-8")
        self.l1 = local
        state = importlib.import_module("state")
        state.L1_FILE = local
        state.L1_TMP = local.with_name("l1.json.tmp")
        state.L1_LOG = local.with_name("l1.changes.log")
        state._runtime_path = self.runtime_path

    def launch(self, command, runner, **kwargs):
        if self.command is not None or kwargs.get("shell", False) or kwargs.get("executable"):
            self.deny("subprocess launch")
        self.command = tuple(map(os.fspath, command))
        try:
            return runner(command, **kwargs)
        finally:
            self.command = None

    def python(self, mode, *, l1=None, env=None, **kwargs):
        if mode not in ("attendance", "monthcard", "lua", "lua-suite", "synthetic-lua", "synthetic", "synthetic-fail"):
            _invalid("unknown child mode")
        if l1:
            l1 = Path(l1)
            self.check(l1, "child fixture", write=True)
            child_root = l1.parent
        else:
            child_root = Path(tempfile.mkdtemp(dir=self.work, prefix="child_"))
        env = dict(os.environ if env is None else env)
        _temp_env(env, child_root)
        command = [sys.executable, "-B", "-X", "utf8", "-I", __file__, "--child",
                   str(self.root), str(child_root), str(l1 or ""), mode]
        return self.launch(command, subprocess.run, cwd=child_root, env=env, **kwargs)

    def git_show(self, revision):
        if not re.fullmatch(r"[0-9a-f]{40}:tools/[a-zA-Z0-9_/]+\.py", revision):
            _invalid("unexpected git show revision")
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env["GIT_OPTIONAL_LOCKS"] = "0"
        return self.launch(["git", "--no-pager", "show", "--no-ext-diff", "--no-textconv", revision],
                           subprocess.check_output, cwd=self.root, shell=False, env=env)


def active_scope():
    if _active is None:
        _invalid("entry requires an active isolation scope")
    return _active


def _audit(event, args):
    global _installed
    if event == "gf.test_isolation.install":
        _installed = True
    scope = _active
    if scope is None:
        return
    if event == "open":
        path, _, flags = args
        scope.check(path, event, write=bool(flags & _WRITE))
    elif event == "os.rename":
        for path, fd in zip(args[:2], args[2:]):
            scope.check(path, event, write=True, dir_fd=None if fd == -1 else fd)
    elif event in ("os.remove", "os.rmdir", "os.mkdir", "os.chmod", "os.chown", "os.utime"):
        fd = args[-1]
        scope.check(args[0], event, write=True, dir_fd=None if fd == -1 else fd)
    elif event in ("os.listdir", "os.scandir", "os.chdir", "os.fwalk", "os.truncate", "shutil.rmtree"):
        if args[0] is not None:
            scope.check(args[0], event, write=event in ("os.truncate", "shutil.rmtree"))
    elif event == "subprocess.Popen":
        argv = args[1]
        if os.name == "nt":
            allowed = scope.command is not None and argv == subprocess.list2cmdline(scope.command)
        else:
            allowed = isinstance(argv, (tuple, list)) and tuple(argv) == scope.command
        if not allowed:
            scope.deny(event)
    elif event in ("os.link", "os.symlink", "os.system", "os.exec", "os.posix_spawn", "os.spawn",
                   "os.startfile", "os.fork", "os.forkpty"):
        scope.deny(event)


def _stat(path, *args, **kwargs):
    active_scope().check(path, "stat", dir_fd=kwargs.get("dir_fd"))
    return _RAW_STAT(path, *args, **kwargs)


def _lstat(path, *args, **kwargs):
    active_scope().check(path, "lstat", dir_fd=kwargs.get("dir_fd"))
    return _RAW_LSTAT(path, *args, **kwargs)


def _access(path, *args, **kwargs):
    active_scope().check(path, "access", dir_fd=kwargs.get("dir_fd"))
    return _RAW_ACCESS(path, *args, **kwargs)


def _realpath(path, *args, **kwargs):
    active_scope().check(path, "realpath")
    return _RAW_REALPATH(path, *args, **kwargs)


def _readlink(path, *args, **kwargs):
    active_scope().check(path, "readlink", dir_fd=kwargs.get("dir_fd"))
    return _RAW_READLINK(path, *args, **kwargs)


def _open(path, flags, mode=0o777, *, dir_fd=None):
    if dir_fd is not None and not os.path.isabs(path):
        path = os.path.join(active_scope().fd_path(dir_fd, "open"), os.fsdecode(path))
    return _RAW_OPEN(path, flags, mode)


def _source_data(loader, path):
    active_scope().check(path, "source loader")
    if _is_business(loader.name) and os.fsdecode(path).endswith(".pyc"):
        raise FileNotFoundError  # read current source rather than a cached code object
    return _SOURCE_READ(loader, path)


def _bytecode_data(loader, path):
    active_scope().check(path, "bytecode loader")
    if _is_business(loader.name):
        active_scope().deny("sourceless business import")
    return _BYTECODE_READ(loader, path)


def _clean(path):
    fail = lambda: _invalid("cleanup refused linked path")
    _components(path, fail)
    for base, dirs, files in os.walk(path, followlinks=False):
        for name in dirs + files:
            if _linked(_RAW_LSTAT(os.path.join(base, name))):
                fail()
    shutil.rmtree(path)


@contextmanager
def isolated_test(root, *, seed=None, child_root=None, l1=None, battle=None, env=None):
    """Enter before business imports, and keep the guard until all checks exit."""
    global _active
    root = Path(root).absolute()
    source = _key(root / "server")
    if _active is not None or any(_is_business(name) or (
            getattr(mod, "__file__", None) and _inside(_key(mod.__file__), source))
            for name, mod in list(sys.modules.items())):
        _invalid("business module already loaded or scope already active")
    scratch = root / ".tmp"
    _components(scratch, lambda: _invalid("scratch alias"))
    if not stat.S_ISDIR(_RAW_LSTAT(scratch).st_mode):
        _invalid("scratch is not a directory")
    _components(root / "server/state.py", lambda: _invalid("state source alias"))
    if not stat.S_ISREG(_RAW_LSTAT(root / "server/state.py").st_mode):
        _invalid("state source is not a regular file")
    boundary = Path(child_root).absolute() if child_root is not None else scratch
    if child_root is not None:
        if not _inside(_key(boundary), _key(scratch)):
            _invalid("invalid child scratch")
        parts = Path(os.path.relpath(boundary, scratch)).parts
        if (len(parts) != 2 or not parts[0].startswith("gf_isolation_") or ".." in parts
                or (l1 and Path(l1) != boundary / "l1.json")):
            _invalid("child must use its parent's scratch and fixture")
    _components(boundary, lambda: _invalid("child scratch alias"))
    work = Path(tempfile.mkdtemp(dir=boundary, prefix="gf_isolation_"))
    scope = Scope(root, work, boundary if child_root is not None else work)
    old_path, old_cwd = sys.path[:], os.getcwd()
    old_modules = set(sys.modules)
    additions = dict(env or {})
    _temp_env(additions, work)
    # Existing path overrides belong to the host, not the fixture.
    additions.update(GF_FRIEND_STATE_FILE="", GF_CERT_DIR="", GF_CERT="", GF_KEY="")
    try:
        if not _installed:
            sys.addaudithook(_audit)
            sys.audit("gf.test_isolation.install")
            if not _installed:
                _invalid("audit hook unavailable")
        sys.path.insert(0, str(root / "server"))
        with patch.dict(os.environ, additions), patch.object(tempfile, "tempdir", str(work)), \
                patch.object(sys, "dont_write_bytecode", True), \
                patch.multiple(os, stat=_stat, lstat=_lstat, readlink=_readlink, open=_open, access=_access), \
                patch.object(os.path, "realpath", _realpath), \
                patch.object(importlib.machinery.SourceFileLoader, "get_data", _source_data), \
                patch.object(importlib.machinery.SourcelessFileLoader, "get_data", _bytecode_data):
            _active = scope
            try:
                os.chdir(work)
                scope.start({} if seed is None else seed, l1, battle)
                yield scope
            finally:
                _active = None
                if scope.denials:
                    _invalid(f"{len(scope.denials)} prohibited operation(s)")
    finally:
        os.chdir(old_cwd)
        sys.path[:] = old_path
        for name in set(sys.modules) - old_modules:
            mod = sys.modules[name]
            origin = getattr(mod, "__file__", None)
            if _is_business(name) or (origin and (_inside(_key(origin), scope.server)
                                                  or _inside(_key(origin), _key(work)))):
                del sys.modules[name]
        _clean(work)


def _child(args):
    root, boundary, fixture, mode = args
    if mode in ("synthetic", "synthetic-fail", "synthetic-lua"):
        if not _inside(_key(root), _key(ROOT / ".tmp")):
            _invalid("expected synthetic child root")
    elif Path(root) != ROOT:
        _invalid("unexpected child repository")
    with isolated_test(root, child_root=boundary, l1=fixture or None) as scope:
        if mode in ("attendance", "monthcard"):
            from test_isolation_probes import attendance, monthcard
            (attendance if mode == "attendance" else monthcard)(scope.l1)
        elif mode in ("lua", "lua-suite", "synthetic-lua"):
            from test_isolation_lua import run
            modes = {'lua': ('passbuy',), 'synthetic-lua': ('negative',),
                     'lua-suite': ('negative', 'passbuy', 'combat', 'audio')}
            run(scope, modes[mode])
        elif mode in ("synthetic", "synthetic-fail"):
            runpy.run_path(str(ROOT / "tools/verify_test_isolation.py"))["synthetic_child"](
                scope, fail=mode == "synthetic-fail")
        else:
            _invalid("unknown child mode")


if __name__ == "__main__":
    sys.modules["test_isolation"] = sys.modules[__name__]
    if len(sys.argv) != 6 or sys.argv[1] != "--child":
        raise SystemExit("test_isolation.py is an internal child entry")
    sys.path.insert(0, str(ROOT / "tools"))
    _child(sys.argv[2:])
