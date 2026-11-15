"""Literal -> code xref for this il2cpp .so (corrected adrp mask).

usage:
  python re_lit_xref.py <literal-text> [more...]

Chain: stringLiteral[i] -> metadataUsagePairs destination d ->
slot cell = USAGE_BASE + 8*d; then scan RX for adrp+ldr reaching that cell.
Owners are resolved with symmap.tsv. Read-only, numpy vectorised.
"""
import struct
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, r"D:\claude\gf\gfport\port\meta")
from gfmeta import Meta  # noqa: E402

OUT = Path(r"D:\claude\gf\gfport\port\out")
SO = OUT / "arm64-v8a_libil2cpp.so"
USAGE_BASE = 0x7E5F368


def main():
    wants = sys.argv[1:]
    m = Meta()
    lo, lc = m.off["stringLiteral"], m.cnt["stringLiteral"]
    do, dc = m.off["stringLiteralData"], m.cnt["stringLiteralData"]
    ltbl = m.raw[lo:lo + lc]
    ldata = m.raw[do:do + dc]

    def lit(i):
        ln, di = struct.unpack_from("<II", ltbl, i * 8)
        return ldata[di:di + ln].decode("utf-8", "replace")

    want_idx = {}
    for i in range(lc // 8):
        s = lit(i)
        if s in wants:
            want_idx.setdefault(s, []).append(i)
    print("literal idx:", want_idx)

    pcnt = m.cnt["metadataUsagePairs"]
    pairs = np.frombuffer(m.raw, dtype="<u4", count=(pcnt // 8) * 2,
                          offset=m.off["metadataUsagePairs"]).reshape(-1, 2)
    slots = {}
    roff = np.load(OUT / "cg_roff.npy")
    radd = np.load(OUT / "cg_radd.npy")
    mask = (radd >= USAGE_BASE) & (radd < USAGE_BASE + 8 * 300000)
    mirror2slot = {}
    for o, a in zip(roff[mask].tolist(), radd[mask].tolist()):
        mirror2slot.setdefault(int(a), []).append(int(o))
    for text, idxs in want_idx.items():
        mirrors = set()
        for li in idxs:
            mask = ((pairs[:, 1] >> 29) == 5) & ((pairs[:, 1] & 0x1FFFFFFF) == li)
            for d in pairs[mask, 0].tolist():
                mirrors.add(USAGE_BASE + 8 * int(d))
        cells = set()
        for mir in mirrors:
            for cell in mirror2slot.get(mir, []):
                cells.add(cell)
        slots[text] = cells
        print(text, "mirrors:", [hex(c) for c in mirrors],
              "slots:", [hex(c) for c in sorted(cells)][:8])

    raw = SO.read_bytes()
    # RX segment: p_flags & 1, p_vaddr == 0
    e_phoff, = struct.unpack_from("<Q", raw, 0x20)
    e_phentsize, e_phnum = struct.unpack_from("<HH", raw, 0x36)
    rx = None
    for i in range(e_phnum):
        o = e_phoff + i * e_phentsize
        t, fl = struct.unpack_from("<II", raw, o)
        po, pv, pf, filesz = struct.unpack_from("<QQQQ", raw, o + 8)
        if t == 1 and (fl & 1):
            rx = (po, pv, pf)
            break
    po, pv, pf = rx
    W = np.frombuffer(raw, dtype="<u4", count=pf // 4, offset=po)
    adrp = (W & 0x9F000000) == 0x90000000
    ai = np.nonzero(adrp)[0]
    w = W[ai]
    immlo = (w >> 29) & 3
    immhi = (w >> 5) & 0x7FFFF
    imm = (immhi << 2) | immlo
    imm = (imm ^ (1 << 20)) - (1 << 20)
    pages = (ai * 4 & ~0xFFF) + imm * 0x1000
    rds = w & 0x1F

    # symmap owners
    syms = []
    with (OUT / "symmap.tsv").open("r", encoding="utf-8", errors="replace") as fh:
        head = fh.readline().rstrip("\n").split("\t")
        ix = {n: k for k, n in enumerate(head)}
        for line in fh:
            c = line.rstrip("\n").split("\t")
            if len(c) < len(head):
                continue
            try:
                va = int(c[ix["va"]], 0)
            except ValueError:
                continue
            if va >= 0:
                syms.append((va, int(c[ix["size"]], 0), c[ix["type"]] + "::" + c[ix["method"]]))
    syms.sort()
    import bisect
    svas = [s[0] for s in syms]

    def owner(va):
        k = bisect.bisect_right(svas, va) - 1
        if k < 0:
            return "?"
        bva, bsz, nm = syms[k]
        return nm if bva <= va < bva + bsz else "?+0x%x" % (va - bva)

    for text, cells in slots.items():
        if not cells:
            continue
        print("== %s ==" % text)
        for cell in sorted(cells):
            pg = cell & ~0xFFF
            off = cell & 0xFFF
            ci = np.nonzero(pages == pg)[0]
            for ci0 in ci:
                i0 = int(ai[ci0])
                rd = int(rds[ci0])
                # look ahead up to 6 instructions
                for j in range(i0 + 1, min(i0 + 7, len(W))):
                    wj = int(W[j])
                    if (wj >> 22) == 0x3E5 and ((wj >> 5) & 0x1F) == rd:
                        imm12 = ((wj >> 10) & 0xFFF) * 8
                        if imm12 == off:
                            va = j * 4
                            print("  cell %#x site %#x  %s" % (cell, va, owner(va)))
                            break


main()
