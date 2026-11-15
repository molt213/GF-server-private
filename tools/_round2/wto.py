"""反汇编一个 protobuf 消息的 WriteTo，输出 字段号/线型/写出函数/内存偏移/字段名 表。

用法: python wto.py <类型精确名>

解析要点（Google.Protobuf C# 生成代码）：
  x20 = this；`ldr xN, [x20, #off]` 取字段；`mov w1, #tag` + `bl WriteRawTag` 写 tag；
  紧随的 `bl CodedOutputStream::WriteXxx` 给出线型（singular）；
  非 singular 走 `RepeatedField::WriteTo` 或 map codec（tag 由 codec 自己写）。
"""
import struct
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, r"D:\claude\gf\gfport\port\meta")
from gfmeta import Meta  # noqa: E402

OUT = Path(r"D:\claude\gf\gfport\port\out")
SO = OUT / "arm64-v8a_libil2cpp.so"
META = OUT / "metadata.final.dat"

m = Meta()
FO = m.off["fields"]
RS = 12

needle = sys.argv[1]

tgt = None
for k in range(m.n_types):
    if m.type_name(k) == needle:
        tgt = k
        break
if tgt is None:
    raise SystemExit("type not found: %s" % needle)

d = m.td(tgt)
fs, fc = d["fieldStart"], m.td_u16("field_count")[tgt]
fnums = []          # (fieldname, number)
backing = []        # 实例字段（非 static）
codecs = []         # codec 字段名
for i in range(fs, fs + fc):
    ni, ti, tok = struct.unpack_from("<iii", m.raw, FO + i * RS)
    nm = m.s(ni)
    if nm.endswith("FieldNumber"):
        # const 值
        pass
    fnums.append((i, nm))

# 取 const 值
DVO, DVC = m.off["fieldDefaultValues"], m.cnt["fieldDefaultValues"]
DDAT, DDATN = m.off["fieldAndParameterDefaultValueData"], m.cnt["fieldAndParameterDefaultValueData"]
_DEF = {}
for k in range(DVC // 12):
    fi, ti, di = struct.unpack_from("<iii", m.raw, DVO + k * 12)
    if DDAT + di + 4 <= DDAT + DDATN:
        _DEF[fi] = struct.unpack_from("<i", m.raw, DDAT + di)[0]

num_of = {}
for i, nm in fnums:
    if nm.endswith("FieldNumber"):
        base = nm[:-len("FieldNumber")]
        num_of[base] = _DEF.get(i)

# backing 字段顺序（去掉 FieldNumber / codec / _parser）
order = []
for i, nm in fnums:
    if nm.endswith("FieldNumber") or nm == "_parser" or nm.startswith("_") and nm.endswith("_codec"):
        continue
    order.append(nm)

# 找 WriteTo
MO = m.off["methods"]
ms, mc = d["methodStart"], m.td_u16("method_count")[tgt]
mo_idx = None
for j in range(ms, ms + mc):
    ni = struct.unpack_from("<i", m.raw, MO + j * 52)[0]
    if m.s(ni) == "WriteTo":
        mo_idx = j
        break
if mo_idx is None:
    raise SystemExit("no WriteTo")

D = np.load(OUT / "symmap.npz")
VA = D["va"]
va = int(VA[mo_idx])
print("type [%d] %s WriteTo meta=%d va=%#x" % (tgt, m.type_name(tgt), mo_idx, va))

good = VA > 0
vmap = {int(VA[i]): int(i) for i in np.nonzero(good)[0]}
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
from capstone.arm64 import ARM64_OP_IMM, ARM64_OP_MEM, ARM64_OP_REG  # noqa: E402

md = Cs(CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN)
md.detail = True

reg_off = {}     # reg -> field offset loaded from [x20,#off]
imm = {}
tag = None
cur_off = None
rows = []
for ins in md.disasm(code, va):
    ops = ins.operands
    if ins.mnemonic == "ldr" and len(ops) == 2 and ops[0].type == ARM64_OP_REG \
            and ops[1].type == ARM64_OP_MEM and ins.reg_name(ops[1].mem.base) == "x20":
        rn = ins.reg_name(ops[0].reg)
        reg_off[rn] = ops[1].mem.disp
        cur_off = ops[1].mem.disp
    if ins.mnemonic in ("mov", "movz") and len(ops) == 2 and ops[1].type == ARM64_OP_IMM:
        rn = ins.reg_name(ops[0].reg)
        if rn.startswith("w") and rn[1:].isdigit():
            rn = "x" + rn[1:]
        imm[rn] = ops[1].imm
    if ins.mnemonic in ("bl", "b") and ops and len(ops) == 1 and ops[0].type == ARM64_OP_IMM:
        t = ops[0].imm
        nm = method_name(vmap[t]) if t in vmap else "VA:%#x" % t
        short = nm.split("::")[-1]
        if short == "WriteRawTag":
            tag = imm.get("x1")
        elif short.startswith("Write") and short not in ("WriteRawTag",):
            rows.append((tag, short, cur_off))
            tag = None
        elif "RepeatedField" in nm or "MapField" in nm or "WriteTo" in short:
            rows.append((tag, "CODEC:" + nm, cur_off))
            tag = None
        elif nm in ("VA:0x4ca2250", "VA:0x50ee3c0"):
            lab = "REPEATED_WRITE" if nm.endswith("4ca2250") else "MAP_WRITE"
            rows.append((tag, lab, cur_off))
            tag = None

print("decl-order backing fields:", order)
print("field numbers:", num_of)
print("---- WriteTo 序列 ----")
# offset -> 第几个 backing 字段（按声明序，内存偏移递增；用 uid/已知 tag 校验）
offs = sorted(set(o for _, _, o in rows if o is not None))
off2name = {}
for i, o in enumerate(offs):
    if i < len(order):
        off2name[o] = order[i]
for tag, fn, o in rows:
    nm = off2name.get(o, "?")
    fn2 = num_of.get(nm[:-1] if nm.endswith("_") else nm, "")
    if tag is None:
        print("   off=%#x %-22s field=%s  %s" % (o or 0, nm, fn2, fn))
    else:
        print("   off=%#x %-22s field=%d wire=%d  %s" % (o or 0, nm, tag >> 3, tag & 7, fn))
