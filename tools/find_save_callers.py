"""定向 xref：Save* 方法 BL 调用者 + PlayerPrefs 键字面量的槽引用点。

问题：本环境里客户端从不写 PerformEffect / PlayingPerformMoudle 到 PlayerPrefs。
需要知道：谁调用 SavePerformEffect / SavePlayingMoudleConfig / SavePerformEffectConfig
（以及这三个键字面量在代码里被哪些方法引用）。口径复用 dis_tool：
槽 VA --(_addend 重定位)--> bss 镜像 USAGE_BASE+8*d --(metadataUsagePairs)--> 字面量。

用法: python find_save_callers.py > D:/claude/gf/gfserver/tools/_savecallers.txt
"""
import struct
import sys

import numpy as np

sys.path.insert(0, r"D:\claude\gf\gfport\port\proto")
import dis_tool as dt  # noqa: E402

R_OFF = np.load(r"D:\claude\gf\gfport\port\out\cg_roff.npy")
R_ADD = np.load(r"D:\claude\gf\gfport\port\out\cg_radd.npy")
print("reloc slot entries:", len(R_OFF))

# ---- owner attribution（最近前驱方法；非单调区间会偏，但只作候选） ----------
ents = []
for g in range(dt.NM):
    v = int(dt.VA[g])
    if v >= 0:
        ents.append((v, "%s::%s" % (dt.full[int(dt.mtype[g])], dt.mname[g])))
ents.sort()
EA = np.array([e[0] for e in ents], dtype=np.int64)


def owner(site):
    i = int(np.searchsorted(EA, site, side="right")) - 1
    if i < 0:
        return "?", -1
    return ents[i][1], site - ents[i][0]


def scan_bl(targets):
    """BL/B 直接调用扫描，返回 {target_va: [site_va,...]}"""
    out = {}
    for po, pv, pf, fl in dt.SEG:
        if not (fl & 1):
            continue
        W = np.frombuffer(dt.raw, dtype="<u4", count=pf // 4, offset=po)
        idx = np.nonzero((W & 0xFC000000) == 0x94000000)[0]
        if not len(idx):
            continue
        imm = (W[idx] & 0x03FFFFFF).astype(np.int64)
        imm = np.where(imm >= (1 << 25), imm - (1 << 26), imm)
        site = pv + idx.astype(np.int64) * 4
        tgt = site + (imm << 2)
        for t in targets:
            hits = site[tgt == t]
            if len(hits):
                out.setdefault(t, []).extend(int(s) for s in hits.tolist())
    return out


def scan_adrp_slots(slot_set):
    """找 adrp+ldr（相邻两条内）取到 slot_set 中槽的引用点。"""
    out = {}
    for po, pv, pf, fl in dt.SEG:
        if not (fl & 1):
            continue
        W = np.frombuffer(dt.raw, dtype="<u4", count=pf // 4, offset=po)
        a = np.nonzero((W & 0x9F000000) == 0x90000000)[0]
        for i in a.tolist():
            w = int(W[i])
            immhi = (w >> 5) & 0x7FFFF
            immlo = (w >> 29) & 3
            imm = (immhi << 2) | immlo
            if imm & (1 << 20):
                imm -= 1 << 21
            site = pv + i * 4
            page = (site & ~0xFFF) + (imm << 12)
            for j in (i + 1, i + 2, i + 3):
                if j >= len(W):
                    break
                w2 = int(W[j])
                # ldr/ldrb/ldrh/str（unsigned imm12）
                if (w2 & 0x3B000000) != 0x39000000:
                    continue
                scale = (1, 2, 4, 8)[(w2 >> 30) & 3]
                off = ((w2 >> 10) & 0xFFF) * scale
                va = page + off
                if va in slot_set:
                    out.setdefault(va, []).append(site)
    return out


# ---- 字面量索引（磁盘表长度被反作弊打乱的条目用内存 dump 兜底） --------------
def lit_text(i):
    lo = dt.m.off["stringLiteral"]
    do = dt.m.off["stringLiteralData"]
    dc = dt.m.cnt["stringLiteralData"]
    ln, off = struct.unpack_from("<Ii", dt.m.raw, lo + i * 8)
    if 0 < ln <= 1024 and 0 <= off and off + ln <= dc:
        s = dt.m.raw[do + off:do + off + ln]
        try:
            return s.decode("utf-8")
        except UnicodeDecodeError:
            pass
    return dt._MEMLIT(i)


WANT = ["PlayingPerformMoudle", "PerformEffect", "DeploymentPerform",
        "character_skill_performed_once", "sangvis_skill_performed_once"]
po_, pc = dt.m.off["metadataUsagePairs"], dt.m.cnt["metadataUsagePairs"]
PAIRS = np.frombuffer(dt.m.raw, dtype="<u4", count=(pc // 8) * 2,
                      offset=po_).reshape(-1, 2)

found_mirrors = {}
for w in WANT:
    li = None
    for i in range(dt.m.cnt["stringLiteral"] // 8, 0, -1):
        if lit_text(i) == w:
            li = i
            break
    if li is None:
        print("literal %r: NOT FOUND" % w)
        continue
    mask = ((PAIRS[:, 1] >> 29) == 5) & ((PAIRS[:, 1] & 0x1FFFFFFF) == li)
    ds = PAIRS[mask, 0]
    mirrors = sorted({dt.USAGE_BASE + 8 * int(d) for d in ds})
    print("literal %r idx=%d -> %d destination(s), mirrors=%s"
          % (w, li, len(ds), [hex(a) for a in mirrors]))
    found_mirrors[w] = mirrors

# mirror -> slot VA（文件 VA）
mirror2slot = {}
for off, add in zip(R_OFF, R_ADD):
    mirror2slot.setdefault(int(add), []).append(int(off))

all_slots = set()
slot_owner = {}
for w, mirrors in found_mirrors.items():
    for mra in mirrors:
        for s in mirror2slot.get(mra, []):
            all_slots.add(s)
            slot_owner.setdefault(s, w)
print("resolved slot VAs:", [hex(s) for s in sorted(all_slots)])

# ---- BL callers --------------------------------------------------------------
BL_TARGETS = {
    "SavePerformEffect": 0x2959118,
    "SavePerformEffectConfig": 0x29596CC,
    "SavePlayingMoudleConfig": 0x295A438,
    "LoadPerformEffectConfig": 0x2959F90,   # 读侧，用作对照
    "GetSaveMoudleConfig": 0x295A540,       # 读侧，用作对照
}
callers = scan_bl(set(BL_TARGETS.values()))
print()
print("=" * 100)
print("BL CALLERS")
print("=" * 100)
for name, va in BL_TARGETS.items():
    print("\n%s @%#x:" % (name, va))
    for s in sorted(callers.get(va, [])):
        on, delta = owner(s)
        print("   site %#x -> %s (+%#x)" % (s, on, delta))
    if not callers.get(va):
        print("   (no direct call site found)")

# ---- literal slot refs -------------------------------------------------------
print()
print("=" * 100)
print("LITERAL SLOT REFERENCE SITES (adrp+ldr)")
print("=" * 100)
refs = scan_adrp_slots(all_slots)
for w in WANT:
    mirrors = found_mirrors.get(w, [])
    slots = [s for s in all_slots if slot_owner.get(s) == w]
    print("\n%r  slots=%s" % (w, [hex(s) for s in sorted(slots)]))
    seen = set()
    for s in sorted(slots):
        for site in sorted(refs.get(s, [])):
            on, delta = owner(site)
            seen.add((on, site))
    for on, site in sorted(seen, key=lambda t: t[1]):
        print("   site %#x -> %s" % (site, on))
    if not seen:
        print("   (no reference sites found)")
