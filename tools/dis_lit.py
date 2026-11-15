"""Annotated disassembly: every `adrp xN,#page` + `ldr xN,[xN,#off]` pair whose
slot VA is a metadata-usage destination is labelled with the string literal it
holds (built from metadataUsagePairs + metadataUsages, no runtime needed).

usage: python dis_lit.py <bin> <bin_base_hex> <start_hex> [n_insn]
       python dis_lit.py --slots 0x7a63bf8,0x7a2a120     # just resolve slots
"""
import struct
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, r"D:\claude\gf\gfport\port\meta")
from gfmeta import Meta  # noqa: E402

from capstone import Cs, CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN  # noqa: E402

US_VA = 0x7589F18
SYM = Path(r"D:\claude\gf\gfport\port\out\symmap.tsv")

m = Meta()

# ---- literal index -> text -------------------------------------------------
lo, lc = m.off["stringLiteral"], m.cnt["stringLiteral"]
do, dc = m.off["stringLiteralData"], m.cnt["stringLiteralData"]
LIT = {}
for i in range(lc // 8):
    ln, off = struct.unpack_from("<II", m.raw, lo + i * 8)
    if not ln or ln > 400 or off + ln > dc:
        continue
    LIT[i] = m.raw[do + off: do + off + ln].decode("utf-8", "replace")

# ---- metadataUsagePairs -> slot VA ----------------------------------------
po_, pc = m.off["metadataUsagePairs"], m.cnt["metadataUsagePairs"]
PAIRS = np.frombuffer(m.raw, dtype="<u4", count=(pc // 8) * 2, offset=po_).reshape(-1, 2)
enc = PAIRS[:, 1]
sel = (enc >> 29) == 5
li = (enc[sel] & 0x1FFFFFFF)
ds = PAIRS[sel, 0]
SLOT = {}
for k in range(len(li)):
    t = LIT.get(int(li[k]))
    if t is not None:
        SLOT.setdefault(US_VA + 8 * int(ds[k]), t)

_rev = {}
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
            _rev.setdefault(va, "%s::%s" % (p[2], p[3]))


def ann(ins, regs):
    """Return a note for this instruction; `regs` tracks adrp page per reg."""
    op, ops = ins.mnemonic, ins.op_str
    if op == "adrp":
        try:
            rd, imm = ops.split(", ")
            regs[rd] = int(imm.replace("#", ""), 16)
        except Exception:  # noqa: BLE001
            pass
        return ""
    if op == "ldr" and "[" in ops:
        try:
            lhs, rest = ops.split(", [", 1)
            base, offs = rest.rstrip("]").split(", #")
            if base in regs and lhs == base:
                va = regs[base] + int(offs, 16)
                t = SLOT.get(va)
                if t is not None:
                    return "   ; slot %#x = %r" % (va, t)
        except Exception:  # noqa: BLE001
            pass
        return ""
    if op in ("bl", "b") and ops.startswith("#"):
        t = int(ops[1:], 16)
        s = _rev.get(t)
        return ("   -> " + s) if s else ""
    return ""


def main():
    if sys.argv[1] == "--slots":
        for a in sys.argv[2].split(","):
            v = int(a, 16)
            print("%#x -> %r" % (v, SLOT.get(v)))
        print("slot map entries:", len(SLOT), " literals:", len(LIT))
        return
    binf = Path(sys.argv[1])
    base = int(sys.argv[2], 16)
    start = int(sys.argv[3], 16)
    n = int(sys.argv[4]) if len(sys.argv) > 4 else 200
    raw = binf.read_bytes()
    md = Cs(CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN)
    md.detail = False
    regs = {}
    for ins in md.disasm(raw[start - base:start - base + n * 4], start):
        note = ann(ins, regs)
        print("  %#x  %-8s %-42s%s" % (ins.address, ins.mnemonic, ins.op_str, note))


if __name__ == "__main__":
    main()
