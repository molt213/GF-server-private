"""Resolve a code-side metadata-usage slot (adrp+ldr target) to its literal text.

Chain: [BASE+slot] -> mirror cell VA; dst = (mirror - BASE - USAGE_BASE)/8;
metadataUsagePairs[dst] with kind 5 -> literal index -> text.  The mirror cell's
*content* is lazy, but its address is fixed at load time, so this works before
the usage is first initialized.

usage: python slot2lit.py <pid> 0x79a0ee0[,0x7a300160...]
"""
import struct
import sys

import numpy as np

sys.path.insert(0, r"D:\claude\gf\gfport\port\proto")
sys.path.insert(0, r"D:\claude\gf\gfserver\tools")
import dis_tool as dt  # noqa: E402
import rtlit  # noqa: E402

USAGE_BASE = 0x7E5F368

m = dt.m
lo, lc = m.off["stringLiteral"], m.cnt["stringLiteral"]
do, dc = m.off["stringLiteralData"], m.cnt["stringLiteralData"]


def lit_text(i):
    ln, off = struct.unpack_from("<II", m.raw, lo + i * 8)
    if not ln or ln > 1024 or off + ln > dc:
        return None
    return m.raw[do + off:do + off + ln].decode("utf-8", "replace")


po_, pc = m.off["metadataUsagePairs"], m.cnt["metadataUsagePairs"]
PAIRS = np.frombuffer(m.raw, dtype="<u4", count=(pc // 8) * 2,
                      offset=po_).reshape(-1, 2)
DST2LIT = {}
for dst, enc in PAIRS:
    if (int(enc) >> 29) == 5:
        DST2LIT[int(dst)] = int(enc) & 0x1FFFFFFF


def main():
    rtlit.PID = int(sys.argv[1])
    for a in sys.argv[2].split(","):
        va = int(a, 16)
        try:
            mirror = rtlit.u64(rtlit.BASE + va)
        except Exception as exc:  # noqa: BLE001
            print("%#x: slot read fail %s" % (va, exc))
            continue
        dst = (mirror - rtlit.BASE - USAGE_BASE) // 8
        li = DST2LIT.get(dst)
        txt = lit_text(li) if li is not None else None
        print("%#x -> mirror %#x dst=%d lit=%s %r"
              % (va, mirror, dst, li, txt))


if __name__ == "__main__":
    main()
