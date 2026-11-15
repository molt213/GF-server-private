"""按「行内容/列数」在 tables2 里定位某张表。

用法:
  python find_tbl.py --ncols 14 --idval 87 --want 1,1
      # 找 ncols=14 且 id==87 的行里，第 1 列 == 1 的表
  python find_tbl.py --ncols 13 --sample
"""
import glob
import json
import os
import sys

BASE = r"D:\claude\gf\gfport\port\out\stc\tables2"

ncols = int(sys.argv[sys.argv.index("--ncols") + 1]) if "--ncols" in sys.argv else None
idval = int(sys.argv[sys.argv.index("--idval") + 1]) if "--idval" in sys.argv else None
want = None
if "--want" in sys.argv:
    want = [int(x) for x in sys.argv[sys.argv.index("--want") + 1].split(",")]
sample = "--sample" in sys.argv

for p in sorted(glob.glob(os.path.join(BASE, "5*.json"))):
    try:
        with open(p, encoding="utf-8") as f:
            d = json.load(f)
    except Exception:  # noqa: BLE001
        continue
    if not isinstance(d, dict) or "rows" not in d:
        continue
    if ncols is not None and d.get("ncols") != ncols:
        continue
    rows = d["rows"]
    if idval is not None:
        sel = [r for r in rows if isinstance(r, list) and r and r[0] == idval]
        if not sel:
            continue
        r = sel[0]
        ok = True
        for i, v in enumerate(want or []):
            if i >= len(r) or r[i] != v:
                ok = False
                break
        if not ok:
            continue
        print("%s nrows=%s ncols=%s types=%s"
              % (os.path.basename(p).split(".")[0], d.get("nrows"), d.get("ncols"),
                 d.get("col_types")))
        print("   id=%s row: %s" % (idval, json.dumps(r, ensure_ascii=False)[:300]))
        for r2 in rows[:2]:
            print("     ", json.dumps(r2, ensure_ascii=False)[:300])
    else:
        print("%s nrows=%s ncols=%s types=%s"
              % (os.path.basename(p).split(".")[0], d.get("nrows"), d.get("ncols"),
                 d.get("col_types")))
        if sample:
            for r2 in rows[:2]:
                print("     ", json.dumps(r2, ensure_ascii=False)[:300])
