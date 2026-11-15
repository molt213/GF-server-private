"""只反汇编**一个**方法的轻量工具（低内存：只读目标方法那几 KB）。

用法：
  python dis_one.py 92699                 # 按 metadata 方法下标
  python dis_one.py 92699 --max 400       # 限制指令条数
  python dis_one.py 92699 --str           # 顺带把 adrp+add 指到的 rodata 串打出来

数据来源：symmap.npz（va 按 metadata 方法下标行索引）+ metadata.final.dat（名字）。
不加载整个 .so，只 seek 读目标方法的字节。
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


def meta_header(f):
    f.seek(0)
    struct.unpack("<II", f.read(8))
    pairs = struct.unpack("<66I", f.read(66 * 4))
    off, cnt = {}, {}
    for i, name in enumerate(SECTIONS):
        off[name], cnt[name] = pairs[2 * i], pairs[2 * i + 1]
    return off, cnt


def main():
    mid = int(sys.argv[1])
    cap = int(sys.argv[sys.argv.index("--max") + 1]) if "--max" in sys.argv else 600
    show_str = "--str" in sys.argv

    D = np.load(OUT / "symmap.npz")
    VA = D["va"]
    va = int(VA[mid])
    if va <= 0:
        raise SystemExit("method %d has no VA (encrypted/absent)" % mid)
    nxt = int(np.sort(VA[VA > va])[0])
    size = min(nxt - va, 0x4000)

    mf = open(META, "rb")
    off, cnt = meta_header(mf)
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

    # va -> name 反查表（143k 条，几十 MB，可接受）
    good = VA > 0
    idx = np.nonzero(good)[0]
    vmap = {int(VA[i]): int(i) for i in idx}
    vset = np.sort(VA[good])

    from capstone import Cs, CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN
    from capstone.arm64 import ARM64_OP_IMM, ARM64_OP_MEM, ARM64_OP_REG

    with open(SO, "rb") as f:
        f.seek(va)          # 该 .so 可执行段 VA==文件偏移（先前会话实证）
        code = f.read(size)
        f.seek(0)
        hdr = f.read(64)
        # 顺便确认 rodata 的 VA 区间：读 program headers
        e_phoff, = struct.unpack_from("<Q", hdr, 0x20)
        e_phentsize, e_phnum = struct.unpack_from("<HH", hdr, 0x36)
        f.seek(e_phoff)
        ph = f.read(e_phentsize * e_phnum)
    segs = []
    for i in range(e_phnum):
        o = i * e_phentsize
        p_type, p_flags = struct.unpack_from("<II", ph, o)
        p_off, p_va, p_pa, p_fsz, p_msz = struct.unpack_from("<QQQQQ", ph, o + 8)
        if p_type == 1:
            segs.append((p_va, p_fsz, p_off, p_flags))

    def in_ro(v):
        for va0, fsz, o, fl in segs:
            if va0 <= v < va0 + fsz and not (fl & 1):   # 非可执行段 = 数据
                return o + (v - va0)
        return None

    md = Cs(CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN)
    md.detail = True
    print("method %d va=%#x size=%#x  %s" % (mid, va, size, method_name(mid)))
    for ins in md.disasm(code, va):
        line = "  %#010x  %-8s %s" % (ins.address, ins.mnemonic, ins.op_str)
        if ins.mnemonic in ("bl", "b") and ins.operands:
            tgt = ins.operands[0].imm
            if tgt in vmap:
                line += "   ; %s" % method_name(vmap[tgt])
        if ins.mnemonic == "adrp" and len(ins.operands) == 2:
            line += "   ; page %#x" % ins.operands[1].imm
        if show_str and ins.mnemonic in ("add", "ldr") and len(ins.operands) == 3 \
                and ins.operands[1].type == ARM64_OP_REG \
                and ins.operands[2].type == ARM64_OP_IMM:
            fo = in_ro(ins.operands[2].imm)
            if fo is not None:
                with open(SO, "rb") as f2:
                    f2.seek(fo)
                    b = f2.read(96)
                z = b.find(b"\x00")
                if z > 2:
                    try:
                        line += "   ; %r" % b[:z].decode("utf-8")
                    except UnicodeDecodeError:
                        pass
        print(line)
        cap -= 1
        if cap <= 0:
            print("  ... (truncated)")
            break


main()
