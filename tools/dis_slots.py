"""Disassemble a window and annotate every adrp+ldr slot with its literal text.

Unlike rtlit --dis (which follows the lazy mirror content), this resolves
slot -> mirror -> dst -> metadataUsagePairs -> literal index, so it works before
the usage is first initialized.

usage: python dis_slots.py <pid> <bin> <base_hex> <start_hex> [n_insn]
"""
import struct
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, r"D:\claude\gf\gfport\port\proto")
sys.path.insert(0, r"D:\claude\gf\gfserver\tools")
import dis_tool as dt  # noqa: E402
import rtlit  # noqa: E402
from capstone import Cs, CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN  # noqa: E402

USAGE_BASE = 0x7E5F368
m = dt.m
lo, lc = m.off["stringLiteral"], m.cnt["stringLiteral"]
do, dc = m.off["stringLiteralData"], m.cnt["stringLiteralData"]


def lit_text(i):
    ln, off = struct.unpack_from("<II", m.raw, lo + i * 8)
    if not ln or ln > 1024 or off + ln > dc:
        return None
    return m.raw[do + off:do + off + ln].decode("utf-8", "replace")


po_, pc = m.off["metadataUsagePairs"], m.cnt["metadataUsagePairs"]
PAIRS = np.frombuffer(m.raw, dtype="<u4", count=(pc // 8) * 2,
                      offset=po_).reshape(-1, 2)
DST2LIT = {}
for dst, enc in PAIRS:
    if (int(enc) >> 29) == 5:
        DST2LIT[int(dst)] = int(enc) & 0x1FFFFFFF

# symbol map for bl targets
SYM = Path(r"D:\claude\gf\gfport\port\out\symmap.tsv")
REV = {}
with SYM.open("r", encoding="utf-8", errors="replace") as fh:
    next(fh, None)
    for line in fh:
        p = line.rstrip("\n").split("\t")
        if len(p) < 5:
            continue
        try:
            va = int(p[4], 16)
        except ValueError:
            continue
        if va >= 0:
            REV.setdefault(va, "%s::%s" % (p[2], p[3]))


def slot_text(va):
    try:
        mirror = rtlit.u64(rtlit.BASE + va)
    except Exception:  # noqa: BLE001
        return None
    if not (0x400000000000 < mirror < 0x400200000000):
        return None
    dst = (mirror - rtlit.BASE - USAGE_BASE) // 8
    li = DST2LIT.get(dst)
    return lit_text(li) if li is not None else None


def main():
    rtlit.PID = int(sys.argv[1])
    binf, bbase = sys.argv[2], int(sys.argv[3], 16)
    start = int(sys.argv[4], 16)
    n = int(sys.argv[5]) if len(sys.argv) > 5 else 200
    raw = Path(binf).read_bytes()
    md = Cs(CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN)
    regs = {}
    for ins in md.disasm(raw[start - bbase:start - bbase + n * 4], start):
        note = ""
        ops = ins.op_str
        if ins.mnemonic == "adrp":
            try:
                rd, imm = ops.split(", ")
                regs[rd] = int(imm.replace("#", ""), 16)
            except Exception:  # noqa: BLE001
                pass
        elif ins.mnemonic == "ldr" and "[" in ops:
            try:
                lhs, rest = ops.split(", [", 1)
                base, offs = rest.rstrip("]").split(", #")
                if base in regs and lhs == base:
                    va = regs[base] + int(offs, 16)
                    t = slot_text(va)
                    if t is not None:
                        note = "   ; %#x = %r" % (va, t)
            except Exception:  # noqa: BLE001
                pass
        elif ins.mnemonic in ("bl", "b") and ops.startswith("#"):
            t = int(ops[1:], 16)
            s = REV.get(t)
            if s:
                note = "   -> " + s
        print("  %#x  %-8s %-44s%s" % (ins.address, ins.mnemonic, ops, note))


if __name__ == "__main__":
    main()
