"""按字面量内容找「引用点」：literal -> usage cell -> .data 槽 -> adrp+ldr 指令 -> 所属方法。

链（本 build 实证）：
  metadataUsagePairs[dst] = (5<<29)|litidx   → usage cell = USAGE_BASE + 8*dst
  .data 里的槽 X 的 R_AARCH64_RELATIVE 加数 == usage cell（即 *(X) 被填成 cell 地址）
  代码 adrp+ldr 拿到槽 X 后 `ldr x0,[X]` 得到字符串对象。

用法：
  python revlit2.py <子串>        # 反查所有含子串的字面量
"""
import bisect
import struct
import sys
from pathlib import Path

import numpy as np

OUT = Path(r"D:\claude\gf\gfport\port\out")
SO = OUT / "arm64-v8a_libil2cpp.so"
META = OUT / ("metadata.memfix.dat" if __import__("os").environ.get("GF_META", "memfix") == "memfix"
              else "metadata.final.dat")
USAGE_BASE = 0x7E5F368

SECTIONS = ["stringLiteral", "stringLiteralData", "string", "events", "properties",
            "methods", "parameterDefaultValues", "fieldDefaultValues",
            "fieldAndParameterDefaultValueData", "fieldMarshaledSizes", "parameters",
            "fields", "genericParameters", "genericParameterConstraints",
            "genericContainers", "nestedTypes", "interfaces", "vtableMethods",
            "interfaceOffsets", "typeDefinitions", "rgctxEntries", "images",
            "assemblies", "metadataUsageLists", "metadataUsagePairs", "fieldRefs",
            "referencedAssemblies", "attributesInfo", "attributeTypes",
            "unresolvedVirtualCallParameterTypes", "unresolvedVirtualCallParameterRanges",
            "windowsRuntimeTypeNames", "windowsRuntimeStrings"]


def main():
    needle = sys.argv[1].lower()
    raw = META.read_bytes()
    off, cnt = {}, {}
    for i, nm in enumerate(SECTIONS):
        o, c = struct.unpack_from("<ii", raw, 8 + 8 * i)
        off[nm], cnt[nm] = o, c

    pr = np.frombuffer(raw[off["metadataUsagePairs"]:
                           off["metadataUsagePairs"] + cnt["metadataUsagePairs"]],
                       dtype="<u4").reshape(-1, 2)
    enc2cell = {}
    for dst, enc in zip(pr[:, 0].tolist(), pr[:, 1].tolist()):
        if (enc >> 29) == 5:
            enc2cell[enc & 0x1FFFFFFF] = USAGE_BASE + 8 * dst

    ldata = raw[off["stringLiteralData"]:off["stringLiteralData"] + cnt["stringLiteralData"]]
    ltbl = raw[off["stringLiteral"]:off["stringLiteral"] + cnt["stringLiteral"]]
    nlit = len(ltbl) // 8
    hits = []
    for i in range(nlit):
        ln, di = struct.unpack_from("<II", ltbl, i * 8)
        try:
            v = ldata[di:di + ln].decode("utf-8")
        except Exception:
            continue
        if needle in v.lower():
            hits.append((i, v))
    print("# literal hits: %d" % len(hits))
    for i, v in hits:
        print("%d\t%r\tcell=%s" % (i, v, hex(enc2cell.get(i, 0))))
    if len(hits) > 40:
        print("# too many; aborting slot scan")
        return

    # literal -> slots（.data 里加数指向该 usage cell 的位置）
    roff = np.load(OUT / "cg_roff.npy")
    radd = np.load(OUT / "cg_radd.npy")
    add2ro = {}
    cells = set(enc2cell[i] for i, _ in hits if i in enc2cell)
    for r, a in zip(roff.tolist(), radd.tolist()):
        if a in cells:
            add2ro.setdefault(a, []).append(r)

    slots = set()
    for _, rs in add2ro.items():
        slots.update(rs)
    print("# data slots: %s" % [hex(s) for s in sorted(slots)][:40])
    if not slots:
        return

    # 扫 .so 找 adrp+ldr 到这些槽
    sym_va, sym_name = [], {}
    p = OUT / "symmap.tsv"
    with p.open("r", encoding="utf-8", errors="replace") as fh:
        head = fh.readline().rstrip("\n").split("\t")
        c = {n: i for i, n in enumerate(head)}
        for line in fh:
            parts = line.rstrip("\n").split("\t")
            if len(parts) < len(head):
                continue
            try:
                va = int(parts[c["va"]], 0)
            except ValueError:
                continue
            if va > 0:
                sym_va.append(va)
                sym_name[va] = parts[c["type"]] + "::" + parts[c["method"]]
    sym_va.sort()

    def owner(va):
        i = bisect.bisect_right(sym_va, va) - 1
        return sym_name[sym_va[i]] if i >= 0 else "?"

    CHUNK = 1 << 21
    size = SO.stat().st_size
    n = 0
    with SO.open("rb") as f:
        base = 0
        while base < size:
            buf = f.read(CHUNK + 16)
            if not buf:
                break
            k = 0
            while k + 16 <= len(buf):
                w = struct.unpack_from("<I", buf, k)[0]
                if (w & 0x9F000000) == 0x90000000:
                    rd = w & 0x1F
                    imm = ((((w >> 5) & 0x7FFFF) << 2) | ((w >> 29) & 3)) << 12
                    if imm & (1 << 32):
                        imm -= (1 << 33)
                    page = ((base + k) & ~0xFFF) + imm
                    for d in range(1, 4):
                        w2 = struct.unpack_from("<I", buf, k + 4 * d)[0]
                        # ldr (unsigned imm, 64-bit): 1111 1001 01 imm12 Rn Rt
                        if (w2 & 0xFFC00000) == 0xF9400000:
                            if ((w2 >> 5) & 0x1F) == rd:
                                cell = page + ((w2 >> 10) & 0xFFF) * 8
                                if cell in slots:
                                    va = base + k
                                    print("  %#010x  slot %#x  %s" % (va, cell, owner(va)))
                                    n += 1
                                    break
                k += 4
            base += CHUNK
    print("# refs: %d" % n)


main()
