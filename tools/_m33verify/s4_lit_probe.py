"""S4 复核辅助：把 CombineController::RequestCombine 里两个 adrp+ldr 槽位
(0x7b56260 = 数组属性名, 0x7a2a2a8 = 标量属性名) 反查 metadata 字面量。

思路：dis_lit.py 用的 US_VA=0x7589F18 对本 build 不适用（槽位落在 0x7b5xxxx）。
这里暴力扫 metadataUsagePairs 中 literal 型 pair，找 ds 使
    B = 目标槽位VA - 8*ds
对所有候选 B 做一致性检验：同一 B 必须能同时解释两个槽位。
只读 metadata.final.dat。
"""
import struct
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, r"D:\claude\gf\gfport\port\meta")
from gfmeta import Meta  # noqa: E402

SLOTS = {0x7b56260: "array-prop", 0x7a2a2a8: "scalar-prop"}

m = Meta()
lo, lc = m.off["stringLiteral"], m.cnt["stringLiteral"]
do, dc = m.off["stringLiteralData"], m.cnt["stringLiteralData"]
LIT = {}
for i in range(lc // 8):
    ln, off = struct.unpack_from("<II", m.raw, lo + i * 8)
    if not ln or ln > 400 or off + ln > dc:
        continue
    LIT[i] = m.raw[do + off: do + off + ln].decode("utf-8", "replace")
print("literals:", len(LIT))

po_, pc = m.off["metadataUsagePairs"], m.cnt["metadataUsagePairs"]
PAIRS = np.frombuffer(m.raw, dtype="<u4", count=(pc // 8) * 2,
                      offset=po_).reshape(-1, 2)
enc = PAIRS[:, 1]
sel = (enc >> 29) == 5          # literal 型
li = enc[sel] & 0x1FFFFFFF
ds = PAIRS[sel, 0]
print("literal pairs:", len(li))

# 两个槽位各自反推 B
cand = {}
for va, name in SLOTS.items():
    s = set()
    for k in range(len(li)):
        t = LIT.get(int(li[k]))
        if t in ("combine", "gun_with_user_id"):
            s.add((va - 8 * int(ds[k]), t))
    cand[name] = s
    print(name, "候选 (B, literal) 数:", len(s))

common = set(b for b, _ in cand["array-prop"]) & set(b for b, _ in cand["scalar-prop"])
for name, s in cand.items():
    for b, t in sorted(s):
        print("  %s: B=%#x literal=%r" % (name, b, t))
print("共同 B 候选:", ["%#x" % b for b in sorted(common)][:20])
for b in sorted(common):
    a = [t for bb, t in cand["array-prop"] if bb == b]
    s = [t for bb, t in cand["scalar-prop"] if bb == b]
    print("  B=%#x array=%s scalar=%s" % (b, a, s))
