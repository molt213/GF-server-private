"""Annotate a decrypted code window: literals via metadataUsage slots, BL targets via symmap.

usage:
  python re_annotate.py <binfile> <file_off_hex> <va_hex> <size_hex> [--no-lit]

The binfile is a raw /proc/<pid>/mem dump starting at a page boundary; file_off
is the offset of the code inside that dump, va is the link-time VA of that code.
Literal resolution is the same two-level chain as lit_slot.py (REL -> usage bss
-> metadataUsagePairs -> stringLiteral), so it works even though the file copy of
this method is encrypted.
"""
import struct
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, r"D:\claude\gf\gfport\port\meta")
from gfmeta import Meta  # noqa: E402
from capstone import Cs, CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN  # noqa: E402
from capstone.arm64 import ARM64_OP_MEM  # noqa: E402

OUT = Path(r"D:\claude\gf\gfport\port\out")
USAGE_BASE = 0x7E5F368


def load_syms():
    rev = {}
    p = OUT / "symmap.tsv"
    if not p.exists():
        return rev
    with p.open("r", encoding="utf-8", errors="replace") as fh:
        head = fh.readline().rstrip("\n").split("\t")
        idx = {n: i for i, n in enumerate(head)}
        for line in fh:
            c = line.rstrip("\n").split("\t")
            if len(c) < len(head):
                continue
            try:
                va = int(c[idx.get("va", 4)], 0)
            except (ValueError, KeyError):
                continue
            if va >= 0:
                rev.setdefault(va, "%s::%s" % (c[idx.get("type", 2)],
                                               c[idx.get("method", 3)]))
    return rev


def load_lits():
    m = Meta()
    po, pc = m.off["metadataUsagePairs"], m.cnt["metadataUsagePairs"]
    pairs = np.frombuffer(m.raw, dtype="<u4", count=(pc // 8) * 2,
                          offset=po).reshape(-1, 2)
    dst2enc = {int(a): int(b) for a, b in pairs}
    lo, lc = m.off["stringLiteral"], m.cnt["stringLiteral"]
    do, dc = m.off["stringLiteralData"], m.cnt["stringLiteralData"]
    ltbl = m.raw[lo:lo + lc]
    ldata = m.raw[do:do + dc]

    def lit(i):
        ln, di = struct.unpack_from("<II", ltbl, i * 8)
        return ldata[di:di + ln].decode("utf-8", "replace")

    roff = np.load(OUT / "cg_roff.npy")
    radd = np.load(OUT / "cg_radd.npy")
    mask = (radd >= USAGE_BASE) & (radd < USAGE_BASE + 8 * 200000)
    rel = dict(zip(roff[mask].tolist(), radd[mask].tolist()))

    def cell2str(cell):
        a = rel.get(cell)
        if a is None:
            return None
        dst = (a - USAGE_BASE) // 8
        enc = dst2enc.get(dst)
        if enc is None or (enc >> 29) != 5:
            return None
        try:
            return lit(enc & 0x1FFFFFFF)
        except Exception:  # noqa: BLE001
            return None

    return cell2str


def main():
    path = Path(sys.argv[1])
    off = int(sys.argv[2], 0)
    va = int(sys.argv[3], 0)
    size = int(sys.argv[4], 0)
    no_lit = "--no-lit" in sys.argv
    raw = path.read_bytes()[off:off + size]
    rev = load_syms()
    cell2str = None if no_lit else load_lits()
    md = Cs(CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN)
    md.detail = True
    page = {}
    for ins in md.disasm(raw, va):
        note = ""
        if ins.mnemonic == "adrp" and len(ins.operands) == 2:
            page[ins.reg_name(ins.operands[0].reg)] = ins.operands[1].imm
        elif ins.mnemonic in ("bl", "b") and ins.operands:
            tgt = ins.operands[0].imm & 0xFFFFFFFFFFFFFFFF
            if tgt in rev:
                note = "   ; " + rev[tgt]
        elif cell2str is not None and ins.mnemonic in ("ldr", "str") \
                and len(ins.operands) == 2 and ins.operands[1].type == ARM64_OP_MEM:
            op = ins.operands[1]
            base = ins.reg_name(op.mem.base)
            if base in page:
                s = cell2str(page[base] + op.mem.disp)
                if s is not None:
                    note = "   ; %r" % s
        print("  %#010x  %-8s %-28s%s" % (ins.address, ins.mnemonic,
                                          ins.op_str, note))


main()
