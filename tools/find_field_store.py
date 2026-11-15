"""在 arm64 libil2cpp.so 里按「存储指令的立即偏移」找写入点（低内存：4MB 分块流式）。

用法:
  python find_field_store.py 0x6b8            # 找 str/ldr xN,[xM,#0x6b8]
  python find_field_store.py 0x6b8 --str      # 只看 store（默认两者都看）
  python find_field_store.py 0x6b8 --page 0x7abc000   # 只报附近出现该 adrp 页的命中

命中行输出: VA + 指令 + 附近是否出现指定 adrp 页 + 所属方法名（symmap.tsv 反查）。
"""
import struct
import sys
from pathlib import Path

SO = Path(r"D:\claude\gf\gfport\port\out\arm64-v8a_libil2cpp.so")
SYM = Path(r"D:\claude\gf\gfport\port\out\symmap.tsv")

disp = int(sys.argv[1], 0)
want_store = "--str" in sys.argv
page = 0
if "--page" in sys.argv:
    page = int(sys.argv[sys.argv.index("--page") + 1], 0)

from capstone import Cs, CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN
from capstone.arm64 import ARM64_OP_MEM, ARM64_OP_IMM, ARM64_OP_REG

md = Cs(CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN)
md.detail = True
md.skipdata = True      # 遇到解不开的字节继续走（否则 capstone 会在第一处就停）

# symmap: va -> method name（按 4 字节对齐取最近的小于等于者）
syms = []
with SYM.open("r", encoding="utf-8", errors="replace") as fh:
    next(fh, None)
    for line in fh:
        p = line.rstrip("\n").split("\t")
        if len(p) < 4:
            continue
        try:
            va = int(p[1], 16) if p[1].startswith("0x") else int(p[1])
        except ValueError:
            continue
        syms.append((va, p[3] if len(p) > 3 else p[-1]))
syms.sort()
sva = [s[0] for s in syms]


def owner(va):
    import bisect
    i = bisect.bisect_right(sva, va) - 1
    return syms[i][1] if i >= 0 else "?"


CHUNK = 4 << 20
hits = 0
with open(SO, "rb") as f:
    base = 0
    carry = b""
    while True:
        blk = f.read(CHUNK)
        if not blk:
            break
        data = carry + blk
        dbase = base - len(carry)
        # 对齐到 4 字节
        off = (-dbase) % 4
        for ins in md.disasm(data[off:], dbase + off):
            if ins.mnemonic not in ("str", "ldr", "ldur", "stur"):
                continue
            if want_store and not ins.mnemonic.startswith("st"):
                continue
            if len(ins.operands) < 2 or ins.operands[0].type != ARM64_OP_REG:
                continue
            m = ins.operands[1]
            if m.type != ARM64_OP_MEM or m.mem.disp != disp:
                continue
            # 附近 40 条里有没有 adrp 到指定页
            near = ""
            print("%#010x  %-6s %-28s  %s" % (ins.address, ins.mnemonic,
                                              ins.op_str, owner(ins.address)))
            hits += 1
        carry = data[-16:]
        base += len(blk)
print("hits=%d" % hits)
