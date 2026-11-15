# -*- coding: utf-8 -*-
"""S2 复核用轻量反汇编：<va> ... 打印每个 adrp(+add/ldr) 解析出的地址与字符串窥视。

自带 symmap 反查（方法名），.so 路径用 gfport 下的真实文件。
"""
import struct
import sys
from pathlib import Path

import numpy as np
from capstone import Cs, CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN

SO = Path(r"D:\claude\gf\gfport\port\out\arm64-v8a_libil2cpp.so")
SYM = Path(r"D:\claude\gf\gfport\port\out\symmap.tsv")

raw = SO.read_bytes()
SEG = []
e_phoff, = struct.unpack_from("<Q", raw, 0x20)
e_phentsize, e_phnum = struct.unpack_from("<HH", raw, 0x36)
for i in range(e_phnum):
    o = e_phoff + i * e_phentsize
    t, fl = struct.unpack_from("<II", raw, o)
    po, pv, pa, pf, pm, al = struct.unpack_from("<QQQQQQ", raw, o + 8)
    if t == 1:
        SEG.append((po, pv, pf, pm, fl))     # (offset, vaddr, filesz, memsz, flags)


def v2o(v):
    for po, pv, filesz, memsz, fl in SEG:
        if pv <= v < pv + filesz:
            return po + (v - pv)
    return None


rev = {}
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
            rev.setdefault(va, "%s::%s" % (p[2], p[3]))


def peek(va, n=64):
    off = v2o(va)
    if off is None:
        return "<unmapped>"
    blob = raw[off:off + n]
    e = blob.find(b"\x00")
    if e >= 3:
        s = blob[:e]
        if sum(1 for c in s if 0x20 <= c < 0x7f) / len(s) > 0.85:
            return '"%s"' % s.decode("ascii", "replace")
    return "[%s]" % blob[:12].hex(" ")


md = Cs(CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN)
md.detail = True
for a in sys.argv[1:]:
    va0 = int(a, 0)
    print("\n" + "=" * 90)
    print("0x%x   %s" % (va0, rev.get(va0, "(internal)")))
    print("=" * 90)
    off = v2o(va0)
    if off is None:
        print("   <not mapped>")
        continue
    regs = {}
    n = 0
    for insn in md.disasm(raw[off:off + 4 * 140], va0):
        note = ""
        if insn.mnemonic == "adrp" and len(insn.operands) == 2:
            rd = insn.reg_name(insn.operands[0].reg)
            imm = insn.operands[1].imm
            regs[rd] = imm
            note = "  page=0x%x" % imm
        elif insn.mnemonic in ("add", "ldr") and len(insn.operands) == 3:
            op2 = insn.operands[2]
            rn = insn.reg_name(insn.operands[1].mem.base) if insn.operands[1].type == 3 else None
            if rn in regs:
                base = regs[rn]
                if op2.type == 2:      # imm
                    tgt = base + op2.imm
                elif op2.type == 3:    # mem
                    tgt = base + op2.mem.disp
                else:
                    tgt = None
                if tgt is not None:
                    note = "  -> 0x%x %s" % (tgt, peek(tgt))
        elif insn.mnemonic in ("bl", "b") and len(insn.operands) == 1 and insn.operands[0].type == 2:
            t = insn.operands[0].imm
            note = "  -> %s" % rev.get(t, hex(t))
        print("  0x%x  %-8s %-42s%s" % (insn.address, insn.mnemonic,
                                        insn.op_str, note))
        n += 1
        if n > 120:
            break
