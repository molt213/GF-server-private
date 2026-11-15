"""在内存代码段 dump（_seg_*.bin，各 8MB，vaddr=idx*0x800000 起）里扫
adrp+ldr 对 fix 槽位（0x765da98 / 0x7a4dbf8 / 镜像 0x7f32ee8）的引用。

用法: python fx_segscan.py
"""
import numpy as np
from capstone import Cs, CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN

SLOTS = {0x765DA98, 0x7A4DBF8, 0x7F32EE8}
SEGBASE = 0x800000
md = Cs(CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN)

hits = []
for k in range(15):
    raw = open(r"D:\claude\gf\gfserver\tools\_seg_%d.bin" % k, "rb").read()
    W = np.frombuffer(raw, dtype="<u4")
    a = np.nonzero((W & 0x9F000000) == 0x90000000)[0]
    base = k * SEGBASE
    for i in a.tolist():
        w = int(W[i])
        immhi = (w >> 5) & 0x7FFFF
        immlo = (w >> 29) & 3
        imm = (immhi << 2) | immlo
        if imm & (1 << 20):
            imm -= 1 << 21
        site = base + i * 4
        page = (site & ~0xFFF) + (imm << 12)
        for j in (i + 1, i + 2, i + 3):
            if j >= len(W):
                break
            w2 = int(W[j])
            if (w2 & 0x3B000000) != 0x39000000:
                continue
            scale = (1, 2, 4, 8)[(w2 >> 30) & 3]
            off = ((w2 >> 10) & 0xFFF) * scale
            va = page + off
            if va in SLOTS:
                hits.append((site, va))
    del raw, W

sys_path = r"D:\claude\gf\gfport\port\out\symmap.tsv"
rev = {}
with open(sys_path, "r", encoding="utf-8", errors="replace") as fh:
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
import bisect
vas = sorted(rev)

for site, va in hits:
    i = bisect.bisect_right(vas, site) - 1
    owner = rev[vas[i]] if i >= 0 else "?"
    print("site %#x -> slot %#x   in %s (+%#x)" % (site, va, owner, site - vas[i]))
print("total: %d" % len(hits))
