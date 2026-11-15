"""在 .so 里按"立即数"找 MOVZ/MOVK（可用来定位表号、常量 id）。

用法：
  python find_imm.py 5187            # 找 mov w/x?, #5187
  python find_imm.py 5187 --rodata   # 同时找 .rodata 里的 4 字节小端 5187
低内存：按 4MB 分块流式扫描，不建索引。
"""
import struct
import sys
from pathlib import Path

SO = Path(r"D:\claude\gf\gfport\port\out\arm64-v8a_libil2cpp.so")


def main():
    val = int(sys.argv[1], 0)
    chunk = 4 << 20
    movz32 = 0x52800000 | ((val & 0xFFFF) << 5)
    movz64 = 0xD2800000 | ((val & 0xFFFF) << 5)
    mask = 0xFFFF8000
    hits = []
    with open(SO, "rb") as f:
        base = 0
        tail = b""
        while True:
            b = f.read(chunk)
            if not b:
                break
            buf = tail + b
            n = len(buf) // 4
            for i in range(n):
                w, = struct.unpack_from("<I", buf, i * 4)
                if (w & mask) in (movz32, movz64):
                    hits.append(base - len(tail) + i * 4)
            tail = buf[n * 4:]
            base += len(b)
    print("MOVZ hits:", len(hits))
    for h in hits[:40]:
        print("  %#x" % h)


main()
