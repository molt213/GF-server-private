"""把数据段槽地址解到 metadata 用法：slot -> addend -> d -> PAIRS 行 -> 类型/字面量。

用法: python fx_slot2cls.py <slot_hex> [<slot_hex> ...]
"""
import struct
import sys

import numpy as np

sys.path.insert(0, r"D:\claude\gf\gfport\port\proto")
sys.path.insert(0, r"D:\claude\gf\gfport\port\meta")
import dis_tool as dt  # noqa: E402
from gfmeta import Meta  # noqa: E402

R_OFF = np.load(r"D:\claude\gf\gfport\port\out\cg_roff.npy")
R_ADD = np.load(r"D:\claude\gf\gfport\port\out\cg_radd.npy")
slot2add = {}
for off, add in zip(R_OFF, R_ADD):
    slot2add.setdefault(int(off), int(add))

po_, pc = dt.m.off["metadataUsagePairs"], dt.m.cnt["metadataUsagePairs"]
PAIRS = np.frombuffer(dt.m.raw, dtype="<u4", count=(pc // 8) * 2,
                      offset=po_).reshape(-1, 2)

TYPES_VA = 0x7479040
raw = dt.raw
SEG = dt.SEG


def v2o(v):
    for po, pv, pf, fl in SEG:
        if pv <= v < pv + pf:
            return po + (v - pv)
    return None


def u64(va):
    o = v2o(va)
    return struct.unpack_from("<Q", raw, o)[0] if o is not None else None


def u32(va):
    o = v2o(va)
    return struct.unpack_from("<I", raw, o)[0] if o is not None else None


m = Meta()
TAG = {1: "TypeInfo", 2: "Il2CppType", 3: "MethodDef", 4: "FieldInfo",
       5: "StringLiteral", 6: "MethodRef", 7: "MethodRef?", 8: "?"}


def resolve_type(tidx):
    p = u64(TYPES_VA + 8 * tidx)
    if p is None:
        return "<no type>"
    data = u64(p)
    bits = u32(p + 8)
    t = (bits >> 16) & 0xFF
    if t in (0x12, 0x11, 0x15, 0x14):
        try:
            return "typedef %s" % m.type_name(data)
        except Exception:
            return "typedef #%d" % data
    return "typeEnum=%d data=%s" % (t, hex(data))


META_MEM = None
try:
    from pathlib import Path
    META_MEM = Path(r"D:\claude\gf\gfserver\tools\meta_mem2.bin").read_bytes()
except OSError:
    pass


def lit_text(i):
    lo = dt.m.off["stringLiteral"]
    do_ = dt.m.off["stringLiteralData"]
    dc = dt.m.cnt["stringLiteralData"]
    ln, off = struct.unpack_from("<II", dt.m.raw, lo + i * 8)
    if 0 < ln <= 256 and off + ln <= dc:
        s = dt.m.raw[do_ + off:do_ + off + ln]
        if s[:1] not in b"\x00" and all(31 < c < 127 for c in s):
            return s.decode()
    if META_MEM is not None:
        LN, SIDX = struct.unpack_from("<Ii", META_MEM, 272 + i * 8)
        if 0 < LN <= 256 and 0 <= SIDX:
            return META_MEM[307464 + SIDX:307464 + SIDX + LN].decode(
                "utf-8", "replace")
    return "<bad-lit %d>" % i


for a in sys.argv[1:]:
    slot = int(a, 16)
    add = slot2add.get(slot)
    print("slot %#x -> addend %s" % (slot, hex(add) if add else None))
    if add is None or (add - dt.USAGE_BASE) % 8:
        continue
    d = (add - dt.USAGE_BASE) // 8
    rows = PAIRS[PAIRS[:, 0] == d]
    for r in rows:
        tag = int(r[1]) >> 29
        idx = int(r[1]) & 0x1FFFFFFF
        print("   dest=%d tag=%d(%s) idx=%d" % (d, tag, TAG.get(tag, "?"), idx))
        if tag == 5:
            print("      LIT %r" % lit_text(idx))
        elif tag == 1:
            print("      %s" % resolve_type(idx))
