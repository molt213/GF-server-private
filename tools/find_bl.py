"""找 .so 里所有 BL 到目标地址的调用点（流式，低内存）。

用法：
  python find_bl.py 0x358748c          # 列调用点文件偏移
  python find_bl.py 0x358748c --name   # 顺带用 symmap 反查所在方法名
"""
import struct
import sys
from pathlib import Path

import numpy as np

OUT = Path(r"D:\claude\gf\gfport\port\out")
SO = OUT / "arm64-v8a_libil2cpp.so"
META = OUT / "metadata.final.dat"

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
    tgt = int(sys.argv[1], 0)
    want_name = "--name" in sys.argv
    hits = []
    chunk = 4 << 20
    with open(SO, "rb") as f:
        base = 0
        tail = b""
        while True:
            b = f.read(chunk)
            if not b:
                break
            buf = tail + b
            n = len(buf) // 4
            arr = np.frombuffer(buf[:n * 4], dtype="<u4")
            op = arr & 0xFC000000
            bl = np.nonzero(op == 0x94000000)[0]
            if len(bl):
                imm = (arr[bl] & 0x03FFFFFF).astype(np.int64)
                imm = np.where(imm >= (1 << 25), imm - (1 << 26), imm)
                site = (base - len(tail)) + bl.astype(np.int64) * 4
                t = site + imm * 4
                sel = np.nonzero(t == tgt)[0]
                for k in sel.tolist():
                    hits.append(int(site[k]))
            tail = buf[n * 4:]
            base += len(b)
    print("BL -> %#x : %d site(s)" % (tgt, len(hits)))
    if not want_name:
        for h in hits:
            print("  %#x" % h)
        return
    D = np.load(OUT / "symmap.npz")
    VA = D["va"]
    good = VA > 0
    vas = VA[good]
    gis = np.nonzero(good)[0]
    order = np.argsort(vas)
    vas, gis = vas[order], gis[order]
    mf = open(META, "rb")
    mf.seek(8)
    p = struct.unpack("<66I", mf.read(66 * 4))
    off, cnt = {}, {}
    for i, name in enumerate(SECTIONS):
        off[name], cnt[name] = p[2 * i], p[2 * i + 1]
    mf.seek(off["string"])
    stab = mf.read(cnt["string"])

    def s(i):
        if i <= 0:
            return ""
        e = stab.find(b"\x00", i)
        return stab[i:e].decode("utf-8", "replace")

    for h in hits:
        i = int(np.searchsorted(vas, h, side="right")) - 1
        g = int(gis[i])
        mf.seek(off["methods"] + g * 52)
        nidx, decl = struct.unpack_from("<ii", mf.read(8))
        mf.seek(off["typeDefinitions"] + decl * 100)
        tn, ns = struct.unpack_from("<ii", mf.read(100), 0)
        print("  %#x  %s::%s" % (h, s(tn), s(nidx)))


main()
