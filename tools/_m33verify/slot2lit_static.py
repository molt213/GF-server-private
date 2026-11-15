# -*- coding: utf-8 -*-
"""S1 复核辅助：静态 slot VA -> 字符串字面量（xref_lits.py 的逆向）。

用法: python tools/_m33verify/slot2lit_static.py 0x7b2edb0,0x7b49200
只读 gfport/port 下的 npy + metadata，不加载 .so 全量、不需要 pid。
"""
import struct
import sys

import numpy as np

sys.path.insert(0, r"D:\claude\gf\gfport\port\proto")
import dis_tool as dt  # noqa: E402

USAGE_BASE = 0x7E5F368
R_OFF = np.load(r"D:\claude\gf\gfport\port\out\cg_roff.npy")
R_ADD = np.load(r"D:\claude\gf\gfport\port\out\cg_radd.npy")

rev = {}
for off, add in zip(R_OFF, R_ADD):
    rev.setdefault(int(off), []).append(int(add))

po_, pc = dt.m.off["metadataUsagePairs"], dt.m.cnt["metadataUsagePairs"]
PAIRS = np.frombuffer(dt.m.raw, dtype="<u4", count=(pc // 8) * 2,
                      offset=po_).reshape(-1, 2)
by_dest = {}
for d, k in PAIRS:
    if (int(k) >> 29) == 5:
        by_dest.setdefault(int(d), int(k) & 0x1FFFFFFF)


def lit_text(i):
    lo = dt.m.off["stringLiteral"]
    do = dt.m.off["stringLiteralData"]
    dc = dt.m.cnt["stringLiteralData"]
    ln, off = struct.unpack_from("<Ii", dt.m.raw, lo + i * 8)
    if 0 < ln <= 1024 and 0 <= off and off + ln <= dc:
        try:
            return dt.m.raw[do + off:do + off + ln].decode("utf-8")
        except UnicodeDecodeError:
            pass
    return dt._MEMLIT(i)


for a in sys.argv[1:]:
    for tok in a.split(","):
        slot = int(tok, 16)
        adds = rev.get(slot)
        if not adds:
            print("%s -> (slot not in mirror map)" % tok)
            continue
        for add in adds:
            d = (add - USAGE_BASE) // 8
            li = by_dest.get(d)
            print("%s -> mirror=%#x dest=%d literal=%s -> %r"
                  % (tok, add, d, li, lit_text(li) if li is not None else None))
