"""fix_act_info / fixUnbrokenTargets 字面量的运行时镜像 xref。

链路（M4 定案）：文件镜像槽 --重定位 addend--> 运行时镜像 USAGE_BASE+8*d
--> 代码 adrp+ldr。lit_xref.py 扫文件槽所以 0 命中。

用法: python fx_xref.py <literal> [<literal> ...]
"""
import struct
import sys

import numpy as np

sys.path.insert(0, r"D:\claude\gf\gfport\port\proto")
import dis_tool as dt  # noqa: E402

R_OFF = np.load(r"D:\claude\gf\gfport\port\out\cg_roff.npy")
R_ADD = np.load(r"D:\claude\gf\gfport\port\out\cg_radd.npy")

ents = []
for g in range(dt.NM):
    v = int(dt.VA[g])
    if v >= 0:
        ents.append((v, "%s::%s" % (dt.full[int(dt.mtype[g])], dt.mname[g])))
ents.sort()
EA = np.array([e[0] for e in ents], dtype=np.int64)


def owner(site):
    i = int(np.searchsorted(EA, site, side="right")) - 1
    if i < 0:
        return "?"
    return ents[i][1]


def scan_adrp_slots(slot_set):
    out = {}
    for po, pv, pf, fl in dt.SEG:
        if not (fl & 1):
            continue
        W = np.frombuffer(dt.raw, dtype="<u4", count=pf // 4, offset=po)
        a = np.nonzero((W & 0x9F000000) == 0x90000000)[0]
        for i in a.tolist():
            w = int(W[i])
            immhi = (w >> 5) & 0x7FFFF
            immlo = (w >> 29) & 3
            imm = (immhi << 2) | immlo
            if imm & (1 << 20):
                imm -= 1 << 21
            site = pv + i * 4
            page = (site & ~0xFFF) + (imm << 12)
            for j in (i + 1, i + 2, i + 3):
                if j >= len(W):
                    break
                w2 = int(W[j])
                if (w2 & 0x3B000000) != 0x39000000:
                    continue
                scale = (1, 2, 4, 8)[(w2 >> 30) & 3]
                off = ((w2 >> 10) & 0xFFF) * scale
                va = page + off
                if va in slot_set:
                    out.setdefault(va, []).append(site)
    return out


# ---- literal -> destinations -> mirror VAs ----------------------------------
lo, lc = dt.m.off["stringLiteral"], dt.m.cnt["stringLiteral"]
do_, dc = dt.m.off["stringLiteralData"], dt.m.cnt["stringLiteralData"]
want = {}
for i in range(lc // 8):
    ln, off = struct.unpack_from("<II", dt.m.raw, lo + i * 8)
    if not ln or ln > 96 or off + ln > dc:
        continue
    s = dt.m.raw[do_ + off:do_ + off + ln]
    for w in sys.argv[1:]:
        if s == w.encode():
            want[w] = i
print("literal indices:", want)

po_, pc = dt.m.off["metadataUsagePairs"], dt.m.cnt["metadataUsagePairs"]
PAIRS = np.frombuffer(dt.m.raw, dtype="<u4", count=(pc // 8) * 2,
                      offset=po_).reshape(-1, 2)

mirror2slot = {}
for off, add in zip(R_OFF, R_ADD):
    mirror2slot.setdefault(int(add), []).append(int(off))

for w, li in want.items():
    mask = ((PAIRS[:, 1] >> 29) == 5) & ((PAIRS[:, 1] & 0x1FFFFFFF) == li)
    ds = PAIRS[mask, 0]
    slots = set()
    for d in ds:
        mirror = dt.USAGE_BASE + 8 * int(d)
        slots.update(mirror2slot.get(mirror, []))
        slots.add(mirror)  # 镜像本身也可能被直接引用
    refs = scan_adrp_slots(slots)
    sites = sorted({s for v in refs.values() for s in v})
    print("\n%r idx=%d dest=%d slots=%d" % (w, li, len(ds), len(slots)))
    for s in sites:
        print("   site %#x -> %s" % (s, owner(s)))
    if not sites:
        print("   (no reference sites)")
