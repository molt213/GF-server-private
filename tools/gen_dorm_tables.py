"""从 PC 全量 stc dump 生成本地移植要用的家具静态表（带列名）。

产出（gfserver/server/data/stc/）：
  furniture.json          表 5071（StcFurniture，3107 行）
  furniture_classes.json  表 5172（StcFurniture_classes，122 行）

列名取自 tables2/_columns.json（stc_columns.py 的对齐结果）。
"""
import json
import os
from pathlib import Path

SRC = Path(r"D:\claude\gf\gfport\port\out\stc\tables2")
DST = Path(r"D:\claude\gf\gfserver\server\data\stc")

# (源表号, 目标文件名) —— 文件名写死，不做拼接
PAIRS = ((5071, "furniture.json"), (5172, "furniture_classes.json"))


def main():
    cols = json.loads((SRC / "_columns.json").read_text(encoding="utf-8"))
    for tid, fname in PAIRS:
        d = json.loads((SRC / ("%d.json" % tid)).read_text(encoding="utf-8"))
        names = cols[str(tid)]["columns"]
        rows = [dict(zip(names, r)) for r in d["rows"]]
        out = DST / fname
        if out.parent.resolve() != DST.resolve():
            raise SystemExit("目标目录不符：%s" % out)
        out.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
        print("%s <- 表 %d：%d 行 %d 列 -> %s (%d 字节)" % (
            fname, tid, len(rows), len(names), out, out.stat().st_size))


main()
