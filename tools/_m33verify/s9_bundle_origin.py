# -*- coding: utf-8 -*-
"""S9 复核：核对残留小写 spine 行所属包在官方 full.bak 中的存在情况（只读）。"""
import re
import sys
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


def main():
    _h, sc, lc, _e, _t = load(CDN / "ResConfigLocal")
    _h, sf, lf, _e, _t = load(CDN / "ResConfigLocal.full.bak")

    full_bundles = {}
    full_pks = set()
    for lst, b, r in rows(lf):
        full_bundles.setdefault(tm.norm(b), []).append((lst, r))
        full_pks.add(r.get("pathKey") or "")

    pat = re.compile(r"(?i)^assets/characters/([^/]+)/spine/")
    samples = [
        "character_stephen_dinergate_spine",
        "character_2025anniversay_4_spine",
        "character_fnp9_enemy_spine",
        "character_m887_spine",
        "character_202505activity_ 1_spine",
        "character_newyear2025_deco_c_spine",
    ]
    for s in samples:
        n = tm.norm(s)
        print("=== %s ===" % s)
        print("  full.bak 有该包: %s" % (n in full_bundles))
        if n in full_bundles:
            for lst, r in full_bundles[n][:8]:
                print("    [%s] %s" % (lst, (r.get("pathKey") or "")[:100]))
        # 现役
        cnt = 0
        for lst, b, r in rows(lc):
            if tm.norm(b) == n:
                if cnt < 8:
                    print("    cur[%s] %s" % (lst, (r.get("pathKey") or "")[:100]))
                cnt += 1
        print("  cur 行数=%d" % cnt)

    # 全局：现役每个残留小写 spine 行所属包，full.bak 是否同名包存在
    in_full, not_in_full = 0, 0
    missing_bundles = set()
    for lst, b, r in rows(lc):
        pk = r.get("pathKey") or ""
        if not pat.match(pk) or (pk.startswith("Assets/Characters/") and "/Spine/" in pk):
            continue
        if tm.norm(b) in full_bundles:
            in_full += 1
        else:
            not_in_full += 1
            missing_bundles.add(b)
    print("== 残留小写 spine 行所属包在 full.bak 中的存在情况 ==")
    print("  包在 full.bak 存在（行/键不同）：%d 条" % in_full)
    print("  包在 full.bak 完全不存在：%d 条，包 %d 个" % (not_in_full, len(missing_bundles)))
    for b in sorted(missing_bundles)[:40]:
        print("    %s" % b)

    # 另：full.bak 里这些「包存在」的 spine 行，官方 pathKey 长什么样
    print("== 官方 full.bak 里 character_*_spine 包的 pathKey 大小写分布 ==")
    from collections import Counter
    c = Counter()
    for lst, b, r in rows(lf):
        if re.search(r"(?i)character.*spine$", b):
            pk = r.get("pathKey") or ""
            segs = pk.split("/")
            c["/".join(segs[:3]) if len(segs) >= 3 else pk] += 1
    for k, v in sorted(c.items())[:40]:
        print("  %-40s %d" % (k, v))


if __name__ == "__main__":
    main()
