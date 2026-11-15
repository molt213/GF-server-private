# -*- coding: utf-8 -*-
"""反汇编任意 VA 窗口 + 字面量/call 标注（自包含，不 exec 任何外部代码）。

用法: python tools/_m33verify/dis_va_lits.py <VA> [n_insn]

数据来源与 method_lits.py / dis_one.py 相同：
  D:\\claude\\gf\\gfport\\port\\out\\arm64-v8a_libil2cpp.so
  gfport\\port\\out\\cg_roff.npy / cg_radd.npy（usage slot -> rodata 偏移）
  gfport\\port\\proto\\dis_tool 的 metadata（stringLiteral / metadataUsagePairs）
"""
import re
import struct
import sys
from pathlib import Path

import numpy as np

OUT = Path(r"D:\claude\gf\gfport\port\out")
sys.path.insert(0, str(OUT.parent / "proto"))
import dis_tool as dt  # noqa: E402

USAGE_BASE = 0x7E5F368
R_OFF = np.load(OUT / "cg_roff.npy")
R_ADD = np.load(OUT / "cg_radd.npy")
rev = {}
for off, add in zip(R_OFF, R_ADD):
    rev.setdefault(int(off), []).append(int(add))
po_, pc = dt.m.off["metadataUsagePairs"], dt.m.cnt["metadataUsagePairs"]
PAIRS = np.frombuffer(dt.m.raw, dtype="<u4", count=(pc // 8) * 2,
                      offset=po_).reshape(-1, 2)
by_dest = {}
for d, k in PAIRS:
    if (int(k) >> 29) == 5:
        by_dest.setdefault(int(d), int(k) & 0x1FFFFFFF)


def lit_text(i):
    lo, do, dc = (dt.m.off["stringLiteral"], dt.m.off["stringLiteralData"],
                  dt.m.cnt["stringLiteralData"])
    ln, off = struct.unpack_from("<Ii", dt.m.raw, lo + i * 8)
    if 0 < ln <= 1024 and 0 <= off and off + ln <= dc:
        try:
            return dt.m.raw[do + off:do + off + ln].decode("utf-8")
        except UnicodeDecodeError:
            pass
    return dt._MEMLIT(i)


def resolve(slot):
    out = []
    for add in rev.get(slot, []):
        li = by_dest.get((add - USAGE_BASE) // 8)
        if li is not None:
            out.append(lit_text(li))
    return out


# va -> 方法名反查（symmap）
D = np.load(OUT / "symmap.npz")
VA = D["va"]
good = VA > 0
vmap = {int(VA[i]): int(i) for i in np.nonzero(good)[0]}


def mname(midx):
    return "method_%d" % midx


def main():
    va0 = int(sys.argv[1], 0)
    cap = int(sys.argv[2]) if len(sys.argv) > 2 else 400
    raw = (OUT / "arm64-v8a_libil2cpp.so").read_bytes()
    from capstone import Cs, CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN
    md = Cs(CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN)
    md.detail = True
    adrp = {}
    n = 0
    for ins in md.disasm(raw[va0:va0 + cap * 4], va0):
        note = ""
        args = ins.op_str
        if ins.mnemonic == "adrp":
            mm = re.search(r"x(\d+), #(0x[0-9a-f]+)", args)
            if mm:
                adrp[mm.group(1)] = int(mm.group(2), 16)
        elif ins.mnemonic == "ldr":
            mm = re.search(r"x(\d+), \[x(\d+), #(0x[0-9a-f]+)\]", args)
            if mm and mm.group(2) in adrp:
                slot = adrp[mm.group(2)] + int(mm.group(3), 16)
                lits = resolve(slot)
                if lits:
                    note = "   ; literal %r" % (lits[0],)
                adrp.pop(mm.group(2), None)
        elif ins.mnemonic in ("bl", "b") and ins.operands:
            tgt = ins.operands[0].imm
            note = "   ; -> 0x%x%s" % (tgt, " (method entry)" if tgt in vmap else "")
        print("  0x%08x  %-8s %-44s%s" % (ins.address, ins.mnemonic, args, note))
        n += 1
        if n >= cap:
            print("  ... truncated")
            break


main()
