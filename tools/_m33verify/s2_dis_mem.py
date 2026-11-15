# -*- coding: utf-8 -*-
"""S2 复核：从内存段 dump 反汇编指定 VA，解析 adrp(+add/ldr) 目标地址。

用法: python s2_dis_mem.py <va_hex> [<va_hex> ...]
段 dump: tools/_seg_N.bin，每段 8MB，覆盖 VA [N*0x800000, (N+1)*0x800000)。
"""
import struct
import sys
from pathlib import Path

import numpy as np
from capstone import Cs, CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN

SEG_DIR = Path(r"D:\claude\gf\gfserver\tools")
SEG_SZ = 0x800000

sys.path.insert(0, r"D:\claude\gf\gfport\port\meta")
from gfmeta import Meta  # noqa: E402

m = Meta()

# literal 索引 -> 文本
lo, lc = m.off["stringLiteral"], m.cnt["stringLiteral"]
do, dc = m.off["stringLiteralData"], m.cnt["stringLiteralData"]
LIT = {}
for i in range(lc // 8):
    ln, di = struct.unpack_from("<II", m.raw, lo + i * 8)
    if not ln or ln > 2048 or di + ln > dc:
        continue
    LIT[i] = m.raw[do + di:do + di + ln].decode("utf-8", "replace")

# metadataUsagePairs: destinationIndex -> literalIndex(<<29 | type=5)
po_, pc = m.off["metadataUsagePairs"], m.cnt["metadataUsagePairs"]
PAIRS = np.frombuffer(m.raw, dtype="<u4", count=(pc // 8) * 2, offset=po_).reshape(-1, 2)
DEST2LIT = {}
for dest, enc in PAIRS:
    if (enc >> 29) == 5:
        DEST2LIT[int(dest)] = int(enc & 0x1FFFFFFF)

US_VA = None      # 由命令行 --usva 指定；不给则只打印 slot VA
if "--usva" in sys.argv:
    i = sys.argv.index("--usva")
    US_VA = int(sys.argv[i + 1], 0)
    sys.argv = sys.argv[:i] + sys.argv[i + 2:]

md = Cs(CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN)
md.detail = True
CACHE = {}


def seg_for(va):
    n = va // SEG_SZ
    if n not in CACHE:
        p = SEG_DIR / ("_seg_%d.bin" % n)
        CACHE[n] = p.read_bytes() if p.exists() else None
    return CACHE[n]


def peek_str(va):
    b = seg_for(va)
    if b is None:
        return ""
    o = va - (va // SEG_SZ) * SEG_SZ
    blob = b[o:o + 64]
    e = blob.find(b"\x00")
    if e >= 3:
        s = blob[:e]
        if sum(1 for c in s if 0x20 <= c < 0x7f) / len(s) > 0.85:
            return ' "%s"' % s.decode("ascii", "replace")
    return ""


for a in sys.argv[1:]:
    va0 = int(a, 0)
    b = seg_for(va0)
    print("\n" + "=" * 96)
    print("0x%x  (seg %d)" % (va0, va0 // SEG_SZ))
    print("=" * 96)
    if b is None:
        print("   <段 dump 缺失>")
        continue
    o = va0 - (va0 // SEG_SZ) * SEG_SZ
    regs = {}
    for insn in md.disasm(b[o:o + 4 * 200], va0):
        note = ""
        if insn.mnemonic == "adrp" and len(insn.operands) == 2:
            regs[insn.reg_name(insn.operands[0].reg)] = insn.operands[1].imm
            note = " page=0x%x" % insn.operands[1].imm
        elif insn.mnemonic in ("add", "ldr") and len(insn.operands) == 3:
            rn = None
            if insn.operands[1].type == 3:
                rn = insn.reg_name(insn.operands[1].mem.base)
            if rn in regs:
                base = regs[rn]
                op2 = insn.operands[2]
                tgt = None
                if op2.type == 2:
                    tgt = base + op2.imm
                elif op2.type == 3:
                    tgt = base + op2.mem.disp
                if tgt is not None:
                    note = "  -> 0x%x" % tgt
                    lit = None
                    if US_VA is not None and tgt >= US_VA:
                        d = (tgt - US_VA) // 8
                        li = DEST2LIT.get(d)
                        if li is not None and (tgt - US_VA) % 8 == 0:
                            lit = LIT.get(li)
                            note += "  slot dest=%d literal=%r" % (d, lit)
                    if lit is None:
                        note += peek_str(tgt)
        elif insn.mnemonic in ("bl", "b") and len(insn.operands) == 1 and insn.operands[0].type == 2:
            note = "  -> 0x%x" % insn.operands[0].imm
        print("  0x%x  %-8s %-44s%s" % (insn.address, insn.mnemonic, insn.op_str, note))
