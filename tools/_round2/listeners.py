"""解析某个 *NetworkController::InitResponseListeners，输出 协议号 -> 处理函数。

做法：adrp+ldr 得到槽地址 -> ldr x2,[x8] 即 delegate 的 MethodInfo 槽 ->
RegisterListener(id, parser, delegate) 的 w1 是协议号。

用法: python listeners.py <meta_idx>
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
USAGE_BASE = 0x7E5F368

m = Meta()
R_OFF = np.load(OUT / "cg_roff.npy")
R_ADD = np.load(OUT / "cg_radd.npy")
slot2add = {}
for off, add in zip(R_OFF, R_ADD):
    slot2add.setdefault(int(off), int(add))
po, pc = m.off["metadataUsagePairs"], m.cnt["metadataUsagePairs"]
PAIRS = np.frombuffer(m.raw, dtype="<u4", count=(pc // 8) * 2, offset=po).reshape(-1, 2)
dst2enc = {int(a): int(b) for a, b in PAIRS}
MO = m.off["methods"]


def meth_name(mi):
    base = MO + mi * 52
    ni, decl = struct.unpack_from("<ii", m.raw, base)
    tn = m.type_name(decl) if 0 <= decl < m.n_types else "?%d" % decl
    return "%s::%s" % (tn, m.s(ni))


def slot_method(slot):
    add = slot2add.get(slot)
    if add is None or add < USAGE_BASE or (add - USAGE_BASE) % 8:
        return None
    enc = dst2enc.get((add - USAGE_BASE) // 8)
    if enc is None or (enc >> 29) != 3:
        return None
    return meth_name(enc & 0x1FFFFFFF)


mid = int(sys.argv[1])
D = np.load(OUT / "symmap.npz")
VA = D["va"]
va = int(VA[mid])
nxt = int(np.sort(VA[VA > va])[0])
size = min(nxt - va, 0x4000)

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
mf = open(META, "rb")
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
    tn = m.s(struct.unpack_from("<i", m.raw, 0)[0]) if False else None
    mf.seek(off["typeDefinitions"] + decl * 100)
    rec = mf.read(100)
    a, b = struct.unpack_from("<ii", rec, 0)
    return "%s::%s" % (s(a), s(nidx))


vmap = {int(VA[i]): int(i) for i in np.nonzero(VA > 0)[0]}
with open(SO, "rb") as f:
    f.seek(va)
    code = f.read(size)

from capstone import Cs, CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN  # noqa: E402
from capstone.arm64 import ARM64_OP_IMM, ARM64_OP_MEM, ARM64_OP_REG  # noqa: E402

md = Cs(CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN)
md.detail = True

print("== %s  (meta=%d va=%#x)" % (method_name(mid), mid, va))
page = {}
slot_reg = {}
pending_delegate = None
last_parser = None
imm = {}
for ins in md.disasm(code, va):
    ops = ins.operands
    if ins.mnemonic == "adrp" and len(ops) == 2 and ops[0].type == ARM64_OP_REG:
        page[ins.reg_name(ops[0].reg)] = ops[1].imm
        continue
    if ins.mnemonic == "ldr" and len(ops) == 2 and ops[0].type == ARM64_OP_REG \
            and ops[1].type == ARM64_OP_MEM:
        base = ins.reg_name(ops[1].mem.base)
        dst = ins.reg_name(ops[0].reg)
        if base in page:
            # adrp+ldr 取槽（page 里的是最近的 adrp，优先）
            slot = page[base] + ops[1].mem.disp
            slot_reg[dst] = slot
            if dst == base:
                page.pop(base, None)
            continue
        if base in slot_reg:
            if dst == "x2":
                pending_delegate = slot_reg[base]
            continue
    if ins.mnemonic in ("mov", "movz") and len(ops) == 2 and ops[1].type == ARM64_OP_IMM:
        rn = ins.reg_name(ops[0].reg)
        if rn.startswith("w") and rn[1:].isdigit():
            rn = "x" + rn[1:]
        imm[rn] = ops[1].imm
        continue
    if ins.mnemonic in ("bl", "b") and ops and ops[0].type == ARM64_OP_IMM:
        nm = method_name(vmap[ops[0].imm]) if ops[0].imm in vmap else "?"
        if "get_Parser" in nm:
            last_parser = nm.split("::")[0]
        if "RegisterListener" in nm:
            pid = imm.get("x1")
            h = slot_method(pending_delegate) if pending_delegate else None
            print("  %-8s <- %-40s  (delegate slot %s)"
                  % (pid, h or "?", hex(pending_delegate) if pending_delegate else None))
            pending_delegate = None
        imm = {}
        continue
    if ops and ops[0].type == ARM64_OP_REG:
        rn = ins.reg_name(ops[0].reg)
        if rn.startswith("w") and rn[1:].isdigit():
            rn = "x" + rn[1:]
        imm.pop(rn, None)
