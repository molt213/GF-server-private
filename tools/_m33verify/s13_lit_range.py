# -*- coding: utf-8 -*-
"""S13 复核辅助：打印 IL2CPP 字符串字面量表中指定下标区间的条目（只读）。

用法：python tools/_m33verify/s13_lit_range.py 28610 28645
"""
import struct
import sys

sys.path.insert(0, r"D:\claude\gf\gfport\port\meta")
from gfmeta import Meta  # noqa: E402

m = Meta()
lo, lc = m.off["stringLiteral"], m.cnt["stringLiteral"]
do, dc = m.off["stringLiteralData"], m.cnt["stringLiteralData"]

a = int(sys.argv[1])
b = int(sys.argv[2])
for i in range(a, b + 1):
    if i * 8 >= lc:
        break
    ln, off = struct.unpack_from("<II", m.raw, lo + i * 8)
    if not ln or ln > 1024 or off + ln > dc:
        print("%7d  (无效 ln=%d off=%d)" % (i, ln, off))
        continue
    print("%7d  %r" % (i, m.raw[do + off:do + off + ln].decode("utf-8", "replace")))
