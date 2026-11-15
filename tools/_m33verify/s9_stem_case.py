# -*- coding: utf-8 -*-
"""S9 复核④（补充）：被改包的「枪名段」大小写 vs 同枪 Base 包行。只读。

对 5 个抽样 token 的枪名 stem（M500/M1895/Type64-AR/06TypeSMG/Ak5），
在清单里找 /Characters/<stem>/ 的行（应来自该枪的 Base 包），比对大小写。
"""
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

BASE = Path(__file__).resolve().parent
TOOLS = BASE.parent
ROOT = TOOLS.parent
sys.path.insert(0, str(TOOLS))
import trim_manifest as tm  # noqa: E402
import UnityPy  # noqa: E402

CDN = ROOT / "server" / "data" / "cdn"


def load(path):
    env = UnityPy.load(str(path))
    try:
        for o in env.objects:
            if o.type.name != "MonoBehaviour":
                continue
            return tm.parse(o.get_raw_data())
    finally:
        del env
    raise SystemExit("no ResData in %s" % path)


def main():
    stems = ["M500", "M1895", "Type64-AR", "06TypeSMG", "Ak5"]
    _h, sc, lc, _e, _t = load(CDN / "ResConfigLocal")
    _h, sf, lf, _e, _t = load(CDN / "ResConfigLocal.full.bak")
    cur = []
    for lst in ("Base", "Add"):
        for it in lists_of(lc, lst):
            for r in it.get("assetAllRes") or []:
                cur.append((lst, it.get("assetBundleName") or "", r.get("pathKey") or ""))
    full_pks = []
    for lst in ("Base", "Add"):
        for it in lists_of(lf, lst):
            for r in it.get("assetAllRes") or []:
                full_pks.append(r.get("pathKey") or "")

    for s in stems:
        print("\n===== stem=%s =====" % s)
        pat = re.compile(r"/Characters/([^/]+)/", re.I)
        v = Counter()
        where = defaultdict(list)
        for lst, b, pk in cur:
            m = pat.search(pk)
            if not m:
                continue
            if tm.norm(m.group(1)).startswith(tm.norm(s)):
                v[m.group(1)] += 1
                where[m.group(1)].append((lst, b, pk))
        print("  现役清单 /Characters/<...>/ 里以该 stem 开头的写法：%s" % dict(v))
        for k, lst_ in v.most_common(3):
            ex = where[k][:2]
            print("    %-20s x%d 例：[%s] %s" % (k, lst_, ex[0][0], ex[0][2]))
        # 官方 full.bak
        fv = Counter()
        for pk in full_pks:
            m = pat.search(pk)
            if m and tm.norm(m.group(1)).startswith(tm.norm(s)):
                fv[m.group(1)] += 1
        print("  官方 full.bak 里同 stem 的写法：%s" % dict(fv))


def lists_of(lists, lst):
    return lists[lst]


if __name__ == "__main__":
    main()
