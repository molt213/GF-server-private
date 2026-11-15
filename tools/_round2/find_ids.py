"""在 tables2 里找「id 集合包含给定值」的表（低内存：逐表 json 读、只看 id 列）。

用法: python find_ids.py 87 91 121 --limit 12
"""
import glob
import json
import os
import sys

BASE = r"D:\claude\gf\gfport\port\out\stc\tables2"
args = [a for a in sys.argv[1:] if not a.startswith("--")]
want = set(int(a) for a in args)
lim = int(sys.argv[sys.argv.index("--limit") + 1]) if "--limit" in sys.argv else 10

for p in sorted(glob.glob(os.path.join(BASE, "5*.json"))):
    try:
        with open(p, encoding="utf-8") as f:
            d = json.load(f)
    except Exception:  # noqa: BLE001
        continue
    if not isinstance(d, dict) or "rows" not in d:
        continue
    rows = d["rows"]
    if not rows:
        continue
    ids = set()
    for r in rows[:400]:
        try:
            ids.add(int(r[0]))
        except (TypeError, ValueError):
            pass
    hit = len(want & ids)
    if hit >= max(2, len(want) - 1):
        print("%s nrows=%d ncols=%d hit=%d/%d  cols=%s"
              % (os.path.basename(p).split(".")[0], d.get("nrows"), d.get("ncols"),
                 hit, len(want), json.dumps(d.get("col_names") or d.get("class_guess"))[:80]))
        for r in rows[:2]:
            print("     ", json.dumps(r, ensure_ascii=False)[:200])
