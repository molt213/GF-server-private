# -*- coding: utf-8 -*-
"""S9 复核④：抽 5 个被改包，比对 pathKey 里角色段大小写与清单内其它位置出现的同串大小写。只读。

对每个 token（如 m500_11308），把清单里所有含该 token（忽略大小写）的 pathKey 收集起来，
按「命中的实际写法」分组统计 —— 被改包用的写法若与其它位置一致即算通过。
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
    tokens = sys.argv[1:] or ["m500_11308", "m1895_11407", "type64-ar_11701",
                              "06typesmg_30026", "ak5_11306"]
    _h, sc, lists, _e, _t = load(CDN / "ResConfigLocal")
    allrows = []
    for lst in ("Base", "Add"):
        for it in lists[lst]:
            for r in it.get("assetAllRes") or []:
                allrows.append((lst, it.get("assetBundleName") or "",
                                r.get("pathKey") or ""))
    print("resVison=%s 总行数=%d" % (sc.get("resVison"), len(allrows)))

    for t in tokens:
        print("\n================ token=%s ================" % t)
        # 被改包（含该 token 的 spine 包）
        variants = Counter()
        where = defaultdict(list)
        for lst, b, pk in allrows:
            m = re.search(re.escape(t), pk, re.I)
            if not m:
                continue
            variants[m.group(0)] += 1
            where[m.group(0)].append((lst, b, pk))
        print("  清单内出现写法：%s" % dict(variants))
        for v, cnt in variants.most_common():
            ex = where[v][:3]
            print("    %-24s x%d  例：" % (v, cnt))
            for lst, b, pk in ex:
                print("        [%s] %-38s %s" % (lst, b[:38], pk))
        # 该 token 的 spine 包行
        print("  -- 该 token 的 spine 包行 --")
        for lst, b, pk in allrows:
            if re.search(re.escape(t), b, re.I) and "spine" in b.lower():
                print("        [%s] %-38s %s" % (lst, b[:38], pk))


if __name__ == "__main__":
    main()
