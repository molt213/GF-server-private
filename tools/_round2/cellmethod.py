"""把 metadata usage 单元地址解成它引用的东西（字符串字面量 / 方法 / 类型 / 字段）。

用法: python cellmethod.py 0x7a093d8 [0x7998a58 ...]
输出: <cell>  usage=<n> <kind> <细节>
kind: 1=TypeInfo 2=Il2CppType 3=MethodDef 4=FieldInfo 5=StringLiteral 6=MethodRef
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
KIND = {1: "TypeInfo", 2: "Il2CppType", 3: "MethodDef", 4: "FieldInfo",
        5: "StringLiteral", 6: "MethodRef"}

roff = np.load(OUT / "cg_roff.npy")
radd = np.load(OUT / "cg_radd.npy")
m = (radd >= USAGE_BASE) & (radd < USAGE_BASE + 8 * 200000)
rel = dict(zip(roff[m].tolist(), radd[m].tolist()))

mf = open(META, "rb")
mf.seek(8)
pr = struct.unpack("<66I", mf.read(66 * 4))
off, cnt = {}, {}
for i, nm in enumerate(SECTIONS):
    off[nm], cnt[nm] = pr[2 * i], pr[2 * i + 1]
mf.seek(off["metadataUsagePairs"])
pairs = np.frombuffer(mf.read(cnt["metadataUsagePairs"]), dtype="<u4").reshape(-1, 2)
dst2enc = dict(zip(pairs[:, 0].tolist(), pairs[:, 1].tolist()))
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


def type_name(td):
    mf.seek(off["typeDefinitions"] + td * 100)
    rec = mf.read(100)
    tn, ns = struct.unpack_from("<ii", rec, 0)
    return "%s.%s" % (s(ns), s(tn))


for a in sys.argv[1:]:
    cell = int(a, 0)
    addend = rel.get(cell)
    if addend is None:
        print("%s  <not a usage cell>" % a)
        continue
    dst = (addend - USAGE_BASE) // 8
    enc = dst2enc.get(dst)
    if enc is None:
        print("%s  addend=%#x dst=%d  <no pair>" % (a, addend, dst))
        continue
    kind = enc >> 29
    idx = enc & 0x1FFFFFFF
    k = KIND.get(kind, "?%d" % kind)
    detail = ""
    if kind == 5:
        ln, di = struct.unpack_from("<II", mf.read(0) or b"", 0) if False else (0, 0)
        mf.seek(off["stringLiteral"] + idx * 8)
        ln, di = struct.unpack_from("<II", mf.read(8), 0)
        mf.seek(off["stringLiteralData"] + di)
        detail = repr(mf.read(ln).decode("utf-8", "replace"))
    elif kind in (3, 6):
        detail = method_name(idx)
    elif kind in (1, 2):
        detail = type_name(idx)
    print("%s  usage=%s  %s" % (a, k, detail))
