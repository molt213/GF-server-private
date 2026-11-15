"""反汇编「运行时 dump 的镜像」（keyscan_rt 的全指令版：所有指令都打，bl 目标按
symmap 解析成 Type::Method，adrp+ldr 池单元解析成字符串字面量）。

用法:
  python rtdis.py --page <dump.bin> --off <alg_va> --va <va> --size <size> [--max N]
  python rtdis.py --lookup <meta_idx>          # 查某方法 VA/size（磁盘 symmap）

--off 是镜像里 "文件偏移 0" 对应的 VA（即 dump 时的页对齐 VA）。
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


def header(mf):
    mf.seek(8)
    pr = struct.unpack("<66I", mf.read(66 * 4))
    off, cnt = {}, {}
    for i, nm in enumerate(SECTIONS):
        off[nm], cnt[nm] = pr[2 * i], pr[2 * i + 1]
    return off, cnt


def load_cell2str():
    roff = np.load(OUT / "cg_roff.npy")
    radd = np.load(OUT / "cg_radd.npy")
    m = (radd >= USAGE_BASE) & (radd < USAGE_BASE + 8 * 200000)
    rel = dict(zip(roff[m].tolist(), radd[m].tolist()))
    mf = open(META, "rb")
    off, cnt = header(mf)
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
    D = np.load(OUT / "symmap.npz")
    VA = D["va"]
    mf = open(META, "rb")
    off, cnt = header(mf)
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
    return {int(VA[i]): method_name(int(i)) for i in good}, VA


def lookup(meta_idx):
    D = np.load(OUT / "symmap.npz")
    VA = D["va"]
    va = int(VA[meta_idx])
    if va <= 0:
        print("meta %d: no VA (encrypted/absent)" % meta_idx)
        return
    nxt = int(np.sort(VA[VA > va])[0])
    names, _ = load_namemap()
    print("meta %d va=%#x size=%#x  %s"
          % (meta_idx, va, min(nxt - va, 0x4000), names.get(va, "?")))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--lookup")
    ap.add_argument("--page")
    ap.add_argument("--off")
    ap.add_argument("--va")
    ap.add_argument("--size")
    ap.add_argument("--max", type=int, default=800)
    a = ap.parse_args()
    if a.lookup:
        lookup(int(a.lookup))
        return

    cell2str = load_cell2str()
    namemap, _ = load_namemap()
    img = Path(a.page).read_bytes()
    img_off = int(a.off, 0)
    va = int(a.va, 0)
    size = int(a.size, 0)
    start = va - img_off
    code = img[start:start + size]
    if len(code) < size:
        sys.exit("镜像不足：缺 %d 字节" % (size - len(code)))

    from capstone import Cs, CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN
    from capstone.arm64 import ARM64_OP_IMM, ARM64_OP_MEM, ARM64_OP_REG
    md = Cs(CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN)
    md.detail = True

    defn = {}
    cap = a.max
    print("== va=%#x size=%#x ==" % (va, size))
    for ins in md.disasm(code, va):
        ops = ins.operands
        line = "  %#010x  %-8s %s" % (ins.address, ins.mnemonic, ins.op_str)
        note = ""
        if ins.mnemonic == "adrp" and len(ops) == 2:
            defn[md.reg_name(ops[0].reg)] = ("page", ops[1].imm)
            note = "page %#x" % ops[1].imm
        elif ins.mnemonic in ("ldr", "ldrb", "ldrh", "ldrsw") and len(ops) == 2 \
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
            if s is not None:
                note = "lit %r" % s
        elif ins.mnemonic in ("bl", "blr", "b") and ops and ops[0].type == ARM64_OP_IMM:
            note = namemap.get(ops[0].imm, "")
        elif ins.mnemonic == "mov" and len(ops) == 2 and ops[0].type == ARM64_OP_REG:
            defn[md.reg_name(ops[0].reg)] = ("other",)
        else:
            for op in ops:
                if op.type == ARM64_OP_REG and op.access & 2:
                    defn[md.reg_name(op.reg)] = ("other",)
        if note:
            line += "   ; " + note
        print(line)
        cap -= 1
        if cap <= 0:
            print("  ... (truncated)")
            break


main()
