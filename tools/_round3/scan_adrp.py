"""裸扫 ADRP 立即数：找 `adrp xD, <page>`（numpy 位运算，快且省内存）。

用法: python scan_adrp.py 0x7b01000 [0x765d000 ...]
命中后自动看后续 8 条指令里有没有 `ldr xD,[xD,#disp]`（简单 4 字节匹配由
capstone 对单指令解码完成）。
"""
import sys
from pathlib import Path

import numpy as np
from capstone import Cs, CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN

OUT = Path(r"D:\claude\gf\gfport\port\out")
SO = OUT / "arm64-v8a_libil2cpp.so"
CHUNK = 8 << 20

want_disp = {}
args = sys.argv[1:]
for i in range(0, len(args) - 1, 2):
    want_disp[int(args[i], 0)] = int(args[i + 1], 0)
pages = {p: [] for p in want_disp}
print("targets:", [(hex(p), hex(d)) for p, d in want_disp.items()])

md = Cs(CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN)

with open(SO, "rb") as f:
    base = 0
    while True:
        buf = f.read(CHUNK)
        if not buf:
            break
        n = len(buf) // 4
        w = np.frombuffer(buf[:n * 4], dtype="<u4")
        m = (w & 0x9F000000) == 0x90000000
        idx = np.nonzero(m)[0]
        if len(idx):
            for i in idx.tolist():
                x = int(w[i])
                immlo = (x >> 29) & 3
                immhi = (x >> 5) & 0x7FFFF
                imm = (immhi << 2) | immlo
                if imm & (1 << 20):
                    imm -= (1 << 21)
                addr = base + i * 4
                tgt = (addr & ~0xFFF) + (imm << 12)
                if tgt in pages:
                    rd = x & 0x1F
                    pages[tgt].append((addr, rd))
        base += len(buf)

for page, hits in pages.items():
    print("== page %#x : %d adrp hit(s)" % (page, len(hits)))
    for (addr, rd) in hits:
        # 看后续 8 条指令
        with open(SO, "rb") as f:
            f.seek(addr)
            nxt = f.read(8 * 4)
        for ins in md.disasm(nxt, addr + 4):
            ops = ins.op_str
            if ins.mnemonic == "ldr" and ("[x%d, #0x%x]" % (rd, want_disp[page])) in ops:
                print("   ADRP %#x rd=x%d -> ldr %#x  %s" % (addr, rd, ins.address, ops))
                break
