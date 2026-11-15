"""反汇编「运行时 dump 的方法体」（磁盘上是密文、进程内是明文）。

用法:
  python tools/dis_rt.py <page.bin> <page_file_off> <va> [--max N] [--str]

  page.bin       从 /proc/<pid>/mem 按 4096 对齐 dump 的连续页（可多页）
  page_file_off  该页在 .so 内的文件偏移（= 页起始 VA，本项目 VA==文件偏移）
  va             方法起始 VA（页内偏移 = va - page_file_off）

与 dis_one.py 的差别：代码字节来自 --page，而不是磁盘 .so；
符号名 / rodata 串仍走 symmap.npz + metadata.final.dat + .so 的 program header。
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
    f.read(8)
    pairs = struct.unpack("<66I", f.read(66 * 4))
    off, cnt = {}, {}
    for i, name in enumerate(SECTIONS):
        off[name], cnt[name] = pairs[2 * i], pairs[2 * i + 1]
    return off, cnt


def main():
    page_path = sys.argv[1]
    page_off = int(sys.argv[2], 0)
    va = int(sys.argv[3], 0)
    cap = int(sys.argv[sys.argv.index("--max") + 1]) if "--max" in sys.argv else 900
    show_str = "--str" in sys.argv

    blob = Path(page_path).read_bytes()
    start = va - page_off
    if start < 0 or start >= len(blob):
        raise SystemExit("va %#x not inside page starting %#x (len %d)" % (va, page_off, len(blob)))
    code = blob[start:]

    D = np.load(OUT / "symmap.npz")
    VA = D["va"]
    good = VA > 0
    idx = np.nonzero(good)[0]
    vmap = {int(VA[i]): int(i) for i in idx}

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

    with open(SO, "rb") as f:
        hdr = f.read(64)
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
            if va0 <= v < va0 + fsz and not (fl & 1):
                return o + (v - va0)
        return None

    from capstone import Cs, CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN
    from capstone.arm64 import ARM64_OP_REG, ARM64_OP_IMM

    md = Cs(CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN)
    md.detail = True
    print("va=%#x  bytes=%d  page_off=%#x" % (va, len(code), page_off))
    for ins in md.disasm(code, va):
        line = "  %#010x  %-8s %s" % (ins.address, ins.mnemonic, ins.op_str)
        if ins.mnemonic in ("bl", "b") and ins.operands:
            tgt = ins.operands[0].imm
            if tgt in vmap:
                line += "   ; %s" % method_name(vmap[tgt])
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
