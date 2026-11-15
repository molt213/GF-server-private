"""对一组方法（meta 下标）从运行中客户端 dump 代码页并抽取
SocketRequestDynamic(protocolId, body) 的协议号 + body 消息类型。

用法: python _reqids.py <meta_idx> [meta_idx ...]

每个方法只 dump 自己那几页（低内存）。需要 adb 里客户端在跑。
"""
import os
import struct
import subprocess
import sys
from pathlib import Path

import numpy as np

OUT = Path(r"D:\claude\gf\gfport\port\out")
ADB = os.environ.get("GF_ADB", r"E:\Program Files\Netease\MuMu\nx_main\adb.exe")
SERIAL = os.environ.get("GF_SERIAL", "127.0.0.1:16384")
PID = os.environ.get("GF_PID", "17009")
BASE = int(os.environ.get("GF_BASE", "0x400023a00000"), 0)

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

META = OUT / "metadata.final.dat"
CTOR_VA = 0x2a0dba8

mf = open(META, "rb")
mf.seek(0)
struct.unpack("<II", mf.read(8))
_pairs = struct.unpack("<66I", mf.read(66 * 4))
OFF, CNT = {}, {}
for _i, _n in enumerate(SECTIONS):
    OFF[_n], CNT[_n] = _pairs[2 * _i], _pairs[2 * _i + 1]
mf.seek(OFF["string"])
STRTAB = mf.read(CNT["string"])


def s(i):
    if i <= 0:
        return ""
    e = STRTAB.find(b"\x00", i)
    return STRTAB[i:e].decode("utf-8", "replace")


def method_name(g):
    mf.seek(OFF["methods"] + g * 52)
    nidx, decl = struct.unpack_from("<ii", mf.read(8))
    mf.seek(OFF["typeDefinitions"] + decl * 100)
    rec = mf.read(100)
    tn, _ns = struct.unpack_from("<ii", rec, 0)
    return "%s::%s" % (s(tn), s(nidx))


def dump_pages(start_va, end_va):
    buf = b""
    pg = (BASE + start_va) >> 12
    npg = (end_va - start_va + 0xFFF) // 4096
    for k in range(npg):
        r = subprocess.run([ADB, "-s", SERIAL, "exec-out",
                            "dd if=/proc/%s/mem bs=4096 skip=%d count=1 2>/dev/null"
                            % (PID, pg + k)], capture_output=True)
        if len(r.stdout) < 4096:
            raise SystemExit("short read page %d: %r" % (pg + k, r.stderr[-160:]))
        buf += r.stdout
    return buf


def main():
    D = np.load(OUT / "symmap.npz")
    VA = D["va"]
    good = VA > 0
    idx = np.nonzero(good)[0]
    vmap = {int(VA[i]): int(i) for i in idx}
    sorted_va = np.sort(VA[good])

    from capstone import Cs, CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN
    md = Cs(CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN)
    md.detail = True

    for mid in [int(a) for a in sys.argv[1:]]:
        va = int(VA[mid])
        if va <= 0:
            print("%-62s va=0 (absent)" % method_name(mid))
            continue
        nxt = int(sorted_va[sorted_va > va][0])
        size = nxt - va
        code = dump_pages(va & ~0xFFF, (va + size + 0xFFF) & ~0xFFF)
        off = va - (va & ~0xFFF)
        code = code[off:off + size]
        last_imm = None
        last_ctor = None
        outs = []
        for ins in md.disasm(code, va):
            if ins.mnemonic == "mov" and ins.op_str.startswith("w1, #") and len(ins.operands) == 2:
                last_imm = ins.operands[1].imm
            if ins.mnemonic == "bl" and ins.operands:
                tgt = ins.operands[0].imm
                if tgt == CTOR_VA:
                    outs.append((last_imm, last_ctor))
                elif tgt in vmap:
                    nm = method_name(vmap[tgt])
                    if nm.endswith("::.ctor"):
                        last_ctor = nm
        for imm, ctor in outs:
            print("%-62s proto=%-6s body=%s" % (method_name(mid), imm, ctor))
        if not outs:
            print("%-62s (no send)" % method_name(mid))


main()
