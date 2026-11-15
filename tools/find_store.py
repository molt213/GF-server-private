"""Find every store to [xN, #<off>] in the RX segment and name the enclosing method.

usage: python find_store.py 0x108 [--name Spot] [--kind str|str32|stp]

str    -> STR  (imm, unsigned, 64-bit)  = 0xF9000000 | imm12<<10 | Rn<<5 | Rt
str32  -> STR  (imm, unsigned, 32-bit)  = 0xB9000000 | imm12<<10 | Rn<<5 | Rt
stp    -> STP  (64-bit, signed off)     = 0xA9000000 | imm7<<15 | Rt2<<10 | Rn<<5 | Rt
"""
import bisect
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, r"D:\claude\gf\gfport\port\meta")
sys.path.insert(0, r"D:\claude\gf\gfport\port\proto")
from gfmeta import Meta  # noqa: E402

SO = r"D:\claude\gf\gfport\port\out\arm64-v8a_libil2cpp.so"
RX_SZ = 0x7303D84
SYM = Path(r"D:\claude\gf\gfport\port\out\symmap.tsv")

off = int(sys.argv[1], 16)
kind = "str"
name_filter = None
if "--kind" in sys.argv:
    kind = sys.argv[sys.argv.index("--kind") + 1]
if "--name" in sys.argv:
    name_filter = sys.argv[sys.argv.index("--name") + 1].lower()

raw = open(SO, "rb").read()
W = np.frombuffer(raw, dtype="<u4", count=RX_SZ // 4)

if kind == "str":
    imm = off // 8
    m = ((W >> 22) == (0xF9000000 >> 22)) & (((W >> 10) & 0xFFF) == imm)
elif kind == "str32":
    imm = off // 4
    m = ((W >> 22) == (0xB9000000 >> 22)) & (((W >> 10) & 0xFFF) == imm)
elif kind == "strb":
    m = ((W >> 22) == (0x39000000 >> 22)) & (((W >> 10) & 0xFFF) == off)
else:  # stp
    imm7 = off // 8
    m = ((W >> 22) == (0xA9000000 >> 22)) & (((W >> 15) & 0x7F) == imm7)

hits = np.nonzero(m)[0]

# method start -> name
vas, names = [], []
with SYM.open("r", encoding="utf-8", errors="replace") as fh:
    next(fh, None)
    for line in fh:
        p = line.rstrip("\n").split("\t")
        if len(p) < 4:
            continue
        try:
            va = int(p[4], 16)
        except ValueError:
            continue
        if va >= 0:
            vas.append(va)
            names.append("%s::%s" % (p[2], p[3]))
order = np.argsort(vas)
vas = np.array(vas)[order]
names = [names[i] for i in order]

print("%d store(s) to +0x%x (%s)" % (len(hits), off, kind))
seen = {}
for h in hits:
    site = int(h) * 4
    i = bisect.bisect_right(vas, site) - 1
    who = names[i] if i >= 0 else "?"
    if name_filter and name_filter not in who.lower():
        continue
    seen.setdefault(who, []).append(site)
for who, sites in sorted(seen.items(), key=lambda kv: -len(kv[1])):
    print("  %-60s %d site(s): %s"
          % (who, len(sites), ", ".join("%#x" % s for s in sites[:6])))
