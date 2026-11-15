"""静态字面量 <-> 槽位标定：找出 metadataUsagePairs 里 destinationIndex -> .bss 槽
VA 的真实公式（用运行时已解析出的标定点反推）。

标定点（rtlit.py 实测）:
    槽 0x7ace2e8 -> '\\'
    槽 0x7996208 -> 'type'
"""
import struct
import sys

import numpy as np

sys.path.insert(0, r"D:\claude\gf\gfport\port\meta")
from gfmeta import Meta  # noqa: E402

m = Meta()

lo, lc = m.off["stringLiteral"], m.cnt["stringLiteral"]
do, dc = m.off["stringLiteralData"], m.cnt["stringLiteralData"]
LIT = {}
for i in range(lc // 8):
    ln, off = struct.unpack_from("<II", m.raw, lo + i * 8)
    if not ln or ln > 400 or off + ln > dc:
        continue
    LIT[i] = m.raw[do + off: do + off + ln].decode("utf-8", "replace")

INV = {}
for i, t in LIT.items():
    INV.setdefault(t, []).append(i)

po_, pc = m.off["metadataUsagePairs"], m.cnt["metadataUsagePairs"]
P = np.frombuffer(m.raw, dtype="<u4", count=(pc // 8) * 2, offset=po_).reshape(-1, 2)

TARGETS = {"\\": 0x7ACE2E8, "type": 0x7996208}

print("literals: %d   pairs: %d" % (len(LIT), len(P)))
print("kind histogram col0: %s" % np.bincount(P[:, 0] >> 29, minlength=8).tolist())
print("kind histogram col1: %s" % np.bincount(P[:, 1] >> 29, minlength=8).tolist())

for text, slot in TARGETS.items():
    idxs = INV.get(text, [])
    print("\n%r -> literal indices %s" % (text, idxs[:6]))
    for li in idxs[:3]:
        for col in (0, 1):
            other = 1 - col
            mask = ((P[:, other] >> 29) == 5) & ((P[:, other] & 0x1FFFFFFF) == li)
            ds = P[mask, col]
            for d in ds[:4].tolist():
                print("   litidx %-7d col%d dest %-9d  slotUS=%#x  slot@0x7e6f368=%#x"
                      % (li, col, d, 0x7589F18 + 8 * d, 0x7E6F368 + 8 * d))
            if len(ds):
                print("      target %#x  ratio (slot-US)/8=%.3f  (slot-0x7e6f368)/8=%.3f"
                      % (slot, (slot - 0x7589F18) / 8.0, (slot - 0x7E6F368) / 8.0))
