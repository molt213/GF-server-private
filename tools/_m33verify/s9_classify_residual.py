# -*- coding: utf-8 -*-
"""S9 复核：现役清单里残留小写 spine pathKey 的「官方 vs 自补」分类（只读）。

判定口径：
  - 官方：该 (norm(abName), hashCode) 行在 ResConfigLocal.full.bak（未裁剪全量官方清单）里
          存在，且 pathKey 与现役一致（小写照旧 = 官方原样）。
  - 自补：full.bak 里没有这一行（或 pathKey 不同）→ 是本项目自己补/改出来的行。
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
    print("现役 resVison=%s" % sc.get("resVison"))
    print("full.bak resVison=%s" % sf.get("resVison"))

    full_key = {}
    for _lst, b, r in rows(lf):
        full_key[(tm.norm(b), str(r.get("hashCode") or ""))] = r.get("pathKey") or ""
    print("full.bak 行数=%d" % len(full_key))

    pat = re.compile(r"(?i)^assets/characters/([^/]+)/spine/")
    official, selfadded = [], []
    for lst, b, r in rows(lc):
        pk = r.get("pathKey") or ""
        if not pat.match(pk):
            continue
        if pk.startswith("Assets/Characters/") and "/Spine/" in pk:
            continue
        k = (tm.norm(b), str(r.get("hashCode") or ""))
        if k in full_key and full_key[k] == pk:
            official.append((lst, b, pk))
        else:
            selfadded.append((lst, b, pk, full_key.get(k, "<full.bak 无此行>")))

    print("== 残留小写 spine 行分类 ==")
    print("  官方原样（full.bak 同键同 pathKey）：%d 条" % len(official))
    print("  自补/被改（full.bak 无或不同）：%d 条" % len(selfadded))
    print("  官方残留涉及包 %d 个：%s" % (len({b for _l, b, _p in official}),
                                        sorted({b for _l, b, _p in official})[:25]))
    print("  自补残留涉及包 %d 个：%s" % (len({b for _l, b, _p, _x in selfadded}),
                                        sorted({b for _l, b, _p, _x in selfadded})[:40]))
    print("== 自补残留明细（全部，最多 120） ==")
    for lst, b, pk, fp in selfadded[:120]:
        print("  [%s] %-50s %s\n        full.bak: %s" % (lst, b[:50], pk, fp))
    print("== 官方残留样例（前 20） ==")
    for lst, b, pk in official[:20]:
        print("  [%s] %-50s %s" % (lst, b[:50], pk))

    # 顺带：官方清单里「官方 spine 行」的大小写分布，看官方自己是否混用
    seg = collections.Counter()
    for _lst, b, r in rows(lf):
        pk = r.get("pathKey") or ""
        if not pat.match(pk):
            continue
        seg["/".join(pk.split("/")[:3])] += 1
    print("== full.bak 里 assets/characters/*/spine 前 3 段大小写分布 ==")
    for k, v in sorted(seg.items()):
        print("  %-30s %d" % (k, v))


if __name__ == "__main__":
    main()
