# -*- coding: utf-8 -*-
"""S9 复核：全清单 spine pathKey 大小写扫描（只读，不落盘）。

用法：
  python tools/_m33verify/s9_manifest_scan.py            # 摘要
  python tools/_m33verify/s9_manifest_scan.py --dump bad.txt
"""
import argparse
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

SHELL = ROOT / "server" / "data" / "cdn" / "ResConfigLocal"


def load_manifest(path):
    env = UnityPy.load(str(path))
    try:
        for o in env.objects:
            if o.type.name != "MonoBehaviour":
                continue
            return tm.parse(o.get_raw_data())
    finally:
        del env
    raise SystemExit("清单壳里没有 MonoBehaviour(ResData)")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dump")
    a = ap.parse_args()

    _h, sc, lists, _enc, _t = load_manifest(SHELL)
    print("resVison=%s" % sc.get("resVison"))

    pat = re.compile(r"(?i)^assets/characters/([^/]+)/spine/")
    total_rows = 0
    hits = []            # (list, bundle, pathKey)
    dir_variants = collections.defaultdict(collections.Counter)  # char -> Counter(case variant)
    seg_variants = collections.Counter()
    for lst in ("Base", "Add"):
        for it in lists[lst]:
            for r in it.get("assetAllRes") or []:
                pk = r.get("pathKey") or ""
                if not pk:
                    continue
                total_rows += 1
                m = pat.match(pk)
                if not m:
                    continue
                hits.append((lst, it.get("assetBundleName") or "", pk))
                segs = pk.split("/")
                seg_variants["/".join(segs[:2])] += 1
                seg_variants["/".join(segs[:3])] += 1
                dir_variants[m.group(1)][pk] += 0
                # 记录该 char 目录出现的实际大小写
                dir_variants[m.group(1)][segs[2]] += 1

    print("清单行总数 %d；命中 assets/characters/*/spine 的 pathKey 行 %d 条" % (total_rows, len(hits)))
    print("== 前 2/3 段大小写分布 ==")
    for k, v in sorted(seg_variants.items()):
        print("  %-28s %d" % (k, v))

    print("== 每个角色目录段的实际大小写（前 40） ==")
    for ch in sorted(dir_variants)[:40]:
        print("  %-14s %s" % (ch, dict(dir_variants[ch])))

    bad = [h for h in hits if not h[2].startswith("Assets/Characters/")
           or "/Spine/" not in h[2]]
    print("== 三段大小写不规范的残留：%d 条 ==" % len(bad))
    for lst, b, pk in bad[:200]:
        print("  [%s] %s\n      %s" % (lst, b[:70], pk))
    if len(bad) > 200:
        print("  ... 还有 %d 条" % (len(bad) - 200))
    if a.dump:
        Path(a.dump).write_text("\n".join("%s\t%s\t%s" % x for x in bad), encoding="utf-8")
        print("明细 -> %s" % a.dump)


if __name__ == "__main__":
    main()
