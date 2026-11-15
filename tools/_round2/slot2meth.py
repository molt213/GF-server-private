"""槽地址 -> metadata 用法 -> 方法名（tag=3 MethodDef / tag=6 MethodRef 尽力）。

用法: python slot2meth.py <slot_hex> [...]
"""
import struct
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, r"D:\claude\gf\gfport\port\meta")
from gfmeta import Meta  # noqa: E402

OUT = Path(r"D:\claude\gf\gfport\port\out")
USAGE_BASE = 0x7E5F368
m = Meta()

R_OFF = np.load(OUT / "cg_roff.npy")
R_ADD = np.load(OUT / "cg_radd.npy")
slot2add = {}
for off, add in zip(R_OFF, R_ADD):
    slot2add.setdefault(int(off), int(add))

po, pc = m.off["metadataUsagePairs"], m.cnt["metadataUsagePairs"]
PAIRS = np.frombuffer(m.raw, dtype="<u4", count=(pc // 8) * 2, offset=po).reshape(-1, 2)
dst2enc = {int(a): int(b) for a, b in PAIRS}

MO = m.off["methods"]


def meth_name(mi):
    base = MO + mi * 52
    ni, decl = struct.unpack_from("<ii", m.raw, base)
    tn = m.type_name(decl) if 0 <= decl < m.n_types else "?%d" % decl
    return "%s::%s" % (tn, m.s(ni))


TAG = {1: "TypeInfo", 2: "Il2CppType", 3: "MethodDef", 4: "FieldInfo",
       5: "StringLiteral", 6: "MethodRef", 7: "MethodRef?"}

for a in sys.argv[1:]:
    slot = int(a, 0)
    add = slot2add.get(slot)
    print("slot %#x -> addend %s" % (slot, hex(add) if add else None))
    if add is None or (add - USAGE_BASE) % 8 or add < USAGE_BASE:
        continue
    d = (add - USAGE_BASE) // 8
    enc = dst2enc.get(d)
    if enc is None:
        print("   no usage pair for dst=%d" % d)
        continue
    tag = enc >> 29
    idx = enc & 0x1FFFFFFF
    print("   dst=%d tag=%d(%s) idx=%d" % (d, tag, TAG.get(tag, "?"), idx))
    if tag == 3:
        print("      %s" % meth_name(idx))
