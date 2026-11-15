"""ReadUserInfo 里 fix_act_info 解析块的带注解反汇编。

- adrp+ldr 解析数据槽 → 经重定位/镜像链解回字符串字面量
- bl 目标注方法名
- 打印窗口: python fx_readfix.py <start_hex> <n_insn>
"""
import bisect
import struct
import sys

import numpy as np
from capstone import Cs, CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN

sys.path.insert(0, r"D:\claude\gf\gfport\port\proto")
import dis_tool as dt  # noqa: E402

R_OFF = np.load(r"D:\claude\gf\gfport\port\out\cg_roff.npy")
R_ADD = np.load(r"D:\claude\gf\gfport\port\out\cg_radd.npy")
slot2add = {}
for off, add in zip(R_OFF, R_ADD):
    slot2add.setdefault(int(off), int(add))

# addend(mirror) -> d -> literal idx -> text
add2d = {}
po_, pc = dt.m.off["metadataUsagePairs"], dt.m.cnt["metadataUsagePairs"]
PAIRS = np.frombuffer(dt.m.raw, dtype="<u4", count=(pc // 8) * 2,
                      offset=po_).reshape(-1, 2)
lit2text = {}


def lit_text(i):
    if i in lit2text:
        return lit2text[i]
    lo = dt.m.off["stringLiteral"]
    do_ = dt.m.off["stringLiteralData"]
    dc = dt.m.cnt["stringLiteralData"]
    ln, off = struct.unpack_from("<II", dt.m.raw, lo + i * 8)
    s = ""
    if 0 < ln <= 256 and off + ln <= dc:
        s = dt.m.raw[do_ + off:do_ + off + ln].decode("utf-8", "replace")
    lit2text[i] = s
    return s


mask5 = (PAIRS[:, 1] >> 29) == 5


def slot_lit(slot_va):
    add = slot2add.get(slot_va)
    if add is None:
        return None
    if (add - dt.USAGE_BASE) % 8:
        return None
    d = (add - dt.USAGE_BASE) // 8
    rows = PAIRS[(PAIRS[:, 0] == d) & mask5]
    if not len(rows):
        return None
    i = int(rows[0][1] & 0x1FFFFFFF)
    return lit_text(i)


# ---- symmap for bl ----
rev = {}
with open(r"D:\claude\gf\gfport\port\out\symmap.tsv", "r",
          encoding="utf-8", errors="replace") as fh:
    next(fh, None)
    for line in fh:
        p = line.rstrip("\n").split("\t")
        if len(p) < 5:
            continue
        try:
            va = int(p[4], 16)
        except ValueError:
            continue
        if va >= 0:
            rev.setdefault(va, "%s::%s" % (p[2], p[3]))
vas = sorted(rev)

start = int(sys.argv[1], 16)
n = int(sys.argv[2]) if len(sys.argv) > 2 else 300
k = start // 0x800000
raw = open(r"D:\claude\gf\gfserver\tools\_seg_%d.bin" % k, "rb").read()
off = start - k * 0x800000
md = Cs(CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN)
regpage = {}
for ins in md.disasm(raw[off:off + n * 4], start):
    txt = "  %#x  %-8s %s" % (ins.address, ins.mnemonic, ins.op_str)
    if ins.mnemonic == "adrp":
        parts = ins.op_str.split(", ")
        regpage[parts[0]] = int(parts[1].replace("#", ""), 16)
        txt += "   ; page"
    else:
        # 任何写寄存器的指令都使该寄存器的 adrp 缓存失效
        dst = ins.op_str.split(",")[0].strip()
        if dst in regpage and ins.mnemonic != "ldr":
            del regpage[dst]
        if ins.mnemonic in ("ldr", "ldrb", "ldrh", "str") and "[" in ins.op_str:
            try:
                inner = ins.op_str.split("[", 1)[1].split("]", 1)[0]
                if ", " in inner:
                    rn, imm = inner.split(", ")
                    immv = int(imm.replace("#", ""), 16) if imm.startswith("#") else 0
                else:
                    rn, immv = inner, 0
                if rn in regpage:
                    va = regpage[rn] + immv
                    t = slot_lit(va)
                    if t:
                        txt += "   ; LIT %r" % t
                    else:
                        txt += "   ; slot %#x" % va
            except (ValueError, IndexError):
                pass
            dst = ins.op_str.split(",")[0].strip()
            if dst in regpage:
                del regpage[dst]
    if ins.mnemonic in ("bl", "b") and ins.op_str.startswith("#"):
        t = int(ins.op_str[1:], 16)
        if t in rev:
            txt += "   ; -> " + rev[t]
    print(txt)
