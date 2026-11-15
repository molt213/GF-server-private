"""反汇编进程内存里的（解密后）方法体。

原因：部分方法体在 libil2cpp.so 文件里是加密的（磁盘上是乱码），
运行时解密到内存。文件版反汇编会在加密边界断掉；这里用 /proc/pid/mem
dump 的窗口做同样的事，BL 目标用 symmap 反查符号。

窗口 dump 方式见 tools/README 或会话记录：
  dd if=/proc/<pid>/mem of=... bs=4096 skip=$(( (0x400023a00000 + <base>) / 4096 ))
第一个 LOAD 段的文件偏移 == 虚拟地址（vaddr），内存基址 0x400023a00000
（ASLR 后；从 /proc/pid/maps 的 libil2cpp r--p 行读取）。
"""
import struct
import sys
from pathlib import Path

import numpy as np
from capstone import Cs, CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN

sys.path.insert(0, r"D:\claude\gf\gfport\port\proto")
import dis_tool  # noqa: E402  (loads symmap + metadata names)

MEM = Path(r"D:\claude\gf\gfserver\tools\so_tail_mem.bin")
MEM_BASE = 0x37f8000  # va of dump offset 0

# va -> symbol reverse map
rev = {}
for g in range(dis_tool.NM):
    v = int(dis_tool.VA[g])
    if v >= 0:
        rev.setdefault(v, "%s::%s" % (dis_tool.full[int(dis_tool.mtype[g])], dis_tool.mname[g]))


def main():
    raw = MEM.read_bytes()
    start = int(sys.argv[1], 16) if len(sys.argv) > 1 else 0x37ff000
    count = int(sys.argv[2]) if len(sys.argv) > 2 else 260
    off = start - MEM_BASE
    md = Cs(CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN)
    md.detail = False
    code = raw[off:off + count * 4]
    for ins in md.disasm(code, start):
        note = ""
        if ins.mnemonic in ("bl", "b") and ins.op_str.startswith("#"):
            t = int(ins.op_str[1:], 16)
            sym = rev.get(t)
            if sym:
                note = "   -> " + sym
        print("  %#x  %-8s %s%s" % (ins.address, ins.mnemonic, ins.op_str, note))


if __name__ == "__main__":
    main()
