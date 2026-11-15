# -*- coding: utf-8 -*-
"""S9 复核①：残留小写 spine 行的完整清单 + 大小写模板可得性。只读。

输出（stdout 与 --out 文件）：
  - 每个残留包：行数、dir、是否在官方 full.bak、包外是否有该 dir 的「非小写」写法
"""
import argparse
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
    ap = argparse.ArgumentParser()
    ap.add_argument("--out")
    a = ap.parse_args()
    lines = []

    def P(s=""):
        print(s)
        lines.append(s)

    _h, sc, lc, _e, _t = load(CDN / "ResConfigLocal")
    _h, sf, lf, _e, _t = load(CDN / "ResConfigLocal.full.bak")

    cur = []
    for lst in ("Base", "Add"):
        for it in lc[lst]:
            for r in it.get("assetAllRes") or []:
                cur.append((lst, it.get("assetBundleName") or "", r.get("pathKey") or ""))
    full_keys = set()
    for lst in ("Base", "Add"):
        for it in lf[lst]:
            for r in it.get("assetAllRes") or []:
                full_keys.add((tm.norm(it.get("assetBundleName") or ""),
                               str(r.get("hashCode") or "")))

    pat = re.compile(r"(?i)^assets/characters/([^/]+)/spine/")
    res = defaultdict(list)
    for lst, b, pk in cur:
        m = pat.match(pk)
        if not m:
            continue
        if pk.startswith("Assets/Characters/") and "/Spine/" in pk:
            continue
        res[b].append((lst, pk, m.group(1)))

    P("resVison=%s 残留包 %d 个 / 行 %d 条" % (sc.get("resVison"), len(res),
                                             sum(len(v) for v in res.values())))
    tpl_yes, tpl_no = [], []
    for b, rows in sorted(res.items()):
        dirs = sorted({d for _l, _p, d in rows})
        d = dirs[0]
        variants = Counter()
        for lst, bb, pk in cur:
            if bb == b:
                continue
            for m in re.finditer(re.escape(d), pk, re.I):
                variants[m.group(0)] += 1
        row = "%-44s 行=%2d dir=%-24s 包外写法=%s" % (
            b[:44], len(rows), d,
            dict(variants) if variants else "（无）")
        if variants:
            tpl_yes.append(row)
        else:
            tpl_no.append(row)
    P("\n== A. 包外存在该 dir 的其它写法（可推真大小写）：%d 个 ==" % len(tpl_yes))
    for r in tpl_yes:
        P("  " + r)
    P("\n== B. 包外找不到该 dir（无模板）：%d 个 ==" % len(tpl_no))
    for r in tpl_no:
        P("  " + r)

    # 官方残留
    off = []
    for lst, b, pk in cur:
        m = pat.match(pk)
        if not m:
            continue
        if pk.startswith("Assets/Characters/") and "/Spine/" in pk:
            continue
        if tm.norm(b) in {tm.norm(x[0]) for x in full_keys}:
            off.append((lst, b, pk))
    P("\n== C. 官方 full.bak 里同包存在的残留（官方原样小写）：%d 条 ==" % len(off))
    for lst, b, pk in off[:40]:
        P("  [%s] %-40s %s" % (lst, b[:40], pk))

    if a.out:
        Path(a.out).write_text("\n".join(lines), encoding="utf-8")
        print("\n-> %s" % a.out)


if __name__ == "__main__":
    main()
