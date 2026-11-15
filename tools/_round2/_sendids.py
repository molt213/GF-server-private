"""扫描 FlightChess 各 NetworkController 的 Request*/Send* 方法，抽出
SocketRequestDynamic(protocolId, body) 的协议号 + body 的消息类型。

用法: python _sendids.py <meta_idx> [meta_idx ...]

做法：反汇编方法体，记录最后一次 `mov w1,#imm`，在遇到 bl 到
SocketRequestDynamic::.ctor(0x2a0dba8) 时把 imm 与最近一次消息 .ctor 调用一起打印。
加密（磁盘密文）方法体的 VA 在 symmap 里为 0 或反汇编为空 → 打印 'ENCRYPTED'。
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

CTOR_VA = 0x2a0dba8


def main():
    D = np.load(OUT / "symmap.npz")
    VA = D["va"]
    mf = open(META, "rb")
    mf.seek(0)
    struct.unpack("<II", mf.read(8))
    pairs = struct.unpack("<66I", mf.read(66 * 4))
    off, cnt = {}, {}
    for i, name in enumerate(SECTIONS):
        off[name], cnt[name] = pairs[2 * i], pairs[2 * i + 1]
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

    good = VA > 0
    idx = np.nonzero(good)[0]
    vmap = {int(VA[i]): int(i) for i in idx}

    from capstone import Cs, CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN

    md = Cs(CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN)
    md.detail = True

    for mid in [int(a) for a in sys.argv[1:]]:
        va = int(VA[mid])
        if va <= 0:
            print("%-70s ENCRYPTED/absent (va=0)" % method_name(mid))
            continue
        nxt = int(np.sort(VA[VA > va])[0])
        size = min(nxt - va, 0x4000)
        with open(SO, "rb") as f:
            f.seek(va)
            code = f.read(size)
        last_imm = None
        last_ctor = None
        hits = []
        for ins in md.disasm(code, va):
            if ins.mnemonic == "mov" and ins.op_str.startswith("w1, #") and len(ins.operands) == 2:
                last_imm = ins.operands[1].imm
            if ins.mnemonic == "bl" and ins.operands:
                tgt = ins.operands[0].imm
                if tgt == CTOR_VA:
                    hits.append((last_imm, last_ctor, ins.address))
                elif tgt in vmap:
                    nm = method_name(vmap[tgt])
                    if "ProtoMsg" in nm and nm.endswith("::.ctor"):
                        last_ctor = nm
        if not hits:
            print("%-70s (no SocketRequestDynamic)" % method_name(mid))
        for imm, ctor, at in hits:
            print("%-70s proto=%-6s body=%s" % (method_name(mid), imm, ctor))

    try:
        mf.close()
    except Exception:
        pass


main()
