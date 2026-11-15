"""keyscan 的「运行时镜像」版：读磁盘 .so 是密文的方法体，用进程内存 dump 解密后扫描。

与 tools/keyscan.py 同一套字面量解析（metadataUsagePairs + stringLiteral），
差别只在于**代码字节来源**：本工具从 --page 给的运行时镜像文件里按文件偏移取，
而不是从 arm64-v8a_libil2cpp.so 读密文。

顺带把每个 `JsonData::get_Item` 之后紧跟的取值器（get_Int / get_String /
get_Long / get_Bool / get_Double / get_Item(嵌套) / get_Count ...）也解析出来，
用来定 JSON 响应里每个键的**类型**（决定服务端回什么形状）。

用法:
  python keyscan_rt.py --page <dump.bin> --off 0x37b0000 --va 0x37b0cd4 --size 0x444
"""
import argparse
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


def load_cell2str():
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


def load_namemap():
    """va -> "Type::Method"（symmap.npz 的 va 按 metadata 方法下标索引）。"""
    D = np.load(OUT / "symmap.npz")
    VA = D["va"]
    mf = open(META, "rb")
    mf.seek(8)
    pr = struct.unpack("<66I", mf.read(66 * 4))
    off, cnt = {}, {}
    for i, nm in enumerate(SECTIONS):
        off[nm], cnt[nm] = pr[2 * i], pr[2 * i + 1]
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

    good = np.nonzero(VA > 0)[0]
    return {int(VA[i]): method_name(int(i)) for i in good}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--page", required=True, help="运行时镜像 dump（含目标方法）")
    ap.add_argument("--off", required=True, help="该镜像在 .so 内的文件偏移")
    ap.add_argument("--va", required=True, help="方法 VA")
    ap.add_argument("--size", required=True, help="方法长度（字节）")
    a = ap.parse_args()

    cell2str = load_cell2str()
    namemap = load_namemap()
    img = Path(a.page).read_bytes()
    img_off = int(a.off, 0)
    va = int(a.va, 0)
    size = int(a.size, 0)
    start = va - img_off
    code = img[start:start + size]
    if len(code) < size:
        sys.exit("镜像覆盖不到方法体（缺 %d 字节）" % (size - len(code)))

    from capstone import Cs, CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN
    from capstone.arm64 import ARM64_OP_IMM, ARM64_OP_MEM, ARM64_OP_REG
    md = Cs(CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN)
    md.detail = True

    defn = {}
    pending_key = None
    print("== va=%#x size=%#x ==" % (va, size))
    for ins in md.disasm(code, va):
        ops = ins.operands
        if ins.mnemonic == "adrp" and len(ops) == 2:
            defn[md.reg_name(ops[0].reg)] = ("page", ops[1].imm)
            continue
        if ins.mnemonic in ("ldr", "ldrb", "ldrh", "ldrsw") and len(ops) == 2 \
                and ops[1].type == ARM64_OP_MEM and ops[0].type == ARM64_OP_REG:
            base = md.reg_name(ops[1].mem.base)
            disp = ops[1].mem.disp
            d = defn.get(base)
            s = None
            if d and d[0] == "page":
                s = cell2str(d[1] + disp)
            elif d and d[0] == "lit" and disp == 0:
                s = d[1]
            defn[md.reg_name(ops[0].reg)] = ("lit", s) if s is not None else ("other",)
            continue
        if ins.mnemonic in ("bl", "blr") and ops and ops[0].type == ARM64_OP_IMM:
            tgt = ops[0].imm
            name = namemap.get(tgt, "")
            if pending_key is not None and name:
                print("  %#010x  bl %-40s ; <- 键 %r 的取值器" % (ins.address, name,
                                                                 pending_key))
                pending_key = None
            elif name and ("JsonData" in name or "Json" in name):
                print("  %#010x  bl %-40s" % (ins.address, name))
            continue
        if ins.mnemonic == "mov" and len(ops) == 2 and ops[0].type == ARM64_OP_REG:
            defn[md.reg_name(ops[0].reg)] = ("other",)
            continue
        for op in ops:
            if op.type == ARM64_OP_REG and op.access & 2:
                defn[md.reg_name(op.reg)] = ("other",)
        # get_Item 调用后，x1 里的键就是刚用的字面量
        if ins.mnemonic == "bl" and ops and ops[0].type == ARM64_OP_IMM:
            nm = namemap.get(ops[0].imm, "")
            if "JsonData" in nm and "get_Item" in nm:
                d = defn.get("x1")
                if d and d[0] == "lit" and d[1]:
                    pending_key = d[1]
                    print("  %#010x  KEY %r" % (ins.address, d[1]))
                else:
                    pending_key = None


main()
