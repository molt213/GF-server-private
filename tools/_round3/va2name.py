"""VA -> enclosing metadata method name (low memory, read-only).

用法: python va2name.py 0x595544c [0x59558f0 ...]
"""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, r"D:\claude\gf\gfport\port\meta")
from gfmeta import Meta  # noqa: E402

OUT = Path(r"D:\claude\gf\gfport\port\out")
D = np.load(OUT / "symmap.npz")
VA = D["va"].astype(np.int64)
M = Meta()


def type_of_method(j):
    decl = M.i32("methods", j, 4)
    try:
        return M.type_name(decl)
    except Exception:
        return "?t%d" % decl


for arg in sys.argv[1:]:
    tgt = int(arg, 0)
    order = np.argsort(VA)
    pos = int(np.searchsorted(VA[order], tgt, "right")) - 1
    if pos < 0:
        print("%#x -> (no method)" % tgt)
        continue
    midx = int(order[pos])
    va = int(VA[midx])
    j = midx
    nm = M.s(M.i32("methods", j, 0)) or "?"
    print("%#x -> midx=%d va=%#x +%#x  %s::%s"
          % (tgt, midx, va, tgt - va, type_of_method(j), nm))
