"""把客户端 RequestUrls 类的静态字段全部按 (偏移, URL 字符串) 打出来。

用法：
  python urls.py [子串]
"""
import os
import struct
import subprocess
import sys

ADB = r"E:\Program Files\Netease\MuMu\nx_main\adb.exe"
SERIAL = os.environ.get("GF_SERIAL", "127.0.0.1:16384")
PID = os.environ.get("GF_PID", "17009")

CELL = 0x40002b872a20          # RequestUrls 的 TypeInfo usage 单元（运行时地址）


def read(addr, n):
    pg = addr >> 12
    off = addr & 0xFFF
    cnt = (off + n + 4095) // 4096
    r = subprocess.run([ADB, "-s", SERIAL, "exec-out",
                        "dd", "if=/proc/%s/mem" % PID, "bs=4096",
                        "skip=%d" % pg, "count=%d" % cnt],
                       capture_output=True)
    data = r.stdout
    return data[off:off + n] if len(data) > off else b""


def il2cpp_str(addr):
    b = read(addr, 0x14)
    if len(b) < 0x14:
        return None
    ln = struct.unpack_from("<i", b, 0x10)[0]
    if ln <= 0 or ln > 200:
        return None
    raw = read(addr + 0x14, 2 * ln)
    if len(raw) < 2 * ln:
        return None
    try:
        return raw.decode("utf-16-le")
    except UnicodeDecodeError:
        return None


KLASS = struct.unpack("<Q", read(CELL, 8))[0]
STATICS = struct.unpack("<Q", read(KLASS + 0xB8, 8))[0]
print("# klass=%#x statics=%#x" % (KLASS, STATICS))

want = sys.argv[1] if len(sys.argv) > 1 else None
blk = read(STATICS, 0x1080)
print("# blk=%d argv=%r" % (len(blk), sys.argv[1:]))
n_in = 0
n_str = 0
for off in range(0, len(blk) - 7, 8):
    v = struct.unpack_from("<Q", blk, off)[0]
    if not (0x10000000000 < v < 0x7F0000000000):
        continue
    n_in += 1
    s = il2cpp_str(v)
    if s is None:
        continue
    n_str += 1
    if want and want.lower() not in s.lower():
        continue
    print("  +%#06x  %s" % (off, s))
