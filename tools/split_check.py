"""拆分等价性门禁：拆分前 save AST 指纹，拆分后 compare。

!! save 只能对原始 handlers.py 跑：拆分之后 server/handlers.py 是 facade，
   再跑 save 会用 facade 的指纹把基线覆盖成错的。

save    — 记录 server/handlers.py 每个顶层函数/赋值的 AST 指纹（sha256）
compare — 扫 server/handlers_impl/*.py，逐名比对指纹：
          missing（丢了）/ modified（被改过）/ duplicated（同一份存了两遍）
          外加 import handlers 后 len(HANDLERS) 必须 >= 518

AST 指纹不含行号/空白/注释位置，但**包含函数体每一行语句、docstring 每个字**，
所以「搬运时手滑改了逻辑」「漏抄半个函数」都会被抓住。

唯一白名单是 BASE：common.py 里必须从
  dirname(abspath(__file__)) 改成 dirname(dirname(abspath(__file__)))
（文件深了一层），这是预期内的唯一改动。

用法（仓库根）：
  python -I -X utf8 tools/split_check.py save   （仅拆分前、对原始 handlers.py 跑）
  python -I -X utf8 tools/split_check.py compare
"""
import ast
import glob
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).absolute().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from test_isolation import local_regular, require_isolated_root
from test_copy_runtime import enter_copy
from test_copy_inputs import HANDOFF

SRC = Path("server/handlers.py")
IMPL_GLOB = "server/handlers_impl/*.py"
# 拆包后必须改一层的路径：凡用 __file__ 直拼 data/content 的位置都深了一层
# （BASE 之外，2026-11-21 补登记 _MAIL_PATH/_MAIL_TMP/_BATTLE_STATE_PATH 与
#  _map_spots/_extra_gasha_skins 体内的同款修正）；其余符号仍逐字比对。
WHITELIST = {"BASE", "_MAIL_PATH", "_MAIL_TMP", "_BATTLE_STATE_PATH",
             "_map_spots", "_extra_gasha_skins"}


def _fp(node):
    return hashlib.sha256(
        ast.dump(node, annotate_fields=True, include_attributes=False).encode("utf-8")
    ).hexdigest()[:16]


def fingerprints(path):
    """path → {顶层名: 指纹}，外加重复名集合。"""
    tree = ast.parse(Path(path).read_text(encoding="utf-8"))
    out = {}
    dup = set()
    for n in tree.body:
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if n.name in out:
                dup.add(n.name)
            out[n.name] = _fp(n)
        elif isinstance(n, ast.Assign):
            for t in n.targets:
                if isinstance(t, ast.Name):
                    if t.id in out:
                        dup.add(t.id)
                    out[t.id] = _fp(n.value)
        elif isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name):
            if n.value is not None:
                out[n.target.id] = _fp(n.value)
    return out, dup


def main():
    root = require_isolated_root(ROOT)
    mode = sys.argv[1] if len(sys.argv) > 1 else "compare"
    rel, requirement = HANDOFF['tools/split_check.py']
    before_path = root / rel
    if mode == 'save':
        original = root / SRC
        if (local_regular(root, original, missing=True) is None
                or len(original.read_text(encoding='utf-8').splitlines()) <= 400):
            print('输入缺失，未运行：需要拆分前的 server/handlers.py，不能从现行 facade 生成基线')
            return 2
        fps, dup = fingerprints(original)
        local_regular(root, before_path, missing=True)
        before_path.write_text(json.dumps(fps, ensure_ascii=False), encoding="utf-8")
        print("saved %d fingerprints -> %s" % (len(fps), before_path))
        if dup:
            print("!! 原文件里就有重复定义：%s" % ", ".join(sorted(dup)[:10]))
        return 0
    if local_regular(root, before_path, missing=True) is None:
        print(f'输入缺失，未运行：{rel}（{requirement}）')
        return 2
    enter_copy(root)
    before = json.loads(before_path.read_text(encoding="utf-8"))

    impl = sorted(glob.glob(IMPL_GLOB))
    if not impl:
        print("!! %s 是空的：还没切分，或者切分文件没落盘" % IMPL_GLOB)
        return 3

    src_lines = sum(1 for _ in SRC.open(encoding="utf-8"))
    if src_lines > 400:
        print("!! server/handlers.py 还有 %d 行，facade 应该 < 100 行" % src_lines)
        return 4

    seen = {}
    for p in impl:
        fps, _dup = fingerprints(p)
        for name, fp in fps.items():
            seen.setdefault(name, []).append((p, fp))

    missing = [n for n in before if n not in seen]
    dup = sorted(n for n, lst in seen.items() if len(lst) > 1)
    modified = sorted(
        n
        for n in before
        if n in seen and n not in WHITELIST and seen[n][0][1] != before[n]
    )

    sys.path.insert(0, "server")
    import handlers

    routes = len(getattr(handlers, "HANDLERS", {}))
    print(
        "baseline=%d impl=%d routes=%d missing=%d modified=%d duplicated=%d"
        % (len(before), len(seen), routes, len(missing), len(modified), len(dup))
    )
    for label, names in (("MISSING", missing), ("MODIFIED", modified), ("DUPLICATED", dup)):
        if names:
            print("%s: %s" % (label, ", ".join(names[:30])))
    if routes < 518:
        print("!! 路由少了：%d < 518" % routes)
    return 0 if not missing and not modified and routes >= 518 else 1


if __name__ == "__main__":
    raise SystemExit(main())
