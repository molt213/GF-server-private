# -*- coding: utf-8 -*-
"""列出 IL2CPP 字面量表某区间的条目（S2 复核：Equip/gunEquip 请求字段字面量邻域）。"""
import struct
import sys

sys.path.insert(0, r"D:\claude\gf\gfport\port\meta")
from gfmeta import Meta  # noqa: E402

m = Meta()
lo, lc = m.off["stringLiteral"], m.cnt["stringLiteral"]
do, dc = m.off["stringLiteralData"], m.cnt["stringLiteralData"]
raw = m.raw
a, b = int(sys.argv[1]), int(sys.argv[2])
for i in range(a, min(b, lc // 8)):
    ln, di = struct.unpack_from("<II", raw, lo + i * 8)
    if not ln or ln > 2048 or di + ln > dc:
        print("%7d  <len=%d>" % (i, ln))
        continue
    print("%7d  %r" % (i, raw[do + di:do + di + ln].decode("utf-8", "replace")))
