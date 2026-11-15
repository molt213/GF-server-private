# -*- coding: utf-8 -*-
"""S9 复核：按关键字 dump 清单行（包名/pathKey 子串，忽略大小写）。只读。

用法：
  python tools/_m33verify/s9_query.py --grep m1895
  python tools/_m33verify/s9_query.py --grep m1895 --manifest <清单路径>
"""
import argparse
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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--grep", required=True)
    ap.add_argument("--manifest", default=str(CDN / "ResConfigLocal"))
    ap.add_argument("--limit", type=int, default=400)
    a = ap.parse_args()

    _h, sc, lists, _e, _t = load(a.manifest)
    print("manifest=%s resVison=%s" % (Path(a.manifest).name, sc.get("resVison")))
    g = a.grep.lower()
    n = 0
    for lst in ("Base", "Add"):
        for it in lists[lst]:
            b = it.get("assetBundleName") or ""
            rs = it.get("assetAllRes") or []
            hit_b = g in b.lower()
            for r in rs:
                pk = r.get("pathKey") or ""
                if hit_b or g in pk.lower():
                    if n < a.limit:
                        print("[%s] %-42s hash=%-12s hasCodes=%s\n      %s"
                              % (lst, b[:42], r.get("hashCode"),
                                 r.get("hasCodes"), pk))
                    n += 1
    print("== 命中 %d 行 ==" % n)


if __name__ == "__main__":
    main()
