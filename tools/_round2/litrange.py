"""按下标区间打印 metadata 字符串字面量（低内存：只读 stringLiteral/stringLiteralData 两段）。

用法: python litrange.py <start> <end>
"""
import struct
import sys
from pathlib import Path

META = Path(r"D:\claude\gf\gfport\port\out\metadata.final.dat")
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

a = int(sys.argv[1])
b = int(sys.argv[2])
f = open(META, "rb")
f.seek(8)
pr = struct.unpack("<66I", f.read(66 * 4))
off, cnt = {}, {}
for i, nm in enumerate(SECTIONS):
    off[nm], cnt[nm] = pr[2 * i], pr[2 * i + 1]
f.seek(off["stringLiteralData"])
ldata = f.read(cnt["stringLiteralData"])
f.seek(off["stringLiteral"])
ltbl = f.read(cnt["stringLiteral"])
for i in range(a, b):
    if i * 8 + 8 > len(ltbl):
        break
    ln, di = struct.unpack_from("<II", ltbl, i * 8)
    if ln > 400 or di + ln > len(ldata):
        print(i, "<bad len=%d>" % ln)
        continue
    print(i, repr(ldata[di:di + ln].decode("utf-8", "replace")))
