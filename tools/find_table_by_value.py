"""在 PC 全量 stc dump（tables2）里按**内容**找表：给定 id 值，找出含该 id 的表。

用法:
  python find_table_by_value.py 40001 41013 40105
  python find_table_by_value.py --key gasha          # 找列名/取值含关键字的表
"""
import json
import os
import sys

BASE = r"D:\claude\gf\gfport\port\out\stc\tables2"


def load(tid):
    p = os.path.join(BASE, str(tid) + ".json")
    if not os.path.exists(p):
        return None
    try:
        with open(p, encoding="utf-8") as f:
            d = json.load(f)
    except Exception:
        return None
    if isinstance(d, dict):
        return d.get("rows")
    return d


def main():
    args = [a for a in sys.argv[1:]]
    if not args:
        print(__doc__)
        return
    if args[0] == "--key":
        key = args[1].lower()
        for fn in sorted(os.listdir(BASE)):
            if not fn.endswith(".json") or fn.startswith("_"):
                continue
            rows = load(fn[:-5])
            if not isinstance(rows, list) or not rows:
                continue
            hit = 0
            for r in rows[:2000]:
                if not isinstance(r, dict):
                    continue
                if any(key in str(k).lower() or key in str(v).lower()
                       for k, v in r.items()):
                    hit += 1
            if hit:
                print("%-10s rows=%-6d hit=%d  cols=%s" % (
                    fn[:-5], len(rows), hit,
                    ",".join(list(rows[0].keys())[:14])))
        return
    targets = set(args)
    for fn in sorted(os.listdir(BASE)):
        if not fn.endswith(".json") or fn.startswith("_"):
            continue
        rows = load(fn[:-5])
        if not isinstance(rows, list):
            continue
        for r in rows:
            if not isinstance(r, dict):
                continue
            vals = {str(v) for v in r.values()}
            if targets & vals:
                tid = fn[:-5]
                print("== table %s (rows=%d) match=%s" % (
                    tid, len(rows), sorted(targets & vals)))
                print("   cols: %s" % ",".join(r.keys()))
                print("   row : %s" % json.dumps(r, ensure_ascii=False)[:400])
                break


main()
