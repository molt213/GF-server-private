"""把一个 .data 池单元（adrp+ldr 的目标）解析成 metadata 字符串字面量。

轻量版 litxref：只读 ELF 的 .rela.dyn（几 MB）+ metadataUsagePairs（1 MB），
不加载 .so、不建全量索引。

用法：
  python lit_slot.py 0x7b19470            # 单个单元地址
  python lit_slot.py --scan 85553         # 反汇编该方法，逐条 adrp+ldr 解析键名
"""
import struct
import sys
from pathlib import Path

import numpy as np

OUT = Path(r"D:\claude\gf\gfport\port\out")
SO = OUT / "arm64-v8a_libil2cpp.so"
# metadata.final.dat 的 stringLiteral 段有 2048 条坏条目（反作弊/恢复所致，键名会
# 解析成乱码）。fix_literals.py 从客户端运行时内存生成了修补版；设 GF_META=memfix
# 即切过去（键名解析才准）。
import os as _os
META = OUT / ("metadata.memfix.dat" if _os.environ.get("GF_META") == "memfix"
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


def load_relocs():
    """r_offset -> r_addend（只收落在 usage bss 区间的）。

    .so 的节头被剥了，改用先前会话落盘的 reloc 数组 cg_roff/cg_radd.npy
    （各 8.9 MB，内存可接受）。"""
    roff = np.load(OUT / "cg_roff.npy")
    radd = np.load(OUT / "cg_radd.npy")
    m = (radd >= USAGE_BASE) & (radd < USAGE_BASE + 8 * 200000)
    return dict(zip(roff[m].tolist(), radd[m].tolist()))


def main():
    mf = open(META, "rb")
    mf.seek(8)
    pairs_raw = struct.unpack("<66I", mf.read(66 * 4))
    off, cnt = {}, {}
    for i, name in enumerate(SECTIONS):
        off[name], cnt[name] = pairs_raw[2 * i], pairs_raw[2 * i + 1]
    npairs = cnt["metadataUsagePairs"] // 8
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

    def cell2str(cell):
        a = REL.get(cell)
        if a is None:
            return None
        dst = (a - USAGE_BASE) // 8
        enc = dst2enc.get(dst)
        if enc is None or (enc >> 29) != 5:
            return None
        return lit(enc & 0x1FFFFFFF)

    global REL
    REL = load_relocs()
    print("relocs in usage range: %d" % len(REL))

    if sys.argv[1] == "--scan":
        mid = int(sys.argv[2])
        D = np.load(OUT / "symmap.npz")
        VA = D["va"]
        va = int(VA[mid])
        nxt = int(np.sort(VA[VA > va])[0])
        with open(SO, "rb") as f:
            f.seek(va)
            code = f.read(min(nxt - va, 0x8000))
        from capstone import Cs, CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN
        from capstone.arm64 import ARM64_OP_MEM
        md = Cs(CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN)
        md.detail = True
        regpage = {}
        for ins in md.disasm(code, va):
            if ins.mnemonic == "adrp":
                reg = ins.reg_name(ins.operands[0].reg)
                regpage[reg] = ins.operands[1].imm
            elif ins.mnemonic in ("ldr", "str") and len(ins.operands) == 2:
                op = ins.operands[1]
                if op.type == ARM64_OP_MEM:
                    base = ins.reg_name(op.mem.base)
                    disp = op.mem.disp
                    if base in regpage:
                        cell = regpage[base] + disp
                        s = cell2str(cell)
                        if s is not None:
                            print("  %#010x  %-8s %-28s ; %r"
                                  % (ins.address, ins.mnemonic, ins.op_str, s))
        return

    cell = int(sys.argv[1], 0)
    print(cell2str(cell))


main()
