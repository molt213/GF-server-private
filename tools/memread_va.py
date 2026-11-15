"""读客户端进程内存里的任意 VA（低内存：按页 dd，一次一页，走 adb exec-out）。

用法:
  python memread_va.py 0x7abc918                 # 打印该地址的 8 字节值
  python memread_va.py 0x7abc918 +0xb8 +0x6b8    # 指针链：先读地址，再依次 +off 解引用
  python memread_va.py --u32 0x7abc918           # 按 4 字节读

基址：libil2cpp.so 在客户端里映射在 0x400023a00000（用 /proc/pid/maps 校验），
文件 VA + 基址 = 运行时 VA。
"""
import os
import struct
import subprocess
import sys

ADB = r"E:\Program Files\Netease\MuMu\nx_main\adb.exe"
SERIAL = os.environ.get("GF_SERIAL", "emulator-5554")
PID = os.environ.get("GF_PID", "8008")
BASE = 0x400023a00000

args = [a for a in sys.argv[1:] if not a.startswith("--")]
width = 4 if "--u32" in sys.argv else 8
va = int(args[0], 0)
ABS = ("--abs" in sys.argv) or va > 0x1000000000      # 堆地址直接用，不加基址


def read(addr, n=0x100):
    pg = addr >> 12
    off = addr & 0xFFF
    r = subprocess.run([ADB, "-s", SERIAL, "exec-out",
                        "dd", "if=/proc/%s/mem" % PID, "bs=4096",
                        "skip=%d" % pg, "count=1"],
                       capture_output=True)
    data = r.stdout
    if len(data) < off + n:
        raise SystemExit("short read at %#x (got %d bytes, stderr=%r)"
                         % (addr, len(data), r.stderr[-200:]))
    return data[off:off + n]


def deref(addr):
    b = read(addr, 16)
    if width == 8:
        return struct.unpack_from("<Q", b, 0)[0]
    return struct.unpack_from("<I", b, 0)[0]


cur = va if ABS else BASE + va
print("va %#x -> runtime %#x" % (va, cur))
if "--base" in sys.argv:
    val = cur                      # 把入参当地址：下一步 [+off] 读对象自身字段
    print("  base = %#x" % cur)
else:
    val = deref(cur)
    print("  [%#x] = %#x" % (cur, val))
for step in args[1:]:
    off = int(step, 0)
    nxt = val + off
    v = deref(nxt)
    print("  [%#x + %#x] = %#x   (-> %#x)" % (val, off, v, v))
    val = v

if "--str" in sys.argv:
    b = read(val, 128)
    z = b.find(b"\x00")
    print("  cstr @ %#x = %r" % (val, b[:z if z >= 0 else 128].decode("utf-8", "replace")))
