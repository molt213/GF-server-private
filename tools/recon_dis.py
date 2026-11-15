"""Recon wrapper for dump_rt_dis: resolve symmap.tsv `gi` -> symmap.npz row,
dump method body from live process memory, annotate bl targets with names.

Usage:
  GF_PID=13209 GF_SERIAL=127.0.0.1:16384 python recon_dis.py <gi> [--max N]

Reuses dump_rt_dis.py's mem reader by importing it as a module.
"""
import os
import subprocess
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dump_rt_dis as rt  # noqa: E402

OUT = rt.OUT
NPZ = OUT / "symmap.npz"
TSV = OUT / "symmap.tsv"


def load_maps():
    d = np.load(NPZ)
    mi = d["mi"]
    va = d["va"]
    gi2row = {}
    for row, g in enumerate(mi):
        gi2row[int(g)] = row
    names = {}
    with open(TSV, "r", encoding="utf-8", errors="replace") as f:
        next(f)
        for line in f:
            parts = line.rstrip("\n").split("\t")
            if len(parts) < 6:
                continue
            try:
                g = int(parts[1])
            except ValueError:
                continue
            names[g] = parts[0]
    return d, va, gi2row, names


def main():
    gi = int(sys.argv[1])
    cap = 400
    if "--max" in sys.argv:
        cap = int(sys.argv[sys.argv.index("--max") + 1])
    d, va, gi2row, names = load_maps()
    row = gi2row.get(gi)
    if row is None or int(va[row]) <= 0:
        raise SystemExit("gi %d not found" % gi)
    vaddr = int(va[row])
    m = d["mi"]
    # size = next VA strictly greater, within same array (approx; fine for recon)
    import bisect
    srt = np.sort(va[va > vaddr])
    size = min(int(srt[0]) - vaddr, 0x8000) if len(srt) else 0x1000
    base = rt.maps_base() or rt.BASE
    # NOTE: rt.read_mem merges dd stderr (75 junk bytes per page) because adb
    # exec-out forwards it; use shell-string form with 2>/dev/null instead.
    def read_mem(addr, n):
        start = addr & ~(rt.PAGE - 1)
        end = addr + n
        chunks = []
        pg = start
        while pg < end:
            r = subprocess.run(
                [rt.ADB, "-s", rt.SERIAL, "exec-out",
                 "dd if=/proc/%s/mem bs=%d skip=%d count=1 2>/dev/null"
                 % (rt.PID, rt.PAGE, pg // rt.PAGE)],
                capture_output=True)
            data = r.stdout or b""
            if len(data) < rt.PAGE:
                data = data.ljust(rt.PAGE, b"\0")
            chunks.append(data)
            pg += rt.PAGE
        blob = b"".join(chunks)
        off = addr - start
        return blob[off:off + n]

    code = read_mem(base + vaddr, size)

    # reverse map VA -> name for bl annotation
    va2name = {}
    for g, r in gi2row.items():
        v = int(va[r])
        if v > 0 and g in names:
            va2name.setdefault(v, names[g])

    from capstone import Cs, CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN
    from capstone.arm64 import ARM64_OP_IMM, ARM64_OP_REG

    segs = rt.segments()

    def ro_bytes(v, n=96):
        for s_va, fsz, s_off, fl in segs:
            if s_va <= v < s_va + fsz and not (fl & 1):
                with open(rt.SO, "rb") as f2:
                    f2.seek(s_off + (v - s_va))
                    return f2.read(n)
        return None

    md = Cs(CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN)
    md.detail = True
    print("# gi=%d row=%d va=%#x size=%#x base=%#x" % (gi, row, vaddr, size, base))
    pending_page = None
    for ins in md.disasm(code, vaddr):
        line = "  %#010x  %-8s %s" % (ins.address, ins.mnemonic, ins.op_str)
        if ins.mnemonic in ("bl", "b") and ins.operands:
            tgt = ins.operands[0].imm
            if tgt in va2name:
                line += "   ; -> %s (gi=%d)" % (va2name[tgt],
                                                int(m[np.nonzero(va == tgt)[0][0]]))
        if ins.mnemonic == "adrp" and len(ins.operands) == 2:
            pending_page = ins.operands[1].imm
        elif ins.mnemonic in ("add", "ldr") and len(ins.operands) == 3 \
                and ins.operands[1].type == ARM64_OP_REG \
                and ins.operands[2].type == ARM64_OP_IMM:
            target = ins.operands[2].imm
            if ins.mnemonic == "add" and pending_page is not None:
                target = pending_page + target
            b = ro_bytes(target)
            if b:
                z = b.find(b"\0")
                if 2 < z < 90:
                    try:
                        txt = b[:z].decode("utf-8")
                        if all(32 <= ord(c) < 127 for c in txt):
                            line += "   ; %r" % txt
                    except UnicodeDecodeError:
                        pass
            pending_page = None
        print(line)
        cap -= 1
        if cap <= 0:
            print("  ... (truncated)")
            break


main()
