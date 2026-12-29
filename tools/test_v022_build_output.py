"""仓库根执行：python -I -B tools/test_v022_build_output.py

只加载固定的仓库内构建入口。除读取入口源码和创建、移除一个空的夹具根，
所有工程路径、文件内容和外部构建阶段都由内存替身提供。
"""

import argparse
import builtins
import hashlib
import io
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path, PurePath
from types import SimpleNamespace
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
BUILDER = ROOT / "tools" / "build_clean_apk.py"


class BuilderSourceLoader(SourceFileLoader):
    def get_data(self, path):
        if path != str(BUILDER):
            raise FileNotFoundError("夹具不读取字节码或其他文件")
        if BUILDER.resolve() != BUILDER:
            raise AssertionError("构建入口不是固定的仓库内源码路径")
        limit = 128 * 1024
        with BUILDER.open("rb") as source:
            data = source.read(limit + 1)
        if len(data) > limit:
            raise AssertionError("构建入口超过读取上限")
        return data

    def set_data(self, path, data, *args, **kwargs):
        # 标准加载器可尝试缓存；夹具永远不落盘。
        return None


def run_fixture(*, has_mimosa, has_old_apk, candidate_v022=False, has_candidate_apk=False):
    temp_root = ROOT / ".tmp"
    if temp_root.resolve(strict=True) != temp_root:
        raise AssertionError("夹具根不能重定向到其他目录")
    empty_root = Path(tempfile.mkdtemp(prefix="v022-build-output-", dir=temp_root))
    try:
        return run_cli(PurePath(empty_root), has_mimosa, has_old_apk,
                       candidate_v022=candidate_v022, has_candidate_apk=has_candidate_apk)
    finally:
        # 不做递归清理：意外写盘应该失败，而不是被隐藏。
        empty_root.rmdir()


def run_cli(root, has_mimosa, has_old_apk, *, candidate_v022=False, has_candidate_apk=False):
    entry = root / "tools" / "build_clean_apk.py"
    android = root / "android-server"
    py_src = android / "app" / "src" / "main" / "python"
    mimosa = py_src / ".mimosa"
    note = mimosa / "fixture-note.txt"
    apk = android / "app" / "build" / "outputs" / "apk" / "debug" / "app-debug.apk"
    legacy = root / ".tmp" / "relfix" / "app-debug.apk"
    candidate = root / ".tmp" / "v022-candidate" / "app-debug.apk"
    output = candidate if candidate_v022 else legacy
    python, gradle = root / "bin" / "python.exe", root / "bin" / "gradle.bat"
    # 旧固定路径仅作为内存别名，不访问对应驱动器。
    gradle_aliases = {r"C:\Users\molt\gradle-8.5\bin\gradle.bat",
                      r"D:\gradle-8.5\bin\gradle.bat"}
    # 合成 APK 当作已由替身阶段产出，无需读取任何真实 APK。
    files = {apk: b"synthetic candidate apk", gradle: b"not executable"}
    directories = {p for f in (entry, py_src / "_", apk, legacy, gradle, root / "server" / "_")
                   for p in f.parents if p == root or root in p.parents}
    if has_candidate_apk:
        directories.add(candidate.parent)
        files[candidate] = b"synthetic existing v022 output"
    if has_mimosa:
        directories.add(mimosa)
        files[note] = b"synthetic fixture data"
    if has_old_apk:
        files[legacy] = b"synthetic legacy apk"
    before_mimosa = (mimosa in directories, files.get(note))
    before_legacy = files.get(legacy)
    before_candidate = files.get(candidate)
    events = []

    def checked(value):
        path = PurePath(gradle if str(value) in gradle_aliases else value)
        if not path.is_absolute() or ".." in path.parts or (path != root and root not in path.parents):
            raise AssertionError("构建入口请求了未绑定的路径")
        return path

    class MemoryPath(type(PurePath())):
        def resolve(self, strict=False):
            return MemoryPath(checked(self))

        def exists(self):
            return self.is_file() or self.is_dir()

        def is_file(self):
            return checked(self) in files

        def is_dir(self):
            return checked(self) in directories

        def is_symlink(self):
            checked(self)
            return False

        def mkdir(self, *, parents=False, exist_ok=False):
            path = checked(self)
            events.append("mkdir")
            directories.add(path)

        def open(self, mode="r"):
            if mode != "rb":
                raise AssertionError("只允许读取内存中的合成字节")
            return io.BytesIO(files[checked(self)])

        def stat(self):
            return SimpleNamespace(st_size=len(files[checked(self)]))

    def rmtree(path, *, ignore_errors=False):
        path = checked(path)
        events.append("rmtree:" + path.name)
        directories.difference_update({d for d in directories if d == path or path in d.parents})
        for f in [f for f in files if path in f.parents]:
            del files[f]

    def copy2(src, dst):
        src, dst = checked(src), checked(dst)
        if (src, dst) != (apk, output):
            raise AssertionError("未绑定的复制阶段")
        events.append("copy:candidate-output" if candidate_v022 else "copy:legacy-output")
        files[dst] = files[src]

    candidate_args = ("--candidate-v022",) if candidate_v022 else ()
    stages = {
        (str(python), "-X", "utf8", "-I", str(android / "tools" / "make_assets.py")):
            ("make_assets", root),
        (str(gradle), "--offline", "clean", "assembleDebug", "--console=plain"):
            ("gradle", android),
        (str(python), "-X", "utf8", "-I", str(root / "tools" / "verify_resource_manifest.py"),
         *candidate_args): ("verify", root),
    }

    def run(args, *, cwd, shell, check, env=None):
        if shell or not check or not args:
            raise AssertionError("未绑定的子进程调用形态")
        key = (str(checked(args[0])), *args[1:])
        if key not in stages:
            raise AssertionError("未绑定的子进程阶段")
        name, stage_cwd = stages[key]
        events.append(name)
        if checked(cwd) != stage_cwd:
            raise AssertionError("外部阶段使用了未绑定的工作目录")
        if name == "make_assets" and (env or {}).get("GF_ASSETS_SRC") != str(root / "server"):
            raise AssertionError("资产阶段使用了未绑定的输入路径")
        # 前两阶段只记录；最后固定拒绝，以显露门禁前的内存覆盖。
        if name == "verify":
            raise subprocess.CalledProcessError(73, name)
        return subprocess.CompletedProcess(name, 0)

    argv = [str(entry), *candidate_args]  # 默认调用仍然不传参数。
    stdout, stderr = io.StringIO(), io.StringIO()
    fake_path = SimpleNamespace(isfile=lambda p: MemoryPath(p).is_file(),
                                isdir=lambda p: MemoryPath(p).is_dir(),
                                exists=lambda p: MemoryPath(p).exists(),
                                lexists=lambda p: MemoryPath(p).exists())
    imports = {
        "argparse": argparse,
        "hashlib": hashlib,
        "os": SimpleNamespace(environ={}, path=fake_path),
        "pathlib": SimpleNamespace(Path=MemoryPath),
        "shutil": SimpleNamespace(rmtree=rmtree, copy2=copy2),
        "subprocess": SimpleNamespace(run=run, CalledProcessError=subprocess.CalledProcessError),
        "sys": SimpleNamespace(argv=argv, executable=str(python), exit=sys.exit,
                               stdout=stdout, stderr=stderr),
    }

    def fixture_import(name, globals=None, locals=None, fromlist=(), level=0):
        if level or name not in imports:
            raise AssertionError("构建入口请求了未授权的导入")
        return imports[name]

    loader = BuilderSourceLoader("__main__", str(BUILDER))
    spec = spec_from_file_location("__main__", BUILDER, loader=loader)
    module = module_from_spec(spec)
    module.__file__ = str(entry)
    module.__builtins__ = {
        name: getattr(builtins, name) for name in (
            "__build_class__", "bool", "bytes", "dict", "isinstance", "iter", "len", "list",
            "object", "print", "set", "str", "tuple", "Exception", "FileExistsError",
            "FileNotFoundError", "OSError", "RuntimeError", "SystemExit", "ValueError")
    }
    module.__builtins__["__import__"] = fixture_import
    outcome = "未退出"
    with patch.object(sys, "argv", argv), redirect_stdout(stdout), redirect_stderr(stderr):
        try:
            loader.exec_module(module)
        except SystemExit as exc:
            outcome = "拒绝" if exc.code not in (None, 0) else "报告成功"
        except subprocess.CalledProcessError as exc:
            if exc.returncode != 73 or exc.cmd != "verify":
                raise
            outcome = "直到验证替身才失败"
    result = (outcome, events, (mimosa in directories, files.get(note)) == before_mimosa,
              files.get(legacy) == before_legacy)
    if candidate_v022:
        return (*result, files.get(candidate) == files[apk],
                files.get(candidate) == before_candidate)
    return result


class BuildOutputConflictTest(unittest.TestCase):
    def test_refuses_before_deleting_mimosa_or_starting_build(self):
        self.assertEqual(run_fixture(has_mimosa=True, has_old_apk=False),
                         ("拒绝", [], True, True), "必须在清理和构建前拒绝")

    def test_refuses_before_overwriting_old_apk_or_starting_build(self):
        self.assertEqual(run_fixture(has_mimosa=False, has_old_apk=True),
                         ("拒绝", [], True, True), "必须在构建和发布前拒绝")

    def test_clean_root_reaches_verification(self):
        outcome, events, _, _ = run_fixture(has_mimosa=False, has_old_apk=False)
        self.assertEqual(outcome, "直到验证替身才失败")
        self.assertEqual([event for event in events if event in ("make_assets", "gradle", "verify")],
                         ["make_assets", "gradle", "verify"])

    def test_candidate_uses_separate_verified_output(self):
        result = run_fixture(has_mimosa=False, has_old_apk=True, candidate_v022=True)
        self.assertEqual(result, ("直到验证替身才失败",
                                  ["make_assets", "gradle", "mkdir", "copy:candidate-output", "verify"],
                                  True, True, True, False),
                         "候选包应独立写入并验包、传播验证失败，不覆盖旧包")

    def test_candidate_refuses_existing_target(self):
        result = run_fixture(has_mimosa=False, has_old_apk=True,
                             candidate_v022=True, has_candidate_apk=True)
        self.assertEqual(result, ("拒绝", [], True, True, False, True),
                         "候选目标已存在时，必须在构建和写入前拒绝并保留两份包")


if __name__ == "__main__":
    unittest.main()
