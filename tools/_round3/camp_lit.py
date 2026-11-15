"""解析 .data 池单元（adrp+ldr 目标）里的 metadata usage：种类 + 名字。

用法: python camp_lit.py 0x7a433d0 [more cells...]

kind = enc>>29:
  1 = TypeInfo   -> 类型名（用 typeDefinitions 反查）
  2 = Il2CppType -> 打印原始 type 下标
  3 = MethodDef  -> 方法名（用 metadata 的 methods 段，同 symmap 的全局方法下标）
  4 = FieldInfo  -> 字段名
  5 = StringLit  -> 字面量字符串
  6 = MethodRef  -> 打印 index（泛型方法实例，名字需 rgctx 表）
"""
import os
import struct
import sys

import numpy as np

OUT = r"D:\claude\gf\gfport\port\out"
sys.path.insert(0, r"D:\claude\gf\gfport\port\meta")
from gfmeta import Meta  # noqa: E402

USAGE_BASE = 0x7E5F368
META = os.path.join(OUT, "metadata.final.dat")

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
    mf = open(META, "rb")
    mf.seek(8)
    pairs_raw = struct.unpack("<66I", mf.read(66 * 4))
    off, cnt = {}, {}
    for i, name in enumerate(SECTIONS):
        off[name], cnt[name] = pairs_raw[2 * i], pairs_raw[2 * i + 1]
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

    roff = np.load(os.path.join(OUT, "cg_roff.npy"))
    radd = np.load(os.path.join(OUT, "cg_radd.npy"))
    keep = (radd >= USAGE_BASE) & (radd < USAGE_BASE + 8 * 200000)
    REL = dict(zip(roff[keep].tolist(), radd[keep].tolist()))

    m = Meta()

    for tok in sys.argv[1:]:
        cell = int(tok, 0)
        a = REL.get(cell)
        if a is None:
            print("%#x: (no reloc in usage range)" % cell)
            continue
        dst = (a - USAGE_BASE) // 8
        enc = dst2enc.get(dst)
        if enc is None:
            print("%#x: dst=%d (no usage entry)" % (cell, dst))
            continue
        kind, idx = enc >> 29, enc & 0x1FFFFFFF
        if kind == 5:
            print("%#x: kind5 str = %r" % (cell, lit(idx)))
        elif kind == 3:
            nm = m.s(m.i32("methods", idx, 0))
            ti = m.i32("methods", idx, 1)
            tn = m.type_name(ti) if 0 <= ti < m.n_types else "?"
            print("%#x: kind3 method = %s::%s (midx=%d)" % (cell, tn, nm, idx))
        elif kind == 1:
            # 对 TypeInfo 用法，低 29 位是 typeDefinitions 下标（按本工程既往结论）
            tn = m.type_name(idx) if 0 <= idx < m.n_types else "(idx %d 越界)" % idx
            print("%#x: kind1 type = %s (tid=%d)" % (cell, tn, idx))
        elif kind == 4:
            fn = m.s(m.i32("fields", idx, 0))
            print("%#x: kind4 field = %s (fidx=%d)" % (cell, fn, idx))
        else:
            print("%#x: kind%d idx=%d raw=%#x" % (cell, kind, idx, enc))


main()
