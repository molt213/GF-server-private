# -*- coding: utf-8 -*-
"""S9 修复前分析 2（只读）：为 20 个「R 前缀」目录找正确大小写。

用法: python tools/_s9_dir_probe.py
在现役清单 + 官方 full.bak（若存在）里按 dir（忽略大小写）找所有拼写样本。
"""
import collections
import re
import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
ROOT = TOOLS.parent
sys.path.insert(0, str(TOOLS))
import trim_manifest as tm  # noqa: E402
import UnityPy  # noqa: E402

CDN = ROOT / "server" / "data" / "cdn"

DIRS = ["93r", "chiappatriplecrown", "ef88", "hecateii", "hipointc9", "hti",
        "ia2", "lr300", "m&p9", "m887", "maxim9", "mini14", "mx4storm",
        "rexalpha", "ssgm1", "tt33mod", "type53", "unica6", "wz63", "xcr"]


def rows_of(path):
    env = UnityPy.load(str(path))
    out = []
    for o in env.objects:
        if o.type.name != "MonoBehaviour":
            continue
        head, sc, lists, enc, tail = tm.parse(o.get_raw_data())
        out.append((sc["resVison"], lists))
        break
    del env
    return out[0] if out else (None, None)


def probe(name, path):
    rv, lists = rows_of(path)
    print("\n== %s resVison=%s" % (name, rv))
    if not lists:
        print("   <读不到>")
        return
    for d in DIRS:
        hits = collections.Counter()
        for lst in ("passivity", "Base", "Add", "JP", "CN"):
            for it in lists[lst]:
                for r in it.get("assetAllRes") or []:
                    pk = r.get("pathKey") or ""
                    res = r.get("resName") or ""
                    for s in (pk, res):
                        for seg in re.split(r"[/\\]", s):
                            if seg.lower() == d.lower():
                                hits[seg] += 1
        if hits:
            print("   %-20s %s" % (d, dict(hits.most_common(5))))
        else:
            print("   %-20s -" % d)


probe("现役 ResConfigLocal", CDN / "ResConfigLocal")
for cand in ("ResConfigLocal.full.bak", "ResConfigLocal.fulltrimmed.bak"):
    p = CDN / cand
    if p.exists():
        probe(cand, p)
