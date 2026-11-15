"""反汇编任意方法，逐条打印 bl/b 调用点 + 跟踪到的 x0..x4 立即数 + 之前最近一次
`<T>::get_Parser` 的 T。用于读「注册监听」这种 <Parser, id> 成对出现的代码。

用法: python blseq.py <meta_idx> [--max N]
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

mid = int(sys.argv[1])
cap = int(sys.argv[sys.argv.index("--max") + 1]) if "--max" in sys.argv else 400
SHOW_ALL = "--all" in sys.argv
if SHOW_ALL:
    cap = 10000

D = np.load(OUT / "symmap.npz")
VA = D["va"]
va = int(VA[mid])
nxt = int(np.sort(VA[VA > va])[0])
size = min(nxt - va, 0x4000)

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
    tn, ns = struct.unpack_from("<ii", rec, 0)
    return "%s::%s" % (s(tn), s(nidx))


vmap = {int(VA[i]): int(i) for i in np.nonzero(VA > 0)[0]}

with open(SO, "rb") as f:
    f.seek(va)
    code = f.read(size)

from capstone import Cs, CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN  # noqa: E402
from capstone.arm64 import ARM64_OP_IMM, ARM64_OP_REG  # noqa: E402

md = Cs(CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN)
md.detail = True

print("method %d va=%#x size=%#x  %s" % (mid, va, size, method_name(mid)))
imm = {}
last_parser = None
n = 0
for ins in md.disasm(code, va):
    ops = ins.operands
    if ins.mnemonic in ("mov", "movz", "movn") and len(ops) == 2 and ops[1].type == ARM64_OP_IMM \
            and ops[0].type == ARM64_OP_REG:
        rn = ins.reg_name(ops[0].reg)
        if rn.startswith("w") and rn[1:].isdigit():
            rn = "x" + rn[1:]
        imm[rn] = ops[1].imm
        continue
    if ins.mnemonic in ("bl", "b") and ops and ops[0].type == ARM64_OP_IMM:
        t = ops[0].imm
        nm = method_name(vmap[t]) if t in vmap else "VA:%#x" % t
        if "get_Parser" in nm:
            last_parser = nm.split("::")[0]
        print("  %#010x %-3s %-52s x0=%s x1=%s x2=%s x3=%s%s"
              % (ins.address, ins.mnemonic, nm, imm.get("x0"), imm.get("x1"),
                 imm.get("x2"), imm.get("x3"),
                 ("   parser=" + last_parser) if last_parser else ""))
        imm = {}
        n += 1
        if n > cap:
            break
        continue
    if SHOW_ALL:
        print("  %#010x %-8s %s" % (ins.address, ins.mnemonic, ins.op_str))
    if ops and ops[0].type == ARM64_OP_REG:
        rn = ins.reg_name(ops[0].reg)
        if rn.startswith("w") and rn[1:].isdigit():
            rn = "x" + rn[1:]
        imm.pop(rn, None)
