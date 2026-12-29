#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""检查：登录会话 uid 跟随存档（gfserver.read_uid_from_l1 / account_uid）。

覆盖（2026-11-07 uid-follows-save 改动）：
  1) read_uid_from_l1 三种输入：正常 l1 -> 存档 id；文件不存在 -> 9900001；
     坏 JSON -> 9900001。另附：int id 字符串化、缺 user_info 键回默认。
  2) account_uid 优先级：GF_UID 环境变量 -> l1.json user_info.id -> 9900001，
     且按 mtime 缓存（mtime 不变不重读）。L1_FILE 指向临时目录测，不改真实存档。
  3) 源码断言：gfserver.py 的 issue_session、passport a=login、
     cnLogin/cnTokenRf 分支调用 account_uid()，不再引用 LOCAL_UID /
     LOCAL_OPENID / "9900001" 字面量；SESSIONS 初始化走 account_uid()。
     另做 AST 级全模块扫描：登录路径服务端模块（gfserver/handlers/state/
     daily_data/fixcost）的**代码**里不得再出现 9900001 字面量——堵住
     「三段之外的其他代码 / handlers.py 写回字面量」的突变盲区
     （docstring/注释不算；gfserver.DEFAULT_UID 的定义是唯一白名单）。

说明：本脚本不 open 真实存档/服务端数据文件——l1 样本经
tempfile.NamedTemporaryFile 写入临时目录（临时样本自身会 open）、
服务端源码经 inspect.getsource 读取。

用法：python tools/check_uid_follows_save.py    （退出码 0=全部通过 1=有失败）
"""
import ast
import inspect
import json
import os
import sys
import tempfile

TOOLS_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_DIR = os.path.dirname(TOOLS_DIR)            # gfserver/
SERVER_DIR = os.path.join(PROJECT_DIR, "server")

sys.path.insert(0, TOOLS_DIR)
from test_isolation import require_isolated_root
from test_copy_runtime import enter_copy

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

try:
    enter_copy(require_isolated_root())
    import gfserver  # noqa: E402  导入本身即校验：SESSIONS 初始化走 account_uid()
    import daily_data  # noqa: E402,F401  字面量扫描目标（handlers 传递导入，显式列出）
    import fixcost  # noqa: E402,F401
    import handlers  # noqa: E402,F401
    import state  # noqa: E402,F401
except Exception as e:  # pragma: no cover
    print("FAIL import gfserver: %r" % (e,))
    sys.exit(1)

SAVE_ID = "7770009"    # 造一个区别于默认 9900001 的"存档 id"
SAVE_ID2 = "7770010"   # mtime 缓存测试用的第二个存档 id
FAILS = []

# 最小 l1 形状：与真实存档一致（user_info.id 是字符串）。
L1_TMPL = '{"user_info": {"id": "%s", "nick": "check"}, "item_with_user_info": {}}'
BAD_JSON = '{"user_info": {"id": "7770009"},,, not json'


def make_l1(root, tag, content):
    """在 root（临时目录）内落一个 l1 样本；写盘交给 tempfile，脚本不做 open()。"""
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8",
                                     prefix="l1_%s_" % tag, suffix=".json",
                                     dir=root, delete=False) as f:
        f.write(content)
        return f.name


def check(name, cond, detail=""):
    tag = "PASS" if cond else "FAIL"
    line = "%s %s" % (tag, name)
    if not cond and detail:
        line += "  <%s>" % detail
    print(line)
    if not cond:
        FAILS.append(name)


def test_read_uid_from_l1():
    print("[1] read_uid_from_l1 三种输入")
    with tempfile.TemporaryDirectory() as td:
        ok = make_l1(td, "ok", L1_TMPL % SAVE_ID)
        check("正常 l1 -> 存档 id %s" % SAVE_ID,
              gfserver.read_uid_from_l1(ok) == SAVE_ID,
              "got %r" % (gfserver.read_uid_from_l1(ok),))

        missing = os.path.join(td, "no_such_l1.json")
        check("文件不存在 -> 9900001",
              gfserver.read_uid_from_l1(missing) == gfserver.DEFAULT_UID,
              "got %r" % (gfserver.read_uid_from_l1(missing),))

        bad = make_l1(td, "bad", BAD_JSON)
        check("坏 JSON -> 9900001",
              gfserver.read_uid_from_l1(bad) == gfserver.DEFAULT_UID,
              "got %r" % (gfserver.read_uid_from_l1(bad),))

        # 附加形状：int id 字符串化；缺 id 键回默认。
        intid = make_l1(td, "int", '{"user_info": {"id": %s}}' % int(SAVE_ID))
        check("(附) int id -> 字符串化",
              gfserver.read_uid_from_l1(intid) == SAVE_ID,
              "got %r" % (gfserver.read_uid_from_l1(intid),))
        nokey = make_l1(td, "nokey", '{"user_info": {}}')
        check("(附) 缺 id 键 -> 9900001",
              gfserver.read_uid_from_l1(nokey) == gfserver.DEFAULT_UID,
              "got %r" % (gfserver.read_uid_from_l1(nokey),))


def test_account_uid():
    print("[2] account_uid 优先级 + mtime 缓存")
    saved_env = os.environ.get("GF_UID")
    saved_l1 = gfserver.L1_FILE
    saved_cache = dict(gfserver._UID_CACHE)
    try:
        with tempfile.TemporaryDirectory() as td:
            l1_a = make_l1(td, "a", L1_TMPL % SAVE_ID)
            l1_b = make_l1(td, "b", L1_TMPL % SAVE_ID2)
            gfserver.L1_FILE = l1_a
            gfserver._UID_CACHE.update({"mtime": None, "uid": None})

            os.environ.pop("GF_UID", None)
            check("无 GF_UID -> l1 存档 id %s" % SAVE_ID,
                  gfserver.account_uid() == SAVE_ID,
                  "got %r" % (gfserver.account_uid(),))

            os.environ["GF_UID"] = "1234567"
            check("GF_UID 优先于 l1",
                  gfserver.account_uid() == "1234567",
                  "got %r" % (gfserver.account_uid(),))

            os.environ["GF_UID"] = "   "
            check("GF_UID 空白视为未设置 -> 回落 l1",
                  gfserver.account_uid() == SAVE_ID,
                  "got %r" % (gfserver.account_uid(),))
            os.environ.pop("GF_UID", None)

            # mtime 缓存：换成内容不同、mtime 相同的文件 -> 命中缓存；
            # mtime 变化 -> 重读。缓存键是 mtime，两种路径都能鉴别。
            t_ns = os.stat(l1_a).st_mtime_ns
            os.utime(l1_b, ns=(t_ns, t_ns))
            gfserver.L1_FILE = l1_b
            check("mtime 不变 -> 命中缓存（仍是旧 id）",
                  gfserver.account_uid() == SAVE_ID,
                  "got %r" % (gfserver.account_uid(),))
            os.utime(l1_b, ns=(t_ns + 10_000_000_000, t_ns + 10_000_000_000))
            check("mtime 变化 -> 重读出新存档 id %s" % SAVE_ID2,
                  gfserver.account_uid() == SAVE_ID2,
                  "got %r" % (gfserver.account_uid(),))

            gfserver.L1_FILE = os.path.join(td, "missing.json")
            gfserver._UID_CACHE.update({"mtime": None, "uid": None})
            check("l1 文件缺失 -> 9900001",
                  gfserver.account_uid() == gfserver.DEFAULT_UID,
                  "got %r" % (gfserver.account_uid(),))
    finally:
        gfserver.L1_FILE = saved_l1
        gfserver._UID_CACHE.clear()
        gfserver._UID_CACHE.update(saved_cache)
        if saved_env is None:
            os.environ.pop("GF_UID", None)
        else:
            os.environ["GF_UID"] = saved_env


def _uid_literal_hits(mod):
    """AST 级扫描模块**代码**里的 9900001 字面量（str 包含 / int 相等）。

    docstring 与注释不算；gfserver.DEFAULT_UID 的定义节点是唯一白名单，
    且随 DEFAULT_UID 取值动态跟随。返回 ["模块名:行号 值"]，空 = 干净。
    """
    target = gfserver.DEFAULT_UID
    try:
        target_int = int(target)
    except ValueError:
        target_int = None
    tree = ast.parse(inspect.getsource(mod))
    doc_nodes = set()
    allow = set()
    for nd in ast.walk(tree):
        if isinstance(nd, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef,
                           ast.ClassDef)):
            b = nd.body
            if (b and isinstance(b[0], ast.Expr)
                    and isinstance(b[0].value, ast.Constant)
                    and isinstance(b[0].value.value, str)):
                doc_nodes.add(id(b[0].value))
        if (mod is gfserver and isinstance(nd, ast.Assign)
                and any(getattr(t, "id", None) == "DEFAULT_UID"
                        for t in nd.targets)
                and isinstance(nd.value, ast.Constant)
                and nd.value.value == target):
            allow.add(id(nd.value))
    hits = []
    for nd in ast.walk(tree):
        if isinstance(nd, ast.Constant) and id(nd) not in doc_nodes \
                and id(nd) not in allow:
            v = nd.value
            if (isinstance(v, str) and target in v) or (
                    target_int is not None and isinstance(v, int)
                    and not isinstance(v, bool) and v == target_int):
                hits.append("%s:%d %r" % (mod.__name__,
                                          getattr(nd, "lineno", 0),
                                          v if isinstance(v, int) else v[:48]))
    return hits


def test_source_uses_account_uid():
    print("[3] gfserver.py 源码断言（account_uid() 而非字面量）")
    src = inspect.getsource(gfserver)   # 经 linecache 读取，脚本自身不 open()

    def func_body(name):
        start = src.index("def %s(" % name)
        nxt = src.find("\ndef ", start + 1)
        return src[start:nxt if nxt >= 0 else len(src)]

    issue_src = func_body("issue_session")
    check("issue_session 调用 account_uid()", "account_uid()" in issue_src)
    check("issue_session 无 LOCAL_UID 引用", "LOCAL_UID" not in issue_src)
    check('issue_session 无 "9900001" 字面量', "9900001" not in issue_src)

    i = src.index('if a == "login":')
    j = src.index('if path.rstrip("/").endswith(("cnLogin"', i)
    login_src = src[i:j]
    check("passport a=login 调用 account_uid()", "account_uid()" in login_src)
    check("passport a=login 无 LOCAL_UID / 9900001 字面量",
          "LOCAL_UID" not in login_src and "9900001" not in login_src)

    k = src.index('logline("   -> 200 passport generic', j)
    cn_src = src[j:k]
    check("cnLogin/cnTokenRf open_id 派生调用 account_uid()",
          "account_uid()" in cn_src and '"open_id": open_id' in cn_src)
    check("cnLogin/cnTokenRf 无 LOCAL_OPENID / 9900001 字面量",
          "LOCAL_OPENID" not in cn_src and "9900001" not in cn_src)

    check("全文件已无 LOCAL_UID / LOCAL_OPENID 名字",
          "LOCAL_UID" not in src and "LOCAL_OPENID" not in src)
    check("SESSIONS 初始化走 account_uid()",
          "_ACCOUNT_UID = account_uid()" in src
          and "SESSIONS = {_ACCOUNT_UID:" in src)

    # ---- AST 级扫描（堵「三段之外 / 其他文件写回字面量」的突变盲区）----
    # 扫描范围 = 登录路径模块。chess_gateway.py 不在内：其 selftest
    # （chess_gateway.py:1836-2263）硬编码的是棋盘协议自测 uid，与登录
    # 会话 uid 无关，且不在本次修复范围。
    print("[4] 服务端模块 9900001 代码字面量扫描（AST 级）")
    scan_bad = []
    for mod in (gfserver, handlers, state, daily_data, fixcost):
        scan_bad.extend(_uid_literal_hits(mod))
    check("登录路径模块无 %r 代码字面量（DEFAULT_UID 定义除外）"
          % gfserver.DEFAULT_UID, not scan_bad, "; ".join(scan_bad))


def main():
    print("检查对象：server/gfserver.py（inspect.getsource 读取）")
    test_read_uid_from_l1()
    test_account_uid()
    test_source_uses_account_uid()
    if FAILS:
        print("\n%d 项失败：%s" % (len(FAILS), "; ".join(FAILS)))
        return 1
    print("\n全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
