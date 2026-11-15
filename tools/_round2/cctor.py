"""反汇编一个 protobuf 消息的 .cctor，抽出每个字段的 FieldCodec 构造序列
（tag + ForXxx 类型 + 元素类型 get_Parser）。

用法: python cctor.py <类型子串> [--limit N]

输出行形如:
    tag=0x0a wire=2 elem=ProtoMsg.S_UserInfo  FieldCodec::ForMessage
"""
import struct
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, r"D:\claude\gf\gfport\port\meta")
from gfmeta import Meta  # noqa: E402

OUT = Path(r"D:\claude\gf\gfport\port\out")
SO = OUT / "arm64-v8a_libil2cpp.so"

m = Meta()
FO = m.off["fields"]
RS = 12

needle = sys.argv[1]

# 1) 找类型
tgt = None
for k in range(m.n_types):
    if m.type_name(k) == needle:
        tgt = k
        break
if tgt is None:
    for k in range(m.n_types):
        if needle.lower() in m.type_name(k).lower():
            tgt = k
            break
if tgt is None:
    raise SystemExit("type not found: %s" % needle)

# 2) 找 .cctor 的 metadata 方法下标
d = m.td(tgt)
ms, mc = d["methodStart"], m.td_u16("method_count")[tgt]
MO = m.off["methods"]
mo_idx = None
for j in range(ms, ms + mc):
    ni = struct.unpack_from("<i", m.raw, MO + j * 52)[0]
    if m.s(ni) == ".cctor":
        mo_idx = j
        break
if mo_idx is None:
    raise SystemExit("no .cctor for %s" % m.type_name(tgt))

D = np.load(OUT / "symmap.npz")
VA = D["va"]
va = int(VA[mo_idx])
print("type [%d] %s .cctor meta=%d va=%#x" % (tgt, m.type_name(tgt), mo_idx, va))

good = VA > 0
idx = np.nonzero(good)[0]
vmap = {int(VA[i]): int(i) for i in idx}

# 名字解析（流式，不整载 metadata）
META = OUT / "metadata.final.dat"
mf = open(META, "rb")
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
mf.seek(0)
struct.unpack("<II", mf.read(8))
pairs = struct.unpack("<66I", mf.read(66 * 4))
off, cnt = {}, {}
for i, nm in enumerate(SECTIONS):
    off[nm], cnt[nm] = pairs[2 * i], pairs[2 * i + 1]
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


nxt = int(np.sort(VA[VA > va])[0]) if (VA > va).any() else va + 0x1000
size = min(nxt - va, 0x4000)
with open(SO, "rb") as f:
    f.seek(va)
    code = f.read(size)

from capstone import Cs, CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN  # noqa: E402
from capstone.arm64 import ARM64_OP_IMM, ARM64_OP_REG  # noqa: E402

md = Cs(CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN)
md.detail = True

imm = {}
last_parser = None
for ins in md.disasm(code, va):
    ops = ins.operands
    # bl
    if ins.mnemonic == "bl" and ops:
        tgtva = ops[0].imm
        nm = method_name(vmap[tgtva]) if tgtva in vmap else "?"
        tag = imm.get("x0")
        if "get_Parser" in nm:
            last_parser = nm.split("::")[0]
        if "FieldCodec::For" in nm or "ForMessage" in nm or "ForGroup" in nm:
            wire = (tag & 7) if isinstance(tag, int) else None
            fnum = (tag >> 3) if isinstance(tag, int) else None
            extra = (" elem=" + last_parser) if last_parser else ""
            print("  tag=%s field=%s wire=%s  %s%s"
                  % (hex(tag) if isinstance(tag, int) else tag, fnum, wire, nm, extra))
            if last_parser:
                last_parser_prev = last_parser
                last_parser = None
        else:
            if nm != "?" or any(v is not None for v in
                                (imm.get("x0"), imm.get("x1"), imm.get("x2"), imm.get("x3"))):
                print("  bl %s   x0=%r x1=%r x2=%r x3=%r"
                      % (nm, imm.get("x0"), imm.get("x1"), imm.get("x2"), imm.get("x3")))
        imm = {}
        continue
    if not ops:
        continue
    dst = ops[0]
    if dst.type == ARM64_OP_REG:
        rn = ins.reg_name(dst.reg)
        if rn.startswith("w") and rn[1:].isdigit():
            rn = "x" + rn[1:]
        elif rn.startswith("ws") or rn.startswith("wz"):
            pass
        if ins.mnemonic in ("mov", "movz", "movn") and len(ops) == 2 and ops[1].type == ARM64_OP_IMM:
            imm[rn] = ops[1].imm
        else:
            imm.pop(rn, None)
