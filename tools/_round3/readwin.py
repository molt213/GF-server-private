"""读运行中客户端的一块内存（任意地址，按页 dd），打印 8 字节字（低内存）。

用法:
  python readwin.py 0x40002b87c6f0 0x100        # 从该地址打印 0x100 字节
  python readwin.py 0x40002b87c6f0 0x40 --str 0x10   # 并把 +0x10 处当 char* 打印
"""
import os
import struct
import subprocess
import sys
from pathlib import Path

ADB = r"E:\Program Files\Netease\MuMu\nx_main\adb.exe"
SERIAL = os.environ.get("GF_SERIAL", "127.0.0.1:16384")
PID = os.environ.get("GF_PID", "11364")


def read(addr, n):
    page = addr & ~0xFFF
    off = addr - page
    pages = (off + n + 0xFFF) // 0x1000
    r = subprocess.run([ADB, "-s", SERIAL, "exec-out",
                        "dd", "if=/proc/%s/mem" % PID, "bs=4096",
                        "skip=%d" % (page >> 12), "count=%d" % pages],
                       capture_output=True)
    return r.stdout[off:off + n]


def main():
    addr = int(sys.argv[1], 0)
    n = int(sys.argv[2], 0)
    data = read(addr, n)
    if len(data) < n:
        print("short read: %d/%d" % (len(data), n))
    for i in range(0, len(data), 8):
        w = struct.unpack_from("<Q", data, i)[0]
        print("  +%#05x = %#018x" % (i, w))
    if "--str" in sys.argv:
        o = int(sys.argv[sys.argv.index("--str") + 1], 0)
        p = struct.unpack_from("<Q", data, o)[0]
        s = read(p, 128)
        print("  [%#x+%#x] -> %#x = %r" % (addr, o, p, s.split(b"\x00")[0]))


main()
