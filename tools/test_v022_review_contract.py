#!/usr/bin/env python3
"""v0.2.2 复核回归：savepack-contract 与 route-audit-scan（合成夹具，不碰真实玩家数据）。

用法（仓库根）::

    python -B -X utf8 tools/test_v022_review_contract.py

退出码 0 = 全部通过，1 = 有失败。所有临时文件都放在仓库 .tmp 下并在结束时清理。
"""
from __future__ import annotations

import ast
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools import route_audit  # noqa: E402
from tools.savepack import contract, packer  # noqa: E402

QUEST_LEDGER_REL = "data/quest_claim_ledger.json"
META_NAME = "meta.json"


def write_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")


def contract_tree(uid: str = "12345", ledger_marker: str = "synthetic"):
    """9 条契约文件的合成内容（不读真实存档）。"""
    return {
        "content/player/l1.json": {
            "user_info": {"id": uid, "name": "tester"}},
        "content/player/mail.json": [],
        "content/player/mission_reward_ledger.json": {uid: {"1": 1}},
        "data/battle_state.json": {"uid": uid},
        "data/career_claim_ledger.json": {"claimed": {}},
        "data/daily_quest_state.json": {uid: {"day": 1}},
        QUEST_LEDGER_REL: {
            "claimed": {"daily": {"20": {"time": 1}}, "weekly": {}},
            "marker": ledger_marker},
        "data/friend_state.json": {},
        "data/friends.json": [],
    }


def write_contract_dir(base: Path, uid: str = "12345",
                       ledger_marker: str = "synthetic") -> None:
    for rel, obj in contract_tree(uid, ledger_marker).items():
        write_json(base / rel, obj)


def parse_admin_save_files() -> tuple:
    """AST 解析 server/gfserver.py 的 _ADMIN_SAVE_FILES（不 import、不读盘）。"""
    path = ROOT / "server" / "gfserver.py"
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if not isinstance(node, ast.Assign):
            continue
        if any(isinstance(t, ast.Name) and t.id == "_ADMIN_SAVE_FILES"
               for t in node.targets):
            return tuple(ast.literal_eval(node.value))
    raise AssertionError("server/gfserver.py 找不到 _ADMIN_SAVE_FILES 定义")


def parse_android_contract() -> tuple:
    """解析 Android AccountSlots.java 的 CONTRACT 字符串常量数组。"""
    path = (ROOT / "android-server" / "app" / "src" / "main" / "java"
            / "com" / "gfserver" / "phone" / "AccountSlots.java")
    text = path.read_text(encoding="utf-8")
    consts = dict(re.findall(
        r'static\s+final\s+String\s+(\w+)\s*=\s*"([^"]*)"\s*;', text))
    m = re.search(r"CONTRACT\s*=\s*\{(.*?)\}\s*;", text, re.S)
    if not m:
        raise AssertionError("AccountSlots.java 找不到 CONTRACT 数组")
    entries = []
    for raw in m.group(1).split(","):
        tok = raw.strip()
        if not tok:
            continue
        if tok.startswith('"') and tok.endswith('"'):
            entries.append(tok[1:-1])
        elif tok in consts:
            entries.append(consts[tok])
        else:
            raise AssertionError("AccountSlots.CONTRACT 有无法解析项：%r" % tok)
    return tuple(entries)


# ---------------------------------------------------------------- savepack-contract

def check_pack_files_contract(tmp: Path) -> None:
    pack = dict(contract.PACK_FILES)
    if QUEST_LEDGER_REL not in pack:
        raise AssertionError(
            "tools.savepack.contract.PACK_FILES 缺少 %s：%r"
            % (QUEST_LEDGER_REL, sorted(pack)))
    if pack.get(QUEST_LEDGER_REL) != "optional":
        raise AssertionError(
            "%s 应为 optional，实际 %r" % (QUEST_LEDGER_REL,
                                           pack.get(QUEST_LEDGER_REL)))
    if len(pack) != 9:
        raise AssertionError(
            "PACK_FILES 应为 9 项契约，实际 %d 项：%r"
            % (len(pack), sorted(pack)))
    required = sorted(p for p, kind in pack.items() if kind == "required")
    if required != ["content/player/l1.json"]:
        raise AssertionError("PACK_FILES 仅 l1 必需，实际 required=%r" % required)

    admin = parse_admin_save_files()
    if len(admin) != 9 or len(set(admin)) != 9:
        raise AssertionError("_ADMIN_SAVE_FILES 应为 9 项不重复，实际 %r" % (admin,))
    if set(admin) != set(pack):
        raise AssertionError(
            "PACK_FILES 与 _ADMIN_SAVE_FILES 不一致：缺 %r / 多 %r"
            % (sorted(set(admin) - set(pack)), sorted(set(pack) - set(admin))))

    java = parse_android_contract()
    if len(java) != 9 or len(set(java)) != 9:
        raise AssertionError("AccountSlots.CONTRACT 应为 9 项不重复，实际 %r" % (java,))
    if set(java) != set(pack):
        raise AssertionError(
            "Android CONTRACT 与 PACK_FILES 不一致：缺 %r / 多 %r"
            % (sorted(set(java) - set(pack)), sorted(set(pack) - set(java))))


def check_pack_roundtrip(tmp: Path) -> None:
    srv = tmp / "srv"
    write_contract_dir(srv, uid="12345", ledger_marker="roundtrip")
    write_json(srv / "samples" / "samples.json", {
        "responses": {
            "/index.php/1000/Index/index": {
                "user_info": {"id": "", "name": ""}}},
    })
    out_zip = tmp / "save-12345-20261230.gfsave.zip"
    meta = packer.build_pack(str(srv), str(out_zip), "local")
    files = meta.get("files") or {}
    if QUEST_LEDGER_REL not in files:
        raise AssertionError(
            "build_pack 未打包 %s：%r" % (QUEST_LEDGER_REL, sorted(files)))
    rmeta, members = packer.read_pack(out_zip)
    if QUEST_LEDGER_REL not in members:
        raise AssertionError("read_pack 未读回 %s" % QUEST_LEDGER_REL)
    if json.loads(members[QUEST_LEDGER_REL].decode("utf-8")).get("marker") \
            != "roundtrip":
        raise AssertionError("quest_claim_ledger 往返内容不一致")
    ok, rep = packer.check_pack(out_zip, server_dir=str(srv))
    if not ok:
        raise AssertionError("新包 check_pack 应通过：%r" % (rep.get("errors"),))


# 子进程 worker：在合成 server 副本里 import gfserver 并调用 _admin_export_zip。
# 真实仓库路径从 sys.path 移除、cwd 位于 .tmp；audit hook 记录所有 open 路径，
# 由父进程复核没有打开真实 server/ 下任何文件（l1.json / battle_state.json /
# .account-slots/generation 等）。
_ADMIN_EXPORT_WORKER = r'''#!/usr/bin/env python3
import json
import os
import sys
from pathlib import Path

synth = os.path.abspath(sys.argv[1])
real_root = os.path.abspath(sys.argv[2])
out_path = Path("admin-export.gfsave.zip")
audit_path = Path("admin-export-audit.json")
opened = []


def _as_path(value):
    try:
        if isinstance(value, (str, bytes, os.PathLike)):
            return os.fsdecode(value)
    except Exception:
        return None
    return None


def _audit(event, args):
    if event in ("open", "io.open_code", "os.listdir", "os.scandir") and args:
        path = _as_path(args[0])
        if path:
            opened.append([event, path])


sys.addaudithook(_audit)
real_prefix = real_root.lower() + os.sep


def _in_real(p):
    try:
        ap = os.path.abspath(p).lower()
    except Exception:
        return True
    return ap == real_root.lower() or ap.startswith(real_prefix)


sys.path[:] = [synth] + [p for p in sys.path if p and not _in_real(p)]
report = {}
try:
    import gfserver
    report["module_file"] = gfserver.__file__
    report["base"] = gfserver.BASE
    report["account_uid"] = gfserver._ACCOUNT_UID
    report["admin_save_files"] = list(gfserver._ADMIN_SAVE_FILES)
    report["l1_file"] = gfserver.L1_FILE
    report["generation_file"] = str(gfserver._ACCOUNT_GENERATION_FILE)
    name, payload, included = gfserver._admin_export_zip()
    out_path.write_bytes(payload)
    report.update({"ok": True, "name": name, "included": list(included),
                   "payload_bytes": len(payload)})
except BaseException as exc:  # noqa: BLE001
    import traceback
    report.update({"ok": False, "error": repr(exc),
                   "traceback": traceback.format_exc()})
report["opened"] = list(opened)
audit_path.write_text(json.dumps(report, ensure_ascii=False, indent=1),
                      encoding="utf-8")
'''


def _copy_server_py(dest: Path) -> None:
    """只复制 server 的 Python 源码到合成副本（不复制 content/data/cdn）。"""
    server_root = ROOT / "server"
    impl_dest = dest / "handlers_impl"
    impl_dest.mkdir(parents=True, exist_ok=True)
    for src in sorted(server_root.glob("*.py")):
        shutil.copy2(src, dest / src.name)
    for src in sorted((server_root / "handlers_impl").glob("*.py")):
        shutil.copy2(src, impl_dest / src.name)


def check_admin_export(tmp: Path) -> None:
    """在合成 server 副本的隔离子进程里执行 _admin_export_zip。

    不得在测试进程里 `import gfserver` 真实副本：模块级 account_uid() 读
    content/player/l1.json、_load_account_generation() 读 .account-slots/
    generation、handlers_impl.battle 读 data/battle_state.json。这里只复制
    server 的 .py 源码到 .tmp 合成副本并用合成契约数据，子进程把真实仓库
    路径从 sys.path 移除；审计 0 个真实 server 路径 open。
    """
    synth = tmp / "synth_server"
    _copy_server_py(synth)
    base = synth
    write_contract_dir(base, uid="12345", ledger_marker="admin-export")

    out_zip = tmp / "admin-export.gfsave.zip"
    audit_file = tmp / "admin-export-audit.json"
    worker = tmp / "admin_export_worker.py"
    worker.write_text(_ADMIN_EXPORT_WORKER, encoding="utf-8")
    env = dict(os.environ)
    env.pop("PYTHONPATH", None)
    env.pop("GF_UID", None)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    proc = subprocess.run(
        [sys.executable, "-B", "-X", "utf8", str(worker),
         str(synth), str(ROOT)],
        cwd=str(tmp), env=env, capture_output=True, text=True,
        encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        raise AssertionError(
            "合成副本子进程执行 _admin_export_zip 失败 rc=%r：stdout=%r stderr=%r"
            % (proc.returncode, proc.stdout[-500:], proc.stderr[-1500:]))
    if not audit_file.is_file():
        raise AssertionError(
            "合成副本子进程未产出审计文件：stdout=%r stderr=%r"
            % (proc.stdout[-500:], proc.stderr[-1500:]))
    report = json.loads(audit_file.read_text(encoding="utf-8"))
    if not report.get("ok"):
        raise AssertionError(
            "合成副本 _admin_export_zip 抛出异常：%s\n%s"
            % (report.get("error"), report.get("traceback")))

    synth_resolved = str(synth.resolve()).lower()
    if not str(report.get("module_file") or "").lower().startswith(
            synth_resolved):
        raise AssertionError(
            "子进程导入的 gfserver 不在合成副本内（隔离失败）：%r"
            % report.get("module_file"))
    if str(report.get("base") or "").lower() != synth_resolved:
        raise AssertionError(
            "子进程 gfserver.BASE 应指向合成副本：%r" % report.get("base"))
    if str(report.get("account_uid")) != "12345":
        raise AssertionError(
            "子进程 account_uid 应来自合成 l1=12345：%r"
            % report.get("account_uid"))
    for key in ("l1_file", "generation_file"):
        raw = str(report.get(key) or "").lower()
        if not raw.startswith(synth_resolved):
            raise AssertionError(
                "子进程 %s 不在合成副本内：%r" % (key, report.get(key)))
    admin_files = tuple(report.get("admin_save_files") or ())
    if admin_files != parse_admin_save_files():
        raise AssertionError(
            "合成副本 _ADMIN_SAVE_FILES 与 server/gfserver.py 定义不一致：%r vs %r"
            % (admin_files, parse_admin_save_files()))

    # 隔离审计：子进程不得打开真实 server/ 下的任何文件。
    real_server = str((ROOT / "server").resolve()).lower()
    real_prefix = real_server + os.sep
    leaked = []
    for event, path in report.get("opened") or []:
        try:
            ap = os.path.abspath(path).lower()
        except Exception:  # noqa: BLE001
            continue
        if ap == real_server or ap.startswith(real_prefix):
            leaked.append((event, path))
    if leaked:
        raise AssertionError(
            "合成副本仍打开了真实 server 文件（隔离违约）：%r" % leaked[:20])
    opened_paths = set()
    for _event, path in report.get("opened") or []:
        try:
            opened_paths.add(os.path.abspath(path).lower())
        except Exception:  # noqa: BLE001
            continue
    for rel in ("content/player/l1.json", "data/battle_state.json"):
        want = os.path.abspath(str(base / rel)).lower()
        if want not in opened_paths:
            raise AssertionError(
                "审计未观察到合成存档被打开（hook 未生效？）：%s" % want)

    name = report.get("name")
    included = report.get("included") or []
    payload = out_zip.read_bytes() if out_zip.is_file() else b""
    if not payload:
        raise AssertionError("_admin_export_zip 返回空 payload：name=%r" % name)
    present = [rel for rel in admin_files
               if (base / rel).is_file()]
    if set(included) != set(present) or len(present) != 9:
        raise AssertionError(
            "导出 included 应包含全部 9 个存在的契约文件：included=%r present=%r"
            % (included, present))
    with zipfile.ZipFile(io.BytesIO(payload)) as zf:
        names = set(zf.namelist())
    if META_NAME not in names:
        raise AssertionError(
            "管理台导出 zip 缺少 %s（savepack 读包会报「包里没有 meta.json」）：%r"
            % (META_NAME, sorted(names)))
    allowed = set(present) | {META_NAME}
    if names != allowed:
        raise AssertionError(
            "导出 zip 成员应为 9 契约文件 + meta.json：额外=%r 缺=%r"
            % (sorted(names - allowed), sorted(allowed - names)))
    ok, rep = packer.check_pack(out_zip)
    if not ok:
        raise AssertionError("导出 zip 应通过 savepack.check_pack：%r"
                             % (rep.get("errors"),))
    meta = rep.get("meta") or {}
    if not isinstance(meta.get("format"), str) or not meta.get("format"):
        raise AssertionError("导出 meta 缺 format：%r" % (meta.get("format"),))
    if meta.get("format") != "gfsave-1":
        raise AssertionError("导出 meta.format 应兼容 savepack：%r"
                             % (meta.get("format"),))
    if meta.get("source") not in contract.SOURCES:
        raise AssertionError("导出 meta.source 不在合法枚举 %r：%r"
                             % (contract.SOURCES, meta.get("source")))
    if str(meta.get("uid")) != "12345":
        raise AssertionError("导出 meta.uid 应为 l1.user_info.id=12345：%r"
                             % (meta.get("uid"),))
    listed = meta.get("files") or {}
    if set(listed) != set(present):
        raise AssertionError("导出 meta.files 应登记全部 9 项：%r"
                             % (sorted(listed),))
    for rel in present:
        info = listed.get(rel) or {}
        data = (base / rel).read_bytes()
        for key in ("sha256", "bytes", "count"):
            if key not in info:
                raise AssertionError("导出 meta.files[%s] 缺 %s：%r"
                                     % (rel, key, info))
        if info.get("bytes") != len(data):
            raise AssertionError("导出 meta.files[%s].bytes 不一致" % rel)
        obj = json.loads(data.decode("utf-8"))
        if info.get("count") != len(obj):
            raise AssertionError("导出 meta.files[%s].count 不一致" % rel)


def check_old_pack_compat(tmp: Path) -> None:
    """旧版无 meta.json 的包（PC 8 项 / 管理台 9 项）：兼容入口或清晰错误。"""
    tree = contract_tree(uid="12345", ledger_marker="old")
    legacy_files = [p for p in contract.PACK_FILES if p != QUEST_LEDGER_REL]
    admin_files = list(contract_tree())
    for label, files in (("old-pc-no-meta", legacy_files),
                         ("old-admin-no-meta", admin_files)):
        old_zip = tmp / (label + ".gfsave.zip")
        with zipfile.ZipFile(old_zip, "w", zipfile.ZIP_DEFLATED) as zf:
            for rel in files:
                zf.writestr(rel, json.dumps(tree[rel], ensure_ascii=False))
        # 1) 底层成员读取能读旧包
        try:
            members = packer._read_members(old_zip)
        except contract.PackError as exc:
            raise AssertionError(
                "%s _read_members 拒绝旧包（契约清单缺项？）：%s"
                % (label, exc))
        if "content/player/l1.json" not in members:
            raise AssertionError("%s _read_members 缺 l1：%r"
                                 % (label, sorted(members)))
        # 2) read_pack：成功兼容 或 抛出说明缺 meta.json 的 PackError
        try:
            rmeta, rmembers = packer.read_pack(old_zip)
        except contract.PackError as exc:
            if "meta" not in str(exc).lower():
                raise AssertionError(
                    "%s 无 meta 包报错不清晰（未说明 meta.json）：%s"
                    % (label, exc))
        except Exception as exc:  # noqa: BLE001
            raise AssertionError("%s 读取抛出非 PackError：%r" % (label, exc))
        else:
            if not isinstance(rmeta, dict) \
                    or "content/player/l1.json" not in rmembers:
                raise AssertionError("%s 兼容读取结果不完整" % label)
        # 3) check_pack 不得抛异常；不通过时必须给出明确 meta 原因
        try:
            ok, rep = packer.check_pack(old_zip)
        except Exception as exc:  # noqa: BLE001
            raise AssertionError("%s check_pack 抛异常：%r" % (label, exc))
        if not ok:
            text = " ".join(str(e) for e in rep.get("errors") or []) + " " + \
                " ".join(str(w) for w in rep.get("warnings") or [])
            if "meta" not in text.lower():
                raise AssertionError(
                    "%s 校验失败原因不清晰：%r" % (label, rep))
        # 4) 解包：成功兼容 或 明确 PackError；不得出现其它异常
        dest = tmp / (label + "-unpacked")
        try:
            packer.unpack_pack(old_zip, dest)
        except contract.PackError as exc:
            if "meta" not in str(exc).lower():
                raise AssertionError(
                    "%s 解包报错不清晰（未说明 meta.json）：%s" % (label, exc))
        except Exception as exc:  # noqa: BLE001
            raise AssertionError("%s 解包抛出非 PackError：%r" % (label, exc))


# ---------------------------------------------------------------- route-audit-scan

def check_route_audit_scan() -> None:
    handlers, plain_ack, inline_keys, inline_acts = route_audit.read_server(
        ROOT / "server" / "handlers.py", ROOT / "server" / "gfserver.py")
    if len(handlers) < 518:
        raise AssertionError(
            "read_server 只扫到 %d 条 handler（应 >=518，拆包后漏扫 "
            "handlers_impl）：样例=%r" % (len(handlers), sorted(handlers)[:8]))
    for route in ("Index/gameSetting", "Sangvis/developChip",
                  "Mall/buyUniform"):
        if route not in handlers:
            raise AssertionError(
                "read_server 未扫到子模块代表路由 %s（共 %d 条）"
                % (route, len(handlers)))
    if not plain_ack:
        raise AssertionError("read_server 未解析到 PLAIN_ACK_ROUTES")
    if not (inline_keys | inline_acts):
        raise AssertionError("read_server 未解析到网关内联端点")


def check_route_audit_missing_static(tmp: Path) -> None:
    bad_dir = tmp / "missing"
    bad_dir.mkdir(parents=True, exist_ok=True)
    missing_static = bad_dir / "no_such_static_table.out"
    out_md = bad_dir / "coverage.md"
    out_json = bad_dir / "coverage.json"
    argv = ["--static", str(missing_static), "--no-capture",
            "--log", str(bad_dir / "missing.log"),
            "--l1", str(bad_dir / "missing_l1.json"),
            "--out", str(out_md), "--json-out", str(out_json)]
    stdout = io.StringIO()
    stderr = io.StringIO()
    raised = None
    rc = None
    with redirect_stdout(stdout), redirect_stderr(stderr):
        try:
            rc = route_audit.main(argv)
        except SystemExit as exc:
            raised = exc
            rc = exc.code if isinstance(exc.code, int) else 1
        except Exception as exc:  # noqa: BLE001
            raise AssertionError(
                "缺少静态表时 CLI 崩溃（异常 %s）：%s" % (type(exc).__name__, exc))
    out = stdout.getvalue()
    err = stderr.getvalue()
    combined = out + "\n" + err
    if "Traceback (most recent call last)" in combined:
        raise AssertionError("缺少静态表时 CLI 打印 Traceback：\n" + combined)
    if "客户端覆盖率未验证" not in combined:
        raise AssertionError(
            "缺少静态表时未打印「客户端覆盖率未验证」："
            "system_exit=%r rc=%r stdout=%r stderr=%r"
            % (raised, rc, out[-500:], err[-500:]))
    if (str(missing_static) not in combined
            and missing_static.name not in combined):
        raise AssertionError(
            "缺少静态表提示未包含缺失路径原因（%s）：%r"
            % (missing_static, combined[-500:]))
    m = re.search(r"handler\s+(\d+)\s*个", combined)
    if not m or int(m.group(1)) < 518:
        raise AssertionError(
            "缺少静态表时未完成服务端 handler 统计（应 >=518）：%r"
            % (combined[-800:],))
    if "网关内联" not in combined or "PLAIN_ACK" not in combined:
        raise AssertionError(
            "缺少静态表时未完成内联端点/PLAIN_ACK 统计：%r"
            % (combined[-800:],))
    if isinstance(rc, int) and rc not in (0, 1, 2):
        raise AssertionError("缺少静态表时退出码异常：%r" % (rc,))


def check_route_audit_with_static(tmp: Path) -> None:
    work = tmp / "with_static"
    work.mkdir(parents=True, exist_ok=True)
    static = work / "static_table.out"
    static.write_text(
        "static+0x10    slot=0x79fceb8  'Index/gameSetting'\n"
        "static+0x18    slot=0x79fcec0  'Sangvis/developChip'\n"
        "static+0x20    slot=0x79fcec8  'Mall/buyUniform'\n",
        encoding="utf-8")
    out_md = work / "coverage.md"
    out_json = work / "coverage.json"
    argv = ["--static", str(static), "--no-capture",
            "--log", str(work / "missing.log"),
            "--l1", str(work / "missing_l1.json"),
            "--out", str(out_md), "--json-out", str(out_json)]
    stdout = io.StringIO()
    stderr = io.StringIO()
    with redirect_stdout(stdout), redirect_stderr(stderr):
        try:
            rc = route_audit.main(argv)
        except SystemExit as exc:
            raise AssertionError(
                "提供静态表时 main 不应 SystemExit：%r" % (exc.code,))
    combined = stdout.getvalue() + "\n" + stderr.getvalue()
    if "Traceback (most recent call last)" in combined:
        raise AssertionError("提供静态表时打印 Traceback：\n" + combined)
    if rc != 0:
        raise AssertionError("提供静态表时 main 应返回 0，实际 %r" % (rc,))
    if "路由覆盖审计" not in combined:
        raise AssertionError("提供静态表时输出缺少审计头：%r" % combined[:500])
    if not out_json.is_file():
        raise AssertionError("提供静态表时未生成 JSON 输出：%s" % out_json)
    data = json.loads(out_json.read_text(encoding="utf-8"))
    counts = data.get("counts") or {}
    if counts.get("static") != 3:
        raise AssertionError("审计 static 计数应为 3：%r" % (counts.get("static"),))
    if int(counts.get("handlers") or 0) < 518:
        raise AssertionError(
            "审计 handlers 计数应 >=518，实际 %r（拆包后漏扫 handlers_impl）"
            % (counts.get("handlers"),))


CHECKS = (
    ("savepack-contract", check_pack_files_contract),
    ("savepack-roundtrip", check_pack_roundtrip),
    ("savepack-admin-export", check_admin_export),
    ("savepack-old-pack-compat", check_old_pack_compat),
    ("route-audit-scan", check_route_audit_scan),
    ("route-audit-missing-static", check_route_audit_missing_static),
    ("route-audit-with-static", check_route_audit_with_static),
)


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass
    tmp_root = ROOT / ".tmp"
    tmp_root.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="v022_review_", dir=str(tmp_root)))
    failures = []
    try:
        for name, fn in CHECKS:
            sub = work / name
            sub.mkdir(parents=True, exist_ok=True)
            try:
                if fn is check_route_audit_scan:
                    fn()
                else:
                    fn(sub)
            except AssertionError as exc:
                failures.append((name, str(exc)))
                print("FAIL %s: %s" % (name, exc))
            except Exception as exc:  # noqa: BLE001
                failures.append((name, "%s: %s" % (type(exc).__name__, exc)))
                print("FAIL %s: %s: %s" % (name, type(exc).__name__, exc))
            else:
                print("PASS %s" % name)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    print("=" * 58)
    print("review contract: %d 通过 / %d 失败 / 共 %d"
          % (len(CHECKS) - len(failures), len(failures), len(CHECKS)))
    if failures:
        for name, why in failures:
            print("  FAIL %s" % name)
            print("       %s" % why)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
