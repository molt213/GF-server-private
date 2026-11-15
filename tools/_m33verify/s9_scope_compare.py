# -*- coding: utf-8 -*-
"""S9 复核：被改的 61 个包 vs 残留小写行的 76 个包，来源对照（只读）。"""
import re
import sys
from collections import Counter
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
    _h, sp, lp, _e, _t = load(CDN / "ResConfigLocal.pre_recase_spine.bak")

    full_bundles = {tm.norm(b) for _l, b, _r in rows(lf)}
    full_pks = {(r.get("pathKey") or "") for _l, _b, r in rows(lf)}
    full_pks_low = {(r.get("pathKey") or "").lower() for _l, _b, r in rows(lf)}

    pre_rows = {}
    for lst, b, r in rows(lp):
        pre_rows.setdefault(tm.norm(b), []).append(r)

    # 找出被改的包
    fixed_bundles = Counter()
    for lst, b, r in rows(lc):
        n = tm.norm(b)
        prs = pre_rows.get(n)
        if not prs:
            continue
        for pr in prs:
            if str(pr.get("hashCode") or "") != str(r.get("hashCode") or ""):
                continue
            if (pr.get("pathKey") or "") != (r.get("pathKey") or ""):
                fixed_bundles[b] += 1
            break

    print("== 被改包 %d 个，共 %d 行 ==" % (len(fixed_bundles), sum(fixed_bundles.values())))
    print("  其中包名在官方 full.bak 里存在：%d 个"
          % sum(1 for b in fixed_bundles if tm.norm(b) in full_bundles))
    for b, c in sorted(fixed_bundles.items()):
        inb = "OFFICIAL-PKG" if tm.norm(b) in full_bundles else "SELF-ADDED"
        print("  %-46s %3d 行  %s" % (b, c, inb))

    print()
    print("== 残留小写 spine 行（自补）的包，是否在官方 full.bak ==")
    pat = re.compile(r"(?i)^assets/characters/([^/]+)/spine/")
    res_bundles = Counter()
    for lst, b, r in rows(lc):
        pk = r.get("pathKey") or ""
        if not pat.match(pk) or (pk.startswith("Assets/Characters/") and "/Spine/" in pk):
            continue
        if tm.norm(b) in full_bundles:
            continue
        res_bundles[b] += 1
    print("  自补残留包 %d 个，共 %d 行" % (len(res_bundles), sum(res_bundles.values())))

    # 这些残留行在 full.bak 里是否存在「同 pathKey（忽略大小写）」
    hit_low = 0
    for lst, b, r in rows(lc):
        pk = r.get("pathKey") or ""
        if not pat.match(pk) or (pk.startswith("Assets/Characters/") and "/Spine/" in pk):
            continue
        if tm.norm(b) in full_bundles:
            continue
        if pk in full_pks:
            hit_low += 1
        elif pk.lower() in full_pks_low:
            hit_low += 1
    print("  残留自补行中，其 pathKey（忽略大小写）在官方 full.bak 里也出现过的：%d 条" % hit_low)

    # 被改包的「同枪 Base 包」是否存在（模板可得性）
    print()
    print("== 被改包 vs 残留包：是否有对应角色 Base 包（提供大小写真值） ==")

    def base_exists(bundle_name):
        m = re.match(r"(?i)^character_?([a-z0-9&_\-]+?)_?\d*_?spine$", bundle_name)
        return m.group(1) if m else None

    all_bundles_norm = {}
    for lst, b, r in rows(lc):
        all_bundles_norm.setdefault(tm.norm(b), b)

    fixed_tok = []
    for b in fixed_bundles:
        m = re.match(r"(?i)^character(.+?)spine$", b)
        fixed_tok.append((b, m.group(1) if m else "?"))
    res_tok = []
    for b in res_bundles:
        m = re.match(r"(?i)^character_(.+)_spine$", b)
        res_tok.append((b, m.group(1) if m else "?"))

    print("  被改包 token 样例：%s" % [t for _b, t in fixed_tok[:15]])
    print("  残留包 token 样例：%s" % [t for _b, t in res_tok[:15]])

    # 检查 token 对应的 character_<token> 包是否存在
    def has_gun_pkg(tok):
        for cand in ("character_" + tok.lower(), "character" + tok.lower()):
            if tm.norm(cand) in all_bundles_norm:
                return cand
        return None

    miss_fixed = [(b, t) for b, t in fixed_tok if not has_gun_pkg(t)]
    miss_res = [(b, t) for b, t in res_tok if not has_gun_pkg(t)]
    print("  被改包中找不到同枪 Base 包（character_<token>）的：%d/%d" % (len(miss_fixed), len(fixed_tok)))
    for b, t in miss_fixed[:20]:
        print("     %s (token=%s)" % (b, t))
    print("  残留包中找不到同枪 Base 包的：%d/%d" % (len(miss_res), len(res_tok)))
    for b, t in miss_res[:20]:
        print("     %s (token=%s)" % (b, t))


if __name__ == "__main__":
    main()
