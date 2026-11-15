"""literal_index -> 使用它的方法列表（低内存）。

用法:
  python lit_users.py 25459            # 用 metadata 字面量下标
  python lit_users.py lit commander_uniform   # 先查下标再定位

原理：metadataUsagePairs[dst] = enc；(enc>>29)==5 时 enc&0x1FFFFFFF = 字面量下标。
池单元 cell = USAGE_BASE + 8*dst；R_AARCH64_RELATIVE 里 addend==cell 的重定位文件偏移
就是 `adrp+ldr` 读该单元的位置 → 用 symmap 反查所属方法。
"""
import struct
import sys
from pathlib import Path

import numpy as np

OUT = Path(r"D:\claude\gf\gfport\port\out")
META = OUT / "metadata.memfix.dat"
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


def load_pairs():
    mf = open(META, "rb")
    mf.seek(8)
    pr = struct.unpack("<66I", mf.read(66 * 4))
    off, cnt = {}, {}
    for i, nm in enumerate(SECTIONS):
        off[nm], cnt[nm] = pr[2 * i], pr[2 * i + 1]
    mf.seek(off["metadataUsagePairs"])
    pairs = np.frombuffer(mf.read(cnt["metadataUsagePairs"]), dtype="<u4").reshape(-1, 2)
    mf.seek(off["stringLiteralData"])
    ldata = mf.read(cnt["stringLiteralData"])
    mf.seek(off["stringLiteral"])
    ltbl = mf.read(cnt["stringLiteral"])
    return pairs, ldata, ltbl


def lit_str(idx, ldata, ltbl):
    ln, di = struct.unpack_from("<II", ltbl, idx * 8)
    return ldata[di:di + ln].decode("utf-8", "replace")


def main():
    args = sys.argv[1:]
    if args[0] == "lit":
        needle = args[1].lower()
        pairs, ldata, ltbl = load_pairs()
        n = len(ltbl) // 8
        hits = []
        for i in range(n):
            s = lit_str(i, ldata, ltbl)
            if needle in s.lower():
                hits.append((i, s))
                print("lit %d %r" % (i, s))
        if not hits:
            print("(no literal)")
        return
    idx = int(args[0], 0)
    pairs, ldata, ltbl = load_pairs()
    print("literal %d = %r" % (idx, lit_str(idx, ldata, ltbl)))
    dsts = pairs[(pairs[:, 1] >> 29 == 5) & ((pairs[:, 1] & 0x1FFFFFFF) == idx)][:, 0]
    print("dst cells: %d" % len(dsts))
    roff = np.load(OUT / "cg_roff.npy")
    radd = np.load(OUT / "cg_radd.npy")
    D = np.load(OUT / "symmap.npz")
    VA = D["va"].astype(np.int64)
    order = np.argsort(VA)
    sva = VA[order]

    sys.path.insert(0, r"D:\claude\gf\gfport\port\meta")
    from gfmeta import Meta
    M = Meta()

    for d in dsts.tolist():
        cell = USAGE_BASE + 8 * d
        m = (radd == cell)
        offs = roff[m]
        print("  cell %#x -> %d reloc site(s)" % (cell, len(offs)))
        for o in offs.tolist():
            pos = int(np.searchsorted(sva, o, "right")) - 1
            if pos < 0:
                print("    %#x (no method)" % o)
                continue
            j = int(order[pos])
            va = int(VA[j])
            nm = M.s(M.i32("methods", j, 0)) or "?"
            decl = M.i32("methods", j, 4)
            try:
                tn = M.type_name(decl)
            except Exception:
                tn = "?t%d" % decl
            print("    %#x  +%#x  %s::%s" % (o, o - va, tn, nm))


main()
