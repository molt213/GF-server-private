# -*- coding: utf-8 -*-
"""S9 复核：spine 包 pathKey 的「目录段大小写」与清单内同角色其它行对照（只读）。

对每个（被改的 / 残留的）character_*_spine 包：
  - 取它 pathKey 的 /Characters/<dir>/ 段
  - 在整张清单里找 /Characters/<norm(dir)>/ 的其它行，统计大小写变体
  - 若存在与官方（Base 列表）一致的大小写模板，却被改包用了别的写法 → 报 MISMATCH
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


def rows(lists):
    for lst in ("Base", "Add"):
        for it in lists[lst]:
            for r in it.get("assetAllRes") or []:
                yield lst, it.get("assetBundleName") or "", r


DIRPAT = re.compile(r"/Characters/([^/]+)/", re.I)


def main():
    _h, sc, lc, _e, _t = load(CDN / "ResConfigLocal")
    _h, sf, lf, _e, _t = load(CDN / "ResConfigLocal.full.bak")
    _h, sp, lp, _e, _t = load(CDN / "ResConfigLocal.pre_recase_spine.bak")

    # dir 变体表：norm(dir) -> {case: Counter(list, bundle)}
    variants = defaultdict(Counter)
    base_variants = defaultdict(Counter)
    for lst, b, r in rows(lc):
        pk = r.get("pathKey") or ""
        m = DIRPAT.search(pk)
        if m:
            variants[tm.norm(m.group(1))][m.group(1)] += 1
            if lst == "Base":
                base_variants[tm.norm(m.group(1))][m.group(1)] += 1

    # 被改包
    pre_by_bundle = defaultdict(list)
    for lst, b, r in rows(lp):
        pre_by_bundle[tm.norm(b)].append(r)
    cur_by_bundle = defaultdict(list)
    for lst, b, r in rows(lc):
        cur_by_bundle[tm.norm(b)].append(r)

    fixed = {}
    for n, rs in cur_by_bundle.items():
        prs = pre_by_bundle.get(n)
        if not prs:
            continue
        pmap = {str(x.get("hashCode") or ""): (x.get("pathKey") or "") for x in prs}
        for r in rs:
            h = str(r.get("hashCode") or "")
            if h in pmap and pmap[h] != (r.get("pathKey") or ""):
                fixed[n] = True
                break

    print("== 被改包 %d 个：目录段大小写 vs 清单内其它同角色行 ==" % len(fixed))
    bad = 0
    for n in sorted(fixed):
        dirs = set()
        for r in cur_by_bundle[n]:
            m = DIRPAT.search(r.get("pathKey") or "")
            if m:
                dirs.add(m.group(1))
        for d in dirs:
            vs = variants.get(tm.norm(d), Counter())
            other = {k: v for k, v in vs.items() if k != d}
            flag = ""
            if other:
                # 清单里同角色还有别的写法 → 说明有模板可用，检查是否一致
                best = vs.most_common(1)[0][0]
                if best != d:
                    flag = "  <== MISMATCH（清单内更常见写法=%s）" % best
                    bad += 1
            print("  %-40s dir=%-22s 变体=%s%s" % (n[:40], d, dict(vs), flag))
    print("  → 与清单内其它行不一致的：%d 个" % bad)

    print()
    print("== 残留小写 spine 包（自补）中，是否存在大小写模板 ==")
    pat = re.compile(r"(?i)^assets/characters/([^/]+)/spine/")
    res = defaultdict(set)
    for lst, b, r in rows(lc):
        pk = r.get("pathKey") or ""
        if not pat.match(pk) or (pk.startswith("Assets/Characters/") and "/Spine/" in pk):
            continue
        m = DIRPAT.search(pk)
        res[tm.norm(b)].add(m.group(1) if m else "?")
    have_tpl, no_tpl = [], []
    for n, dirs in sorted(res.items()):
        tpl = set()
        for d in dirs:
            for k in variants.get(tm.norm(d), {}):
                if k != d and k[0].isupper():
                    tpl.add((d, k))
        if tpl:
            have_tpl.append((n, tpl))
        else:
            no_tpl.append((n, dirs))
    print("  有「大写模板」可用却仍是小写的包：%d 个" % len(have_tpl))
    for n, tpl in have_tpl[:50]:
        print("    %-44s %s" % (n[:44], sorted(tpl)[:4]))
    print("  清单里完全没有该角色大写写法的包：%d 个" % len(no_tpl))
    for n, dirs in no_tpl[:50]:
        print("    %-44s dir=%s" % (n[:44], sorted(dirs)))


if __name__ == "__main__":
    main()
