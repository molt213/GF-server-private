# S12 复核：反查「某个方法用了哪些字符串字面量」。
# 复用 xref_lits.py 的字面量->槽位映射，反向建立 槽位->字面量，再扫目标方法的
# adrp+ldr 访问。只读。
# 用法: python s12_method_lits.py <va_hex> <size_hex>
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

slot2lit = {}
for d, enc in PAIRS:
    e = int(enc)
    if (e >> 29) != 5:
        continue
    li = e & 0x1FFFFFFF
    for s in mirror2slot.get(USAGE_BASE + 8 * int(d), []):
        slot2lit[s] = li


def lit_text(i):
    lo = dt.m.off["stringLiteral"]
    do = dt.m.off["stringLiteralData"]
    dc = dt.m.cnt["stringLiteralData"]
    ln, off = struct.unpack_from("<Ii", dt.m.raw, lo + i * 8)
    if 0 < ln <= 2048 and 0 <= off and off + ln <= dc:
        return dt.m.raw[do + off:do + off + ln].decode("utf-8", "replace")
    return "<nonstr %d>" % i


def read_code(va, size):
    for po, pv, pf, fl in dt.SEG:
        if not (fl & 1):
            continue
        if pv <= va and va + size <= pv + pf:
            return dt.raw[po + (va - pv):po + (va - pv) + size]
    return None


def main():
    va = int(sys.argv[1], 16)
    size = int(sys.argv[2], 16)
    code = read_code(va, size)
    if code is None:
        print("no code at %#x" % va)
        return
    W = np.frombuffer(code, dtype="<u4")
    out = []
    pages = {}
    for i in range(len(W)):
        w = int(W[i])
        if (w & 0x9F000000) == 0x90000000:  # adrp
            immhi = (w >> 5) & 0x7FFFF
            immlo = (w >> 29) & 3
            imm = (immhi << 2) | immlo
            if imm & (1 << 20):
                imm -= 1 << 21
            site = va + i * 4
            page = (site & ~0xFFF) + (imm << 12)
            pages.setdefault(page, site)
            continue
        if (w & 0x3B000000) == 0x39000000:
            pass
    # second pass: match ldr [Xn, #imm]
    for i in range(len(W)):
        w = int(W[i])
        if (w & 0x9F000000) == 0x90000000:
            immhi = (w >> 5) & 0x7FFFF
            immlo = (w >> 29) & 3
            imm = (immhi << 2) | immlo
            if imm & (1 << 20):
                imm -= 1 << 21
            site = va + i * 4
            page = (site & ~0xFFF) + (imm << 12)
            rn = w & 0x1F
            for j in (i + 1, i + 2, i + 3, i + 4):
                if j >= len(W):
                    break
                w2 = int(W[j])
                if (w2 & 0x3B000000) != 0x39000000:
                    continue
                scale = (1, 2, 4, 8)[(w2 >> 30) & 3]
                tgt = page + ((w2 >> 10) & 0xFFF) * scale
                if tgt in slot2lit:
                    out.append((site, lit_text(slot2lit[tgt])))
    seen = set()
    for site, t in out:
        if (site, t) in seen:
            continue
        seen.add((site, t))
        print("%#x  %r" % (site, t))
    print("== %d lit refs" % len(seen))


main()
