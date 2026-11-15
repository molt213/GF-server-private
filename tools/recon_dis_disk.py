"""Disk-based disassembler (no live process needed).

Usage: python recon_dis_disk.py <gi> [--max N]
  gi = symmap.tsv global index column.
Annotates bl/b targets with symmap names and adrp+add/ldr with rodata strings.
Falls back to nothing -- if the method body is anti-cheat-encrypted on disk
(the bytes will look like garbage), use recon_dis.py against a live PID instead.
"""
import struct
import sys

import numpy as np

OUT = r"D:\claude\gf\gfport\port\out"
SO = OUT + r"\arm64-v8a_libil2cpp.so"
NPZ = OUT + r"\symmap.npz"
TSV = OUT + r"\symmap.tsv"


def load_segments():
    with open(SO, "rb") as f:
        hdr = f.read(64)
        e_phoff, = struct.unpack_from("<Q", hdr, 0x20)
        e_phentsize, e_phnum = struct.unpack_from("<HH", hdr, 0x36)
        f.seek(e_phoff)
        ph = f.read(e_phentsize * e_phnum)
    segs = []
    for i in range(e_phnum):
        o = i * e_phentsize
        p_type, p_flags = struct.unpack_from("<II", ph, o)
        p_off, p_va, _pa, p_fsz, _msz = struct.unpack_from("<QQQQQ", ph, o + 8)
        if p_type == 1:
            segs.append((p_va, p_fsz, p_off, p_flags))
    return segs


def main():
    gi = int(sys.argv[1])
    cap = 400
    if "--max" in sys.argv:
        cap = int(sys.argv[sys.argv.index("--max") + 1])
    d = np.load(NPZ)
    mi, va = d["mi"], d["va"]
    gi2row = {int(g): r for r, g in enumerate(mi)}
    row = gi2row.get(gi)
    if row is None or int(va[row]) <= 0:
        raise SystemExit("gi %d not found" % gi)
    vaddr = int(va[row])
    srt = np.sort(va[va > vaddr])
    size = min(int(srt[0]) - vaddr, 0x8000) if len(srt) else 0x1000
    segs = load_segments()
    disk = None
    for s_va, fsz, s_off, fl in segs:
        if s_va <= vaddr < s_va + fsz:
            with open(SO, "rb") as f:
                f.seek(s_off + (vaddr - s_va))
                disk = f.read(size)
            break
    if disk is None:
        raise SystemExit("VA %#x not in any PT_LOAD" % vaddr)

    names = {}
    with open(TSV, "r", encoding="utf-8", errors="replace") as f:
        next(f)
        for line in f:
            parts = line.rstrip("\n").split("\t")
            if len(parts) < 6:
                continue
            try:
                names[int(parts[1])] = parts[0]
            except ValueError:
                continue
    va2gi = {int(v): int(g) for g, v in zip(mi, va) if v > 0}

    from capstone import Cs, CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN
    from capstone.arm64 import ARM64_OP_IMM, ARM64_OP_REG

    def ro_bytes(v, n=96):
        for s_va, fsz, s_off, fl in segs:
            if s_va <= v < s_va + fsz and not (fl & 1):
                with open(SO, "rb") as f2:
                    f2.seek(s_off + (v - s_va))
                    return f2.read(n)
        return None

    md = Cs(CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN)
    md.detail = True
    print("# gi=%d va=%#x size=%#x (disk)" % (gi, vaddr, size))
    pending_page = None
    for ins in md.disasm(disk, vaddr):
        line = "  %#010x  %-8s %s" % (ins.address, ins.mnemonic, ins.op_str)
        if ins.mnemonic in ("bl", "b") and ins.operands:
            tgt = ins.operands[0].imm
            if tgt in va2gi:
                line += "   ; -> %s (gi=%d)" % (names.get(va2gi[tgt], "?"), va2gi[tgt])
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
                            line += '   ; %r' % txt
                    except UnicodeDecodeError:
                        pass
            pending_page = None
        print(line)
        cap -= 1
        if cap <= 0:
            print("  ... (truncated)")
            break


main()
