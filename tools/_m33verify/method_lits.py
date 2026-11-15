# -*- coding: utf-8 -*-
"""S1 复核辅助：反汇编一个方法，把每条 adrp+ldr 的 slot 解析成字符串字面量。

用法: python tools/_m33verify/method_lits.py <meta_method_index> [max_insn]

复用 dis_one.py（子进程）+ slot2lit_static 的 slot->literal 映射。
"""
import re
import subprocess
import sys

HERE = r"D:\claude\gf\gfserver\tools"

sys.path.insert(0, HERE)
import importlib.util  # noqa: E402

spec = importlib.util.spec_from_file_location(
    "s2l", r"D:\claude\gf\gfserver\tools\_m33verify\slot2lit_static.py")
# 该模块在 import 时会执行（无 argv 时只建映射），直接复用其 rev/by_dest
import struct  # noqa: E402
import numpy as np  # noqa: E402

sys.path.insert(0, r"D:\claude\gf\gfport\port\proto")
import dis_tool as dt  # noqa: E402

USAGE_BASE = 0x7E5F368
R_OFF = np.load(r"D:\claude\gf\gfport\port\out\cg_roff.npy")
R_ADD = np.load(r"D:\claude\gf\gfport\port\out\cg_radd.npy")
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


midx = int(sys.argv[1])
mx = sys.argv[2] if len(sys.argv) > 2 else "4000"
r = subprocess.run([sys.executable, "dis_one.py", str(midx), "--max", mx],
                   cwd=HERE, capture_output=True, text=True, timeout=1200)
lines = r.stdout.splitlines()
print(lines[0] if lines else "(no output)")
adrp = {}
n = 0
for ln in lines[1:]:
    m = re.match(r"\s*(0x[0-9a-f]+)\s+(\w+)\s+(.*)$", ln)
    if not m:
        continue
    addr, op, args = m.group(1), m.group(2), m.group(3)
    if op == "adrp":
        mm = re.search(r"x(\d+), #(0x[0-9a-f]+)", args)
        if mm:
            adrp[mm.group(1)] = int(mm.group(2), 16)
    elif op == "ldr":
        mm = re.search(r"x(\d+), \[x(\d+), #(0x[0-9a-f]+)\]", args)
        if mm and mm.group(2) in adrp:
            slot = adrp[mm.group(2)] + int(mm.group(3), 16)
            lits = resolve(slot)
            if lits:
                print("  %s  slot=%#x -> %r" % (addr, slot, lits[0]))
                n += 1
            adrp.pop(mm.group(2), None)
print("resolved literal loads:", n)
