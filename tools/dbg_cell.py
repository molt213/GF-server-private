"""调试：解析 .data 池单元 -> metadataUsage -> 字面量，打印中间量。

用法: python dbg_cell.py 0x7b19470 0x7996e20 ...
"""
import struct
import sys
from pathlib import Path

import numpy as np

OUT = Path(r"D:\claude\gf\gfport\port\out")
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

roff = np.load(OUT / "cg_roff.npy")
radd = np.load(OUT / "cg_radd.npy")
REL = dict(zip(roff.tolist(), radd.tolist()))

mf = open(OUT / "metadata.final.dat", "rb")
mf.seek(8)
pairs = struct.unpack("<66I", mf.read(66 * 4))
off, cnt = {}, {}
for i, nm in enumerate(SECTIONS):
    off[nm], cnt[nm] = pairs[2 * i], pairs[2 * i + 1]
mf.seek(off["metadataUsagePairs"])
pr = np.frombuffer(mf.read(cnt["metadataUsagePairs"]), dtype="<u4").reshape(-1, 2)
dst2enc = dict(zip(pr[:, 0].tolist(), pr[:, 1].tolist()))
mf.seek(off["stringLiteralData"])
ldata = mf.read(cnt["stringLiteralData"])
mf.seek(off["stringLiteral"])
ltbl = mf.read(cnt["stringLiteral"])


def lit(i):
    ln, di = struct.unpack_from("<II", ltbl, i * 8)
    return ldata[di:di + ln].decode("utf-8", "replace")


for a in sys.argv[1:]:
    cell = int(a, 0)
    add = REL.get(cell)
    print("%#x addend=%s" % (cell, ("%#x" % add) if add else add))
    if not add:
        continue
    dst = (add - USAGE_BASE) // 8
    enc = dst2enc.get(dst)
    print("    dst=%d enc=%s type=%s" % (
        dst, ("%#x" % enc) if enc is not None else None,
        (enc >> 29) if enc is not None else None))
    if enc is not None and (enc >> 29) == 5:
        print("    literal=%r" % lit(enc & 0x1FFFFFFF))
