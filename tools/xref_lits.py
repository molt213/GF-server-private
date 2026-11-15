"""字面量 xref（自包含版）：字面量文本 -> 引用点 -> 所属方法。

用法: python xref_lits.py <literal-text> [more ...]
"""
import struct
import sys

import numpy as np

sys.path.insert(0, r"D:\claude\gf\gfport\port\proto")
import dis_tool as dt  # noqa: E402

USAGE_BASE = 0x7E5F368
R_OFF = np.load(r"D:\claude\gf\gfport\port\out\cg_roff.npy")
R_ADD = np.load(r"D:\claude\gf\gfport\port\out\cg_radd.npy")
mirror2slot = {}
for off, add in zip(R_OFF, R_ADD):
    mirror2slot.setdefault(int(add), []).append(int(off))

po_, pc = dt.m.off["metadataUsagePairs"], dt.m.cnt["metadataUsagePairs"]
PAIRS = np.frombuffer(dt.m.raw, dtype="<u4", count=(pc // 8) * 2,
                      offset=po_).reshape(-1, 2)

ents = []
for g in range(dt.NM):
    v = int(dt.VA[g])
    if v >= 0:
        ents.append((v, "%s::%s" % (dt.full[int(dt.mtype[g])], dt.mname[g])))
ents.sort()
EA = np.array([e[0] for e in ents], dtype=np.int64)


def owner(site):
    i = int(np.searchsorted(EA, site, side="right")) - 1
    return (ents[i][1], site - ents[i][0]) if i >= 0 else ("?", -1)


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


def find_idx(w):
    for i in range(dt.m.cnt["stringLiteral"] // 8, 0, -1):
        if lit_text(i) == w:
            return i
    return None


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
                va = page + ((w2 >> 10) & 0xFFF) * scale
                if va in slot_set:
                    out.setdefault(va, []).append(site)
    return out


def main():
    for w in sys.argv[1:]:
        li = find_idx(w)
        print("\nliteral %r idx=%s" % (w, li))
        if li is None:
            continue
        mask = ((PAIRS[:, 1] >> 29) == 5) & ((PAIRS[:, 1] & 0x1FFFFFFF) == li)
        ds = PAIRS[mask, 0]
        slots = set()
        for d in ds:
            slots.update(mirror2slot.get(USAGE_BASE + 8 * int(d), []))
        print("   slots:", [hex(s) for s in sorted(slots)])
        refs = scan_adrp_slots(slots)
        seen = set()
        for s in sorted(slots):
            for site in sorted(refs.get(s, [])):
                seen.add((site, owner(site)[0]))
        for site, on in sorted(seen):
            print("   site %#x -> %s" % (site, on))
        if not seen:
            print("   (no ref sites)")


if __name__ == "__main__":
    main()
