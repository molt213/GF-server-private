"""给 VA 找所属方法（用 symmap.tsv 的 gi/image/type/method/va 列）。

用法: python va2meth.py 0x33e4968 0x33e4f90 ...
注意: symmap.tsv 无 size 列 → 只能取「最近的、va <= target 的方法」，并对
候选做步长合理性提示（相邻方法 va 差）。
"""
import bisect
import sys
from pathlib import Path

SYM = Path(r"D:\claude\gf\gfport\port\out\symmap.tsv")


def main():
    rows = []
    with SYM.open("r", encoding="utf-8", errors="replace") as fh:
        head = fh.readline().rstrip("\n").split("\t")
        ix = {n: i for i, n in enumerate(head)}
        for line in fh:
            c = line.rstrip("\n").split("\t")
            if len(c) < 5:
                continue
            try:
                va = int(c[ix["va"]], 0)
            except ValueError:
                continue
            if va <= 0:
                continue
            rows.append((va, "%s::%s" % (c[ix["type"]], c[ix["method"]])))
    rows.sort()
    vas = [r[0] for r in rows]
    for tok in sys.argv[1:]:
        t = int(tok, 0)
        i = bisect.bisect_right(vas, t) - 1
        if i < 0:
            print("%#x -> ?" % t)
            continue
        nxt = rows[i + 1][0] if i + 1 < len(rows) else None
        print("%#x -> %s (va=%#x%s)" % (t, rows[i][1], rows[i][0],
              (", 下一方法 +%#x" % (nxt - t)) if nxt else ""))


main()
