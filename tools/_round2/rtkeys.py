"""对「被反作弊加密」的方法体：从运行中进程 dump 页，再做 keyscan 式键名跟踪。

用法：
  python rtkeys.py <metadata方法下标|0xVA> [--max N] [--all]
    给下标 -> 用 symmap 取 VA；给 0x.. -> 当 VA 直接 dump。
环境：GF_PID / GF_SERIAL。
"""
import os
import struct
import subprocess
import sys
from pathlib import Path

import numpy as np

OUT = Path(r"D:\claude\gf\gfport\port\out")
META = OUT / "metadata.memfix.dat"
USAGE_BASE = 0x7E5F368
ADB = r"E:\Program Files\Netease\MuMu\nx_main\adb.exe"
SERIAL = os.environ.get("GF_SERIAL", "127.0.0.1:16384")
PID = os.environ.get("GF_PID", "17009")
BASE = 0x400023a00000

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


def cur_pid():
    r = subprocess.run([ADB, "-s", SERIAL, "shell", "pidof",
                        "com.sunborn.girlsfrontline.cn"],
                       capture_output=True, text=True)
    parts = (r.stdout or "").strip().split()
    return parts[0] if parts else PID


def read_pages(pg, cnt):
    r = subprocess.run([ADB, "-s", SERIAL, "exec-out",
                        "dd", "if=/proc/%s/mem" % cur_pid(), "bs=4096",
                        "skip=%d" % pg, "count=%d" % cnt],
                       capture_output=True)
    return r.stdout


def load_cell2str():
    roff = np.load(OUT / "cg_roff.npy")
    radd = np.load(OUT / "cg_radd.npy")
    m = (radd >= USAGE_BASE) & (radd < USAGE_BASE + 8 * 200000)
    rel = dict(zip(roff[m].tolist(), radd[m].tolist()))
    raw = META.read_bytes()
    off, cnt = {}, {}
    for i, nm in enumerate(SECTIONS):
        o, c = struct.unpack_from("<ii", raw, 8 + 8 * i)
        off[nm], cnt[nm] = o, c
    pr = np.frombuffer(raw[off["metadataUsagePairs"]:
                           off["metadataUsagePairs"] + cnt["metadataUsagePairs"]],
                       dtype="<u4").reshape(-1, 2)
    dst2enc = dict(zip(pr[:, 0].tolist(), pr[:, 1].tolist()))
    ldata = raw[off["stringLiteralData"]:off["stringLiteralData"] + cnt["stringLiteralData"]]
    ltbl = raw[off["stringLiteral"]:off["stringLiteral"] + cnt["stringLiteral"]]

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


def symmap():
    d = {}
    with (OUT / "symmap.tsv").open("r", encoding="utf-8", errors="replace") as fh:
        head = fh.readline().rstrip("\n").split("\t")
        c = {n: i for i, n in enumerate(head)}
        for line in fh:
            parts = line.rstrip("\n").split("\t")
            if len(parts) < len(head):
                continue
            try:
                va = int(parts[c["va"]], 0)
            except ValueError:
                continue
            if va > 0:
                d[va] = parts[c["type"]] + "::" + parts[c["method"]]
    return d


def main():
    arg = sys.argv[1]
    show_all = "--all" in sys.argv
    cap = int(sys.argv[sys.argv.index("--max") + 1]) if "--max" in sys.argv else 4000
    cell2str = load_cell2str()
    if arg.startswith("0x"):
        va = int(arg, 16)
        name = "?"
    else:
        D = np.load(OUT / "symmap.npz")
        VA = D["va"]
        va = int(VA[int(arg)])
        bigger = VA[VA > va]
        name = "meta %s size=%#x" % (arg, (int(np.sort(bigger)[0]) - va) if bigger.size else 0)
    sz = 0x3000
    start_page = (BASE + va) >> 12
    data = read_pages(start_page, (sz >> 12) + 1)
    off = (BASE + va) & 0xFFF
    code = data[off:off + sz]
    print("== va=%#x (%s) %d bytes @pid %s" % (va, name, len(code), PID))

    from capstone import Cs, CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN
    from capstone.arm64 import ARM64_OP_MEM, ARM64_OP_REG
    md = Cs(CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN)
    md.detail = True
    sym = symmap()
    defn = {}
    n = 0
    for ins in md.disasm(code, va):
        ops = ins.operands
        if ins.mnemonic == "adrp" and len(ops) == 2:
            defn[md.reg_name(ops[0].reg)] = ("page", ops[1].imm)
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
            if s is not None and show_all:
                print("  %#010x  %-8s %-26s ; %r" % (ins.address, ins.mnemonic,
                                                     ins.op_str, s))
        elif ins.mnemonic == "bl" and len(ops) == 1:
            tgt = ops[0].imm
            d = defn.get("x1")
            tag = sym.get(tgt, "")
            if d and d[0] == "lit":
                print("  %#010x  bl %-30s ; KEY %r" % (ins.address, tag, d[1]))
            elif tag:
                print("  %#010x  bl %s" % (ins.address, tag))
        elif ins.mnemonic == "mov" and len(ops) == 2 and ops[0].type == ARM64_OP_REG:
            defn[md.reg_name(ops[0].reg)] = ("other",)
        else:
            for op in ops:
                if op.type == ARM64_OP_REG and (op.access & 2):
                    defn[md.reg_name(op.reg)] = ("other",)
        n += 1
        if n >= cap:
            break
    print("  # %d instructions" % n)


main()
