"""Exact string-literal lookup from the IL2CPP metadata literal table.

litfind.py decodes every literal into a list and MemoryErrors on this build;
this walks the table lazily and keeps only matches.

Usage: python litgrep.py <substr> [<substr> ...]
"""
import struct
import sys

sys.path.insert(0, r"D:\claude\gf\gfport\port\meta")
from gfmeta import Meta  # noqa: E402

m = Meta()
lo, lc = m.off["stringLiteral"], m.cnt["stringLiteral"]
do, dc = m.off["stringLiteralData"], m.cnt["stringLiteralData"]
raw = m.raw
print("literals=%d data=%d bytes" % (lc // 8, dc), flush=True)
needles = [n.encode("utf-8") for n in sys.argv[1:]]
hits = 0
for i in range(lc // 8):
    ln, di = struct.unpack_from("<II", raw, lo + i * 8)
    if not ln or ln > 1024 or di + ln > dc:
        continue
    s = raw[do + di:do + di + ln]
    for n in needles:
        if n in s:
            print("%7d  %s" % (i, s.decode("utf-8", "replace")), flush=True)
            hits += 1
            break
print("hits: %d" % hits)
