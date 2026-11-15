"""Disassemble a memory-dumped window: dis_va.py <bin> <base_hex> <start_hex> <n_insn>

BL/B targets are annotated with the owning method via symmap.tsv, and each
instruction line is prefixed with its VA so stores/loads can be lined up with
field offsets from proto/fields_of.py.
"""
import sys
from pathlib import Path

from capstone import Cs, CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN

SYM = Path(r"D:\claude\gf\gfport\port\out\symmap.tsv")
rev = {}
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
            rev.setdefault(va, "%s::%s" % (p[2], p[3]))


def main():
    binf = Path(sys.argv[1])
    base = int(sys.argv[2], 16)
    start = int(sys.argv[3], 16)
    n = int(sys.argv[4]) if len(sys.argv) > 4 else 200
    raw = binf.read_bytes()
    off = start - base
    md = Cs(CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN)
    md.detail = False
    code = raw[off:off + n * 4]
    for ins in md.disasm(code, start):
        note = ""
        if ins.mnemonic in ("bl", "b") and ins.op_str.startswith("#"):
            t = int(ins.op_str[1:], 16)
            sym = rev.get(t)
            note = ("   -> " + sym) if sym else ""
        print("  %#x  %-8s %s%s" % (ins.address, ins.mnemonic, ins.op_str, note))


if __name__ == "__main__":
    main()
