"""字面量 -> 代码引用 解析器（M4 两级间接法的脚本化）。

用法: python lit_xref.py <literal-text> [more-literal ...]

链路: stringLiteral[i] --metadataUsagePairs--> destinationIndex
      --metadataUsages(0x7589f18 + 8*d)--> .bss 槽地址
      --扫 RX 段 adrp+ldr--> 引用点 -> 所属方法(symmap 反查)
"""
import struct
import sys

import numpy as np

sys.path.insert(0, r"D:\claude\gf\gfport\port\meta")
sys.path.insert(0, r"D:\claude\gf\gfport\port\proto")
from gfmeta import Meta  # noqa: E402

SO_PATH = r"D:\claude\gf\gfport\port\out\arm64-v8a_libil2cpp.so"
US_VA = 0x7589F18   # metadataUsages 数组 VA（M4 定案）

m = Meta()
raw = open(SO_PATH, "rb").read()

# ELF: va -> file offset
e_phoff, = struct.unpack_from("<Q", raw, 0x20)
e_phentsize, e_phnum = struct.unpack_from("<HH", raw, 0x36)
SEG = []
for i in range(e_phnum):
    o = e_phoff + i * e_phentsize
    t, fl = struct.unpack_from("<II", raw, o)
    po, pv, pf, filesz = struct.unpack_from("<QQQQ", raw, o + 8)
    if t == 1:
        SEG.append((po, pv, pf, fl))


def v2o(v):
    for po, pv, pf, fl in SEG:
        if pv <= v < pv + pf:
            return po + (v - pv)
    return None


# ---- literal index ---------------------------------------------------------
lo, lc = m.off["stringLiteral"], m.cnt["stringLiteral"]
do, dc = m.off["stringLiteralData"], m.cnt["stringLiteralData"]
want = sys.argv[1:]
idx_of = {}
for i in range(lc // 8):
    ln, off = struct.unpack_from("<II", m.raw, lo + i * 8)
    if not ln or ln > 96 or off + ln > dc:
        continue
    s = m.raw[do + off: do + off + ln]
    if s in [w.encode() for w in want]:
        idx_of[s.decode()] = i
print("literal indices:", idx_of)

# ---- pairs -> destinationIndex ---------------------------------------------
po_, pc = m.off["metadataUsagePairs"], m.cnt["metadataUsagePairs"]
PAIRS = np.frombuffer(m.raw, dtype="<u4", count=(pc // 8) * 2, offset=po_)
PAIRS = PAIRS.reshape(-1, 2)
dest_of = {}
for lit_text, li in idx_of.items():
    mask = (PAIRS[:, 1] >> 29) == 5
    mask &= (PAIRS[:, 1] & 0x1FFFFFFF) == li
    ds = PAIRS[mask, 0]
    dest_of[lit_text] = ds
    print("%r -> %d pair(s), destinationIndex: %s" % (lit_text, len(ds), ds[:6]))

# ---- slot VA ---------------------------------------------------------------
sites_by = {}
for lit_text, ds in dest_of.items():
    vas = []
    for d in ds:
        slot_va = US_VA + 8 * int(d)
        vas.append(slot_va)
    sites_by[lit_text] = vas
print("slot VAs:", {k: [hex(v) for v in v] for k, v in sites_by.items()})

# ---- scan RX for adrp+ldr reaching the slots --------------------------------
RX = next((po, pv, pf) for po, pv, pf, fl in SEG if (fl & 1) and pv == 0)
rx_off, rx_sz = RX[0], RX[2]
W = np.frombuffer(raw, dtype="<u4", count=rx_sz // 4, offset=rx_off)

# adrp: op=1 imm19 rd; page = (pc & ~0xFFF) + imm19*0x1000 (signed)
op = W >> 24
is_adrp = ((op & 0x9F) == 0x90)
adrp_idx = np.nonzero(is_adrp)[0]
imm19 = (W[adrp_idx] >> 5) & 0x7FFFF
imm19 = (imm19 ^ (1 << 18)) - (1 << 18)
pages = (adrp_idx * 4 & ~0xFFF) + imm19 * 0x1000
rds = W[adrp_idx] & 0x1F

for lit_text, slots in sites_by.items():
    for slot_va in slots:
        pg = slot_va & ~0xFFF
        off12 = slot_va & 0xFFF
        cand = np.nonzero(pages == pg)[0]
        found = []
        for ci in cand:
            i0 = adrp_idx[ci]
            rd = rds[ci]
            # 看后续 4 条内的 ldr x?, [xN, #off12]（64 位 ldr: 0xF9400000|off12/8<<10|rn）
            for j in range(i0 + 1, min(i0 + 5, len(W))):
                w = W[j]
                if (w >> 22) == 0x3E5 and ((w >> 5) & 0x1F) == rd:  # ldr X, [xn,#imm]
                    imm = ((w >> 10) & 0xFFF) * 8
                    if imm == off12:
                        found.append(int(j) * 4)   # RX 段 vaddr==fileoff
                        break
        # site file-offset -> VA（RX 段 vaddr==fileoff）
        print("%r slot %#x -> %d reference site(s)" % (lit_text, slot_va, len(found)))
        import dis_tool
        for f in found[:10]:
            va = f
            # 找所属方法
            best = None
            lo_v, hi_v = 0, len(dis_tool.VA)
            # 简单线性反查太慢，用 bisect over sorted vas
            import bisect
            keys = getattr(dis_tool, "_sorted_vas", None)
            if keys is None:
                keys = sorted(int(dis_tool.VA[g]) for g in range(dis_tool.NM)
                              if int(dis_tool.VA[g]) >= 0)
                dis_tool._sorted_vas = keys
            i = bisect.bisect_right(keys, va) - 1
            # 反查名字
            tgt = keys[i]
            for g in range(dis_tool.NM):
                if int(dis_tool.VA[g]) == tgt:
                    print("   site %#x -> %s::%s" % (
                        va, dis_tool.full[int(dis_tool.mtype[g])], dis_tool.mname[g]))
                    break
