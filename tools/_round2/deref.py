"""找出方法里「无 null 检查的隐式解引用点」：IL2CPP 的
    cbnz xN, ok ; mov x0, xzr ; bl raise_NRE ; ok: <被解引用的调用>
模式，raise_NRE = VA:0x1d37280。

用法: python deref.py <meta_idx> [--max N]
"""
import struct
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, r"D:\claude\gf\gfport\port\meta")
from gfmeta import Meta  # noqa: E402

OUT = Path(r"D:\claude\gf\gfport\port\out")
SO = OUT / "arm64-v8a_libil2cpp.so"
META = OUT / "metadata.final.dat"
RAISE_NRE = 0x1D37280

m = Meta()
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
mf = open(META, "rb")
mf.seek(0)
struct.unpack("<II", mf.read(8))
pairs = struct.unpack("<66I", mf.read(66 * 4))
off, cnt = {}, {}
for i, nm in enumerate(SECTIONS):
    off[nm], cnt[nm] = pairs[2 * i], pairs[2 * i + 1]
mf.seek(off["string"])
strtab = mf.read(cnt["string"])


def s(i):
    if i <= 0:
        return ""
    e = strtab.find(b"\x00", i)
    return strtab[i:e].decode("utf-8", "replace")


def method_name(g):
    mf.seek(off["methods"] + g * 52)
    nidx, decl = struct.unpack_from("<ii", mf.read(8))
    mf.seek(off["typeDefinitions"] + decl * 100)
    rec = mf.read(100)
    a, b = struct.unpack_from("<ii", rec, 0)
    return "%s::%s" % (s(a), s(nidx))


D = np.load(OUT / "symmap.npz")
VA = D["va"]
vmap = {int(VA[i]): int(i) for i in np.nonzero(VA > 0)[0]}

for mid in [int(a) for a in sys.argv[1:] if not a.startswith("--")]:
    va = int(VA[mid])
    nxt = int(np.sort(VA[VA > va])[0])
    size = min(nxt - va, 0x4000)
    with open(SO, "rb") as f:
        f.seek(va)
        code = f.read(size)
    from capstone import Cs, CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN  # noqa: E402
    md = Cs(CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN)
    md.detail = True
    ins_list = list(md.disasm(code, va))
    print("== %s (meta=%d va=%#x)" % (method_name(mid), mid, va))
    for i, ins in enumerate(ins_list):
        if ins.mnemonic in ("bl", "b") and ins.operands and ins.operands[0].imm == RAISE_NRE:
            # 找它后面第一条真正的调用（跳过 mov/movz）
            for j in range(i + 1, min(i + 6, len(ins_list))):
                nx = ins_list[j]
                if nx.mnemonic in ("bl", "b") and nx.operands:
                    t = nx.operands[0].imm
                    nm = method_name(vmap[t]) if t in vmap else "VA:%#x" % t
                    print("   raiseNRE@%#x -> 解引用: %s" % (ins.address, nm))
                    break
