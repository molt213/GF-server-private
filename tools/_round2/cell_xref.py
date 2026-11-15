"""扫 libil2cpp.so 找 adrp+ldr 引用某个 .data 池单元（cell）的代码点。

用法: python cell_xref.py <cell_hex> [so_path]
输出: 命中指令 VA 列表（用 va2meth.py 反查所属方法）。

低内存：按 8MB 块读，numpy 只对 adrp 掩码做向量运算。
"""
import sys
from pathlib import Path

import numpy as np

SO = Path(sys.argv[2]) if len(sys.argv) > 2 else \
    Path(r"D:\claude\gf\gfport\port\out\arm64-v8a_libil2cpp.so")
CELL = int(sys.argv[1], 0)
PAGE = CELL & ~0xFFF
DISP = CELL & 0xFFF

CHUNK = 8 << 20
hits = []
with SO.open("rb") as f:
    base = 0
    carry = b""
    while True:
        buf = f.read(CHUNK)
        if not buf:
            break
        data = carry + buf
        n = len(data) - (len(data) % 4)
        words = np.frombuffer(data[:n], dtype="<u4")
        is_adrp = (words & 0x9F000000) == 0x90000000
        idx = np.nonzero(is_adrp)[0]
        if idx.size:
            w = words[idx]
            immlo = ((w >> 29) & 3).astype(np.int64)
            immhi = ((w >> 5) & 0x7FFFF).astype(np.int64)
            imm = (immhi << 2) | immlo
            imm = np.where(imm & (1 << 20), imm - (1 << 21), imm)
            va = base + idx.astype(np.int64) * 4
            page = (va & ~0xFFF) + (imm << 12)
            sel = np.nonzero(page == PAGE)[0]
            for s in sel.tolist():
                i = int(idx[s])                      # word index
                if (i + 1) * 4 + 4 > n:
                    continue
                w2 = int(words[i + 1])
                if (w2 & 0xFFC00000) == 0xF9400000 and ((w2 >> 10) & 0xFFF) * 8 == DISP:
                    hits.append(base + i * 4)
        carry = data[n:]
        base += n
for va in hits:
    print("hit @ %#x" % va)
print("total %d" % len(hits))
