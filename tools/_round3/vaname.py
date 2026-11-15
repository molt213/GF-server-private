"""VA -> 方法名（symmap 精确匹配）。用法: python vaname.py 0x58cefa8 [...]"""
import struct
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, r"D:\claude\gf\gfport\port\meta")
from gfmeta import Meta  # noqa: E402

OUT = Path(r"D:\claude\gf\gfport\port\out")
M = Meta()
D = np.load(OUT / "symmap.npz")
VA = D["va"]
VMAP = {}
for i in np.nonzero(VA > 0)[0]:
    VMAP.setdefault(int(VA[i]), int(i))


def name(midx):
    ms = M.off["methods"]
    nidx, decl = struct.unpack_from("<ii", M.raw, ms + midx * 52)
    d = M.td(decl) if 0 <= decl < M.n_types else None
    tn = (M.s(d["name"]) if d else None) or "?"
    return "%s::%s" % (tn, M.s(nidx) or "?")


for a in sys.argv[1:]:
    t = int(a, 0)
    if t in VMAP:
        print("%#x = %s" % (t, name(VMAP[t])))
    else:
        print("%#x = <no exact symmap hit>" % t)
