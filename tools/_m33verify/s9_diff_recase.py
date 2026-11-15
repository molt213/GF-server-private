# -*- coding: utf-8 -*-
"""S9 复核：pre_recase_spine.bak vs 现役清单 pathKey 差异（只读）。

输出：
  1) 两版清单行数 / resVison
  2) pathKey 发生变化的行数、涉及包数（abName 去重）
  3) 变化明细样例
  4) 现役清单里「仍是小写 assets/characters/*/spine」的残留行，
     并给出该行在 pre 版里的 pathKey（判断是否为本次修复的目标行）
"""
import collections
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
CUR = CDN / "ResConfigLocal"
PRE = CDN / "ResConfigLocal.pre_recase_spine.bak"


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
    out = []
    for lst in ("Base", "Add"):
        for it in lists[lst]:
            for r in it.get("assetAllRes") or []:
                out.append((lst, it.get("assetBundleName") or "", r))
    return out


def key(bundle, r):
    # 行身份：包名 + 行内 hashCode（同包内唯一）
    return (tm.norm(bundle), str(r.get("hashCode") or ""))


def main():
    _h, sc_c, lc, _e, _t = load(CUR)
    _h, sc_p, lp, _e, _t = load(PRE)
    rc, rp = rows(lc), rows(lp)
    print("现役 resVison=%s 行数=%d" % (sc_c.get("resVison"), len(rc)))
    print("前像 resVison=%s 行数=%d" % (sc_p.get("resVison"), len(rp)))

    pre_map = {}
    for lst, b, r in rp:
        pre_map[key(b, r)] = r
    cur_map = {}
    for lst, b, r in rc:
        cur_map[key(b, r)] = r

    changed = []
    for k, r in cur_map.items():
        p = pre_map.get(k)
        if p is None:
            continue
        pk_c = r.get("pathKey") or ""
        pk_p = p.get("pathKey") or ""
        if pk_c != pk_p:
            changed.append((k[0], k[1], pk_p, pk_c))

    print("== pathKey 有变化且两版都存在的行：%d 条，涉及包 %d 个 =="
          % (len(changed), len({c[0] for c in changed})))
    for c in changed[:15]:
        print("  [%s]\n    %s\n -> %s" % (c[0][:60], c[2], c[3]))
    if len(changed) > 15:
        print("  ... 共 %d 条" % len(changed))

    added = [k for k in cur_map if k not in pre_map]
    removed = [k for k in pre_map if k not in cur_map]
    print("== 新增行 %d 条；消失行 %d 条 ==" % (len(added), len(removed)))
    for k in added[:10]:
        print("  + [%s] %s" % (k[0][:60], (cur_map[k].get("pathKey") or "")[:90]))
    for k in removed[:10]:
        print("  - [%s] %s" % (k[0][:60], (pre_map[k].get("pathKey") or "")[:90]))

    # 残留小写 spine 行
    pat = re.compile(r"(?i)^assets/characters/([^/]+)/spine/")
    bad = []
    for lst, b, r in rc:
        pk = r.get("pathKey") or ""
        if not pat.match(pk):
            continue
        if pk.startswith("Assets/Characters/") and "/Spine/" in pk:
            continue
        bad.append((lst, b, pk, r.get("hashCode")))
    print("== 现役清单残留小写 spine 行：%d 条 ==" % len(bad))
    cnt_by_bundle = collections.Counter(b for _l, b, _p, _h in bad)
    print("   涉及包 %d 个（前 20：%s）" % (len(cnt_by_bundle), list(cnt_by_bundle)[:20]))
    still_low_in_pre = 0
    for lst, b, pk, h in bad:
        p = pre_map.get((tm.norm(b), str(h)))
        pk_p = (p.get("pathKey") or "") if p else None
        if pk_p == pk:
            still_low_in_pre += 1
    print("   其中前像里 pathKey 完全相同（说明本次修复未触及）：%d / %d"
          % (still_low_in_pre, len(bad)))
    print("== 明细（前 60，含前像对照） ==")
    for lst, b, pk, h in bad[:60]:
        p = pre_map.get((tm.norm(b), str(h)))
        pk_p = (p.get("pathKey") or "") if p else "<前像无此行>"
        same = "SAME" if pk_p == pk else "DIFF"
        print("  [%s] %s\n    cur: %s\n    pre: %s (%s)" % (lst, b[:60], pk, pk_p, same))


if __name__ == "__main__":
    main()
