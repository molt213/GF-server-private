# -*- coding: utf-8 -*-
"""从内存段 dump（tools/_seg_N.bin，8MB/段，VA=n*0x800000+off）反汇编 + 解析字面量。

给磁盘上加密（读出来是乱码）的方法用。字面量解析复用 method_lits.py 的两张表：
  cg_roff.npy/cg_radd.npy: 数据单元 VA -> 重定位 addend（= usage slot VA）
  metadataUsagePairs kind5: usage slot dest -> stringLiteral 下标
即：adrp+ldr 指向的数据单元 VA -> rev[cell] -> by_dest[(add-USAGE_BASE)//8] -> 文本。

用法: python tools/_m33verify/dis_seg_lits.py <VA> [n_insn]
"""
import re
import struct
import sys
from pathlib import Path

import numpy as np

SEG_DIR = Path(r"D:\claude\gf\gfserver\tools")
SEG_SZ = 0x800000
USAGE_BASE = 0x7E5F368
OUT = Path(r"D:\claude\gf\gfport\port\out")

sys.path.insert(0, str(OUT.parent / "proto"))
import dis_tool as dt  # noqa: E402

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


def resolve_cell(cell):
    out = []
    for add in rev.get(cell, []):
        li = by_dest.get((add - USAGE_BASE) // 8)
        if li is not None:
            out.append(lit_text(li))
    return out


# 方法名反查（symmap.VA 是真实运行时地址，来自 methodPointers 表）
D = np.load(OUT / "symmap.npz")
VA = D["va"]
vmap = {int(VA[i]): int(i) for i in np.nonzero(VA > 0)[0]}


def sname(midx):
    return "%s::%s" % (dt.full[int(dt.mtype[midx])], dt.mname[midx])


_CACHE = {}


def seg(va):
    n = va // SEG_SZ
    if n not in _CACHE:
        p = SEG_DIR / ("_seg_%d.bin" % n)
        _CACHE[n] = p.read_bytes() if p.exists() else None
    return _CACHE[n]


def main():
    va0 = int(sys.argv[1], 0)
    cap = int(sys.argv[2]) if len(sys.argv) > 2 else 400
    b = seg(va0)
    if b is None:
        raise SystemExit("segment dump missing for %#x" % va0)
    off = va0 - (va0 // SEG_SZ) * SEG_SZ
    from capstone import Cs, CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN
    md = Cs(CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN)
    md.detail = True
    adrp = {}
    n = 0
    for ins in md.disasm(b[off:off + cap * 4], va0):
        note = ""
        args = ins.op_str
        if ins.mnemonic == "adrp":
            mm = re.search(r"x(\d+), #(0x[0-9a-f]+)", args)
            if mm:
                adrp[mm.group(1)] = int(mm.group(2), 16)
        elif ins.mnemonic in ("ldr", "add"):
            mm = re.search(r"x(\d+), \[x(\d+), #(0x[0-9a-f]+)\]", args)
            if mm and mm.group(2) in adrp:
                cell = adrp[mm.group(2)] + int(mm.group(3), 16)
                lits = resolve_cell(cell)
                if lits:
                    note = "   ; literal %r" % (lits[0],)
                adrp.pop(mm.group(2), None)
        elif ins.mnemonic in ("bl", "b") and ins.operands:
            tgt = ins.operands[0].imm
            if tgt in vmap:
                note = "   ; %s" % sname(vmap[tgt])
        print("  0x%08x  %-8s %-44s%s" % (ins.address, ins.mnemonic, args, note))
        n += 1
        if n >= cap:
            print("  ... truncated")
            break


main()
