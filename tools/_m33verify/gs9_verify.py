# -*- coding: utf-8 -*-
"""S9 修复后自检：清单 pathKey 大小写改动范围与残留（只读）。

用法: python tools/_m33verify/gs9_verify.py
对照 server/data/cdn/ResConfigLocal.pre_spinecase2.bak（改动前，resVison 190191）。
"""
import re
import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parent.parent
ROOT = TOOLS.parent
sys.path.insert(0, str(TOOLS))
import trim_manifest as tm  # noqa: E402
import UnityPy  # noqa: E402

CDN = ROOT / "server" / "data" / "cdn"
NOW = CDN / "ResConfigLocal"
OLD = CDN / "ResConfigLocal.pre_spinecase2.bak"

BAD_LOWER = re.compile(r"^assets/characters/[^/]+/spine/", re.I)
# 注意：官方 88 行是 Assets/Characters/<Dir>/spine/（只 spine 小写），
# 复核口径是「大小写不敏感匹配 assets/characters/*/spine 但不是全规范写法」。
OK_FULL = re.compile(r"^Assets/Characters/[^/]+/Spine/")


def rows(path):
    env = UnityPy.load(str(path))
    for o in env.objects:
        if o.type.name != "MonoBehaviour":
            continue
        head, sc, lists, enc, tail = tm.parse(o.get_raw_data())
        out = []
        for lst in ("passivity", "Base", "Add", "JP", "CN"):
            for it in lists[lst]:
                for r in it.get("assetAllRes") or []:
                    out.append((lst, it.get("assetBundleName"), r))
        del env
        return sc["resVison"], out
    raise SystemExit("no ResData")


ok = 0
fail = []


def check(name, cond, extra=""):
    global ok
    if cond:
        ok += 1
        print("  PASS  %s %s" % (name, extra))
    else:
        fail.append(name)
        print("  FAIL  %s %s" % (name, extra))


rv_now, rows_now = rows(NOW)
rv_old, rows_old = rows(OLD)
check("resVison 190191 -> 190192", (rv_old, rv_now) == ("190191", "190192"),
      "%s -> %s" % (rv_old, rv_now))
check("行数不变", len(rows_now) == len(rows_old),
      "%d vs %d" % (len(rows_now), len(rows_old)))

# 1) 改动范围：逐 (包, resName, hashCode) 比 pathKey
key = lambda t: (t[1], t[2].get("resName"), t[2].get("hashCode"))
old_map = {key(t): t[2]["pathKey"] for t in rows_old}
changed = []
for lst, abn, r in rows_now:
    pk_old = old_map.get(key((lst, abn, r)))
    if pk_old is not None and pk_old != r["pathKey"]:
        changed.append((abn, pk_old, r["pathKey"]))
check("pathKey 改动 528 行", len(changed) == 528, repr(len(changed)))
bad_shape = [c for c in changed
             if not (BAD_LOWER.match(c[1]) and OK_FULL.match(c[2]))
             or c[1].lower() != c[2].lower()]
check("改动形状全部是 assets/…/spine -> Assets/…/Spine（仅大小写）",
      not bad_shape, repr(bad_shape[:3]))
abns_changed = {c[0] for c in changed}
check("涉及 76 个包", len(abns_changed) == 76, repr(len(abns_changed)))

# 2) 残留：只应剩官方 11 包 / 88 行（dir CamelCase、spine 小写）
resid = [(ls, abn, r) for ls, abn, r in rows_now
         if BAD_LOWER.match(r.get("pathKey") or "")
         and not OK_FULL.match(r.get("pathKey") or "")]
resid_pkgs = {r[1] for r in resid}
check("残留 88 行", len(resid) == 88, repr(len(resid)))
check("残留在 11 个官方包内", len(resid_pkgs) == 11, repr(sorted(resid_pkgs)))
check("残留行保留官方写法（/spine/ 小写，含官方小写目录名 unknown/tanuki 等）",
      all("/spine/" in (r[2]["pathKey"] or "") for r in resid),
      repr([r[2]["pathKey"] for r in resid[:3]]))

# 3) 官方 11 包与 full.bak 同键同 pathKey（不该被我们改动）
FULL = CDN / "ResConfigLocal.full.bak"
if FULL.exists():
    rv_full, rows_full = rows(FULL)
    full_map = {key(t): t[2]["pathKey"] for t in rows_full}
    same = [r for r in resid
            if full_map.get(key(r)) == r[2]["pathKey"]]
    check("残留行与 full.bak 逐键逐 pathKey 相同", len(same) == len(resid),
          "%d/%d" % (len(same), len(resid)))
else:
    print("  (full.bak 不存在，跳过对照)")

# 4) 改动后的 76 包全部符合 /Spine/
bad = [c for c in changed if not OK_FULL.match(c[2])]
check("76 包改写后全部 /Spine/", not bad, repr(bad[:3]))

print("\n结果: %d PASS / %d FAIL %s" % (ok, len(fail), fail if fail else ""))
sys.exit(1 if fail else 0)
