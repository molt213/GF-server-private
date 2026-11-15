"""扫 .so 找 BL <target> 的调用点（低内存：按块读，逐 4 字节试解码）。

用法: python find_callers.py <target_va_hex> [<so_path>]

ARM64 BL: 位 31..26 == 0b100101，imm26 = (T - A) >> 2（有符号）。
命中时打印调用点 VA，并用 symmap.tsv 反查所属方法名。
"""
import os
import struct
import sys
from pathlib import Path

OUT = Path(r"D:\claude\gf\gfport\port\out")
SO = Path(sys.argv[2]) if len(sys.argv) > 2 else OUT / "arm64-v8a_libil2cpp.so"
TARGET = int(sys.argv[1], 16)

# symmap.tsv: 方法名 -> va/size（列序见其它工具用法，这里宽松解析）
syms = []
p = OUT / "symmap.tsv"
if p.exists():
    with p.open("r", encoding="utf-8", errors="replace") as fh:
        head = fh.readline().rstrip("\n").split("\t")
        idx = {n: i for i, n in enumerate(head)}
        for line in fh:
            c = line.rstrip("\n").split("\t")
            if len(c) < len(head):
                continue
            try:
                va = int(c[idx.get("va", 1)], 0)
                size = int(c[idx.get("size", 2)], 0)
            except (ValueError, KeyError):
                continue
            syms.append((va, size, c[0]))
syms.sort()


def owner(va):
    lo, hi = 0, len(syms)
    while lo < hi:
        mid = (lo + hi) // 2
        if syms[mid][0] <= va:
            lo = mid + 1
        else:
            hi = mid
    if lo == 0:
        return "?"
    bva, bsize, bname = syms[lo - 1]
    return bname if bva <= va < bva + bsize else "?+0x%x" % (va - bva)


CHUNK = 1 << 20
hits = 0
size = SO.stat().st_size
with SO.open("rb") as f:
    base = 0
    while base < size:
        buf = f.read(CHUNK)
        if not buf:
            break
        n = len(buf) - (len(buf) % 4)
        for off in range(0, n, 4):
            w = struct.unpack_from("<I", buf, off)[0]
            if (w >> 26) != 0b100101:
                continue
            imm = w & 0x3FFFFFF
            if imm & (1 << 25):
                imm -= 1 << 26
            a = base + off
            if a + imm * 4 == TARGET:
                hits += 1
                print("call @ 0x%x  <- %s" % (a, owner(a)))
        base += n
        if n != len(buf):
            break
print("hits:", hits)
