"""扫描 .so：谁用 `adrp xD,<page>; ldr xD,[xD,#disp]` 读了某个字面量槽（低内存分块流式）。

用法: python find_slot_users.py 0x7b01000 0x8d0 [0x765d000 0xd88 ...]
输出: 命中 VA + 所属方法名（symmap.npz 反查）。
"""
import struct
import sys
from pathlib import Path

import numpy as np
from capstone import Cs, CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN

OUT = Path(r"D:\claude\gf\gfport\port\out")
SO = OUT / "arm64-v8a_libil2cpp.so"
CHUNK = 4 << 20

targets = set()
args = sys.argv[1:]
for i in range(0, len(args) - 1, 2):
    page = int(args[i], 0)
    disp = int(args[i + 1], 0)
    targets.add((page, disp))
print("targets:", [(hex(p), hex(d)) for p, d in sorted(targets)])

D = np.load(OUT / "symmap.npz")
VA = D["va"].astype(np.int64)
order = np.argsort(VA)
sva = VA[order]

sys.path.insert(0, r"D:\claude\gf\gfport\port\meta")
from gfmeta import Meta  # noqa: E402
M = Meta()


def name_at(off):
    pos = int(np.searchsorted(sva, off, "right")) - 1
    if pos < 0:
        return "(none)"
    j = int(order[pos])
    nm = M.s(M.i32("methods", j, 0)) or "?"
    decl = M.i32("methods", j, 4)
    try:
        tn = M.type_name(decl)
    except Exception:
        tn = "?t%d" % decl
    return "%s::%s(+%#x)" % (tn, nm, off - int(VA[j]))


md = Cs(CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN)
md.detail = False
hits = 0
with open(SO, "rb") as f:
    base = 0
    cur = {}
    while True:
        buf = f.read(CHUNK)
        if not buf:
            break
        for ins in md.disasm_lite(buf, base):
            a, size, mn, ops = ins
            if mn == "adrp":
                try:
                    reg, imm = ops.split(", ")
                    cur[reg] = int(imm.lstrip("#"), 0)
                except ValueError:
                    cur.clear()
                continue
            if mn == "ldr" and cur:
                parts = ops.split(", ")
                if len(parts) == 2 and parts[1].startswith("["):
                    reg = parts[0]
                    m = parts[1][1:-1].split(", #")
                    if len(m) == 2 and m[0] == reg:
                        page = cur.get(reg)
                        if page is not None:
                            cell = page + int(m[1], 0)
                            for (p, d) in targets:
                                if cell == p + d:
                                    print("  hit %#x  (%s)  %s" % (a, name_at(a), ops))
                                    hits += 1
                cur.clear()
                continue
            if mn.startswith("b") or mn in ("ret", "cbz", "cbnz", "tbz", "tbnz"):
                cur.clear()
        base += len(buf)
print("hits=%d" % hits)
