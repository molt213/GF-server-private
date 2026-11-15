"""用客户端运行时内存里的 metadata 修补磁盘 metadata 的坏字面量条目。

背景：磁盘 metadata.final.dat 的 stringLiteral 段有 2060 条被反作弊/恢复流程
弄坏（litgrep/lit_slot 对它们返回乱码）。客户端进程内存里的同一份 metadata
是完好的（除前 8 字节 magic/version 被清零），段偏移与磁盘版完全一致。

用法:
  python fix_literals.py                # 生成 metadata.memfix.dat（不动原文件）
  python fix_literals.py --show 864     # 直接从内存镜像打印某条字面量
  python fix_literals.py --stat         # 只统计坏条目数
"""
import struct
import sys
from pathlib import Path

OUT = Path(r"D:\claude\gf\gfport\port\out")
META = OUT / "metadata.final.dat"
MEM = Path(r"D:\claude\gf\gfserver\tools\_meta_mem.bin")
FIXED = OUT / "metadata.memfix.dat"

SL_OFF, SL_CNT = 272, 307192          # stringLiteral 段（两端一致）
SLD_OFF, SLD_CNT = 307464, 1026904     # stringLiteralData 段


def bad(blob, i, off):
    ln, di = struct.unpack_from("<II", blob, off + 8 * i)
    return ln > 400 or di + ln > SLD_CNT


def main():
    mem = MEM.read_bytes()
    if "--show" in sys.argv:
        i = int(sys.argv[sys.argv.index("--show") + 1])
        ln, di = struct.unpack_from("<II", mem, SL_OFF + 8 * i)
        print(repr(mem[SLD_OFF + di:SLD_OFF + di + ln].decode("utf-8", "replace")))
        return
    raw = bytearray(META.read_bytes())
    n = SL_CNT // 8
    fixed = 0
    for i in range(n):
        if bad(raw, i, SL_OFF):
            ln, di = struct.unpack_from("<II", mem, SL_OFF + 8 * i)
            if ln > 400 or di + ln > SLD_CNT:
                continue
            raw[SL_OFF + 8 * i:SL_OFF + 8 * i + 8] = mem[SL_OFF + 8 * i:SL_OFF + 8 * i + 8]
            fixed += 1
    print("坏条目修补 %d / %d" % (fixed, n))
    if "--stat" in sys.argv:
        return
    FIXED.write_bytes(bytes(raw))
    print("写出", FIXED, len(raw), "字节")


main()
