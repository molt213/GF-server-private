"""对**运行时内存里的方法**做 keyscan（加密方法体的唯一突破口）。

用法:
  python keyscan_bytes.py <fileVA> <nbytes> [--all]
先把该 VA 区间从运行中客户端 /proc/<pid>/mem dump 出来（按页 dd），
再用与 tools/keyscan.py 相同的数据流跟踪打印 JsonData 键名字面量。
"""
import os
import struct
import subprocess
import sys
from pathlib import Path

import numpy as np

ADB = r"E:\Program Files\Netease\MuMu\nx_main\adb.exe"
SERIAL = os.environ.get("GF_SERIAL", "127.0.0.1:16384")
PID = os.environ.get("GF_PID", "")
BASE = int(os.environ.get("GF_BASE", "0x400023a00000"), 0)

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


def dump(va, n):
    pid = PID
    if not pid:
        r = subprocess.run([ADB, "-s", SERIAL, "shell",
                            "pidof com.sunborn.girlsfrontline.cn"], capture_output=True)
        pid = r.stdout.decode().strip().split()[0]
    addr = va if va > 0x1000000000 else BASE + va
    page = addr >> 12
    off = addr & 0xFFF
    npages = (off + n + 4095) // 4096
    r = subprocess.run([ADB, "-s", SERIAL, "exec-out",
                        "dd", "if=/proc/%s/mem" % pid, "bs=4096",
                        "skip=%d" % page, "count=%d" % npages],
                       capture_output=True)
    return r.stdout[off:off + n]


def main():
    va = int(sys.argv[1], 0)
    n = int(sys.argv[2], 0)
    show_all = "--all" in sys.argv
    code = dump(va, n)
    print("== va=%#x n=%d got=%d" % (va, n, len(code)))
    cell2str = load()

    from capstone import Cs, CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN
    from capstone.arm64 import ARM64_OP_MEM, ARM64_OP_REG, ARM64_OP_IMM
    md = Cs(CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN)
    md.detail = True

    defn = {}

    def rn(r):
        return md.reg_name(r)

    for ins in md.disasm(code, va):
        ops = ins.operands
        if ins.mnemonic == "adrp" and len(ops) == 2:
            defn[rn(ops[0].reg)] = ("page", ops[1].imm)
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
                s = d[1]
            defn[rn(ops[0].reg)] = ("lit", s) if s is not None else ("other",)
            if s is not None and show_all:
                print("  %#010x  %-8s %-28s ; %r" % (ins.address, ins.mnemonic,
                                                     ins.op_str, s))
            continue
        if ins.mnemonic == "bl" and len(ops) == 1 and ops[0].type == ARM64_OP_IMM:
            d = defn.get("x1")
            if d and d[0] == "lit":
                print("  %#010x  bl JsonData/get_Item?  ; KEY %r"
                      % (ins.address, d[1]))
            continue
        if ins.mnemonic == "mov" and len(ops) >= 1 and ops[0].type == ARM64_OP_REG:
            defn[rn(ops[0].reg)] = ("other",)
            continue
        for op in ops:
            if op.type == ARM64_OP_REG and op.access & 2:
                defn[rn(op.reg)] = ("other",)


main()
