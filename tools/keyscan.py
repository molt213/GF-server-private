"""精确读取某方法里的 JSON 键名（字面量数据流版，修 lit_slot --scan 的误报）。

lit_slot --scan 只按 "adrp 过某寄存器 + 之后 ldr [该寄存器]" 匹配，寄存器被覆盖
后页面号仍留在表里 → 大量误报。本工具按**最近一次定义**跟踪每个寄存器：

  adrp x8, page      -> def[x8] = ("page", page)
  ldr  x8, [x8, #d]  -> 若 def[x8] 是 page，则 cell=page+d 是字面量槽；
                        若命中，把它作为 "key" 记在 def[x8] 上；否则 def[x8]=("other",)
  ldr  x1, [x8]      -> 同上（cell = page+0）
  bl   JsonData::get_Item -> 看 x1 当前的 key（若有）→ 打印

用法: python keyscan.py <metadata方法下标> [--all]
      --all 连非 get_Item 的字面量也打（用于看路径/其它字符串）
"""
import struct
import sys
from pathlib import Path

import numpy as np

OUT = Path(r"D:\claude\gf\gfport\port\out")
SO = OUT / "arm64-v8a_libil2cpp.so"
import os as _os
META = OUT / ("metadata.memfix.dat" if _os.environ.get("GF_META", "memfix") == "memfix"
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


def load():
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
    mf.seek(off["stringLiteralData"])
    ldata = mf.read(cnt["stringLiteralData"])
    mf.seek(off["stringLiteral"])
    ltbl = mf.read(cnt["stringLiteral"])

    def cell2str(cell):
        a = rel.get(cell)
        if a is None:
            return None
        enc = dst2enc.get((a - USAGE_BASE) // 8)
        if enc is None or (enc >> 29) != 5:
            return None
        i = enc & 0x1FFFFFFF
        if i * 8 + 8 > len(ltbl):
            return None
        ln, di = struct.unpack_from("<II", ltbl, i * 8)
        if ln > 300 or di + ln > len(ldata):
            return None
        return ldata[di:di + ln].decode("utf-8", "replace")
    return cell2str


def main():
    mid = int(sys.argv[1])
    show_all = "--all" in sys.argv
    cell2str = load()
    D = np.load(OUT / "symmap.npz")
    VA = D["va"]
    va = int(VA[mid])
    if va <= 0:
        print("no VA (encrypted/absent)")
        return
    nxt = int(np.sort(VA[VA > va])[0])
    size = min(nxt - va, 0x6000)
    with open(SO, "rb") as f:
        f.seek(va)
        code = f.read(size)

    from capstone import Cs, CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN
    from capstone.arm64 import ARM64_OP_MEM, ARM64_OP_REG, ARM64_OP_IMM
    md = Cs(CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN)
    md.detail = True

    defn = {}     # reg -> ("page", page) | ("lit", s) | ("other",)

    def rn(reg_id):
        return md.reg_name(reg_id)

    def reg_name(op):
        return md.reg_name(op.reg)

    print("== method %d va=%#x size=%#x" % (mid, va, size))
    for ins in md.disasm(code, va):
        ops = ins.operands
        if ins.mnemonic == "adrp" and len(ops) == 2:
            defn[reg_name(ops[0])] = ("page", ops[1].imm)
            continue
        if ins.mnemonic in ("ldr", "ldrb", "ldrh", "ldrsw") and len(ops) == 2 \
                and ops[1].type == ARM64_OP_MEM and ops[0].type == ARM64_OP_REG:
            base = rn(ops[1].mem.base)
            disp = ops[1].mem.disp
            d = defn.get(base)
            s = None
            if d and d[0] == "page":
                s = cell2str(d[1] + disp)
            elif d and d[0] == "lit" and disp == 0:
                # ldr x1, [x8] —— x8 里已经是字面量槽读出的字符串对象
                s = d[1]
            defn[reg_name(ops[0])] = ("lit", s) if s is not None else ("other",)
            if s is not None and show_all:
                print("  %#010x  %-8s %-28s ; %r" % (ins.address, ins.mnemonic,
                                                     ins.op_str, s))
            continue
        if ins.mnemonic == "bl" and len(ops) == 1 and ops[0].type == ARM64_OP_IMM:
            d = defn.get("x1")
            if d and d[0] == "lit":
                print("  %#010x  bl JsonData/get_Item?            ; KEY %r"
                      % (ins.address, d[1]))
            continue
        if ins.mnemonic == "mov" and len(ops) == 2 and ops[0].type == ARM64_OP_REG:
            defn[reg_name(ops[0])] = ("other",)
            continue
        # 其它写寄存器的指令：保守起见把目标寄存器标记为 other
        for op in ops:
            if op.type == ARM64_OP_REG and op.access & 2:   # CS_AC_WRITE
                defn[reg_name(op)] = ("other",)


main()
