"""读客户端内存：打印 VA 起始的 N 个 8 字节值，并对其中落在可读区间的指针尝试打印 C 串。

用法：
  python memq.py <va> [n]            # va 按 libil2cpp 文件 VA（自动加 0x400023a00000），>0x1000000000 当绝对地址
  python memq.py <va> [n] --kname    # 把 [va] 当 Il2CppClass*，扫前 0x200 字节找类名候选
"""
import os
import struct
import subprocess
import sys

ADB = r"E:\Program Files\Netease\MuMu\nx_main\adb.exe"
SERIAL = os.environ.get("GF_SERIAL", "127.0.0.1:16384")
PID = os.environ.get("GF_PID", "17009")
BASE = 0x400023a00000


def read(addr, n):
    pg = addr >> 12
    off = addr & 0xFFF
    need = off + n
    cnt = (need + 4095) // 4096
    r = subprocess.run([ADB, "-s", SERIAL, "exec-out",
                        "dd", "if=/proc/%s/mem" % PID, "bs=4096",
                        "skip=%d" % pg, "count=%d" % cnt],
                       capture_output=True)
    data = r.stdout
    if len(data) < off + n:
        return data[off:] if len(data) > off else b""
    return data[off:off + n]


def cstr(addr, maxlen=64):
    b = read(addr, maxlen)
    z = b.find(b"\x00")
    if z < 0:
        z = len(b)
    try:
        return b[:z].decode("utf-8")
    except UnicodeDecodeError:
        return None


def il2cpp_str(addr):
    """Il2Cpp String 对象：+0x10 = length(int32)，+0x14 = UTF-16LE 字符。"""
    b = read(addr, 0x40)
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


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    va = int(args[0], 0)
    n = int(args[1]) if len(args) > 1 else 8
    abs_ = ("--abs" in sys.argv) or va > 0x1000000000
    addr = va if abs_ else BASE + va
    print("addr %#x" % addr)
    if "--kname" in sys.argv:
        blk = read(addr, 0x220)
        for off in range(0, len(blk) - 8, 8):
            v = struct.unpack_from("<Q", blk, off)[0]
            if 0x4000000000 < v < 0x8000000000:
                s = cstr(v, 64)
                if s and s.isprintable() and len(s) > 1 and not s.startswith("\x00"):
                    print("  +%#04x -> %#x  %r" % (off, v, s))
        return
    blk = read(addr, 8 * n)
    for i in range(0, len(blk) // 8):
        v = struct.unpack_from("<Q", blk, i * 8)[0]
        line = "  +%#04x = %#018x" % (i * 8, v)
        if 0x4000000000 < v < 0x8000000000:
            s = cstr(v, 48)
            if s and s.isprintable():
                line += "   %r" % s
            if "--u16" in sys.argv:
                t = il2cpp_str(v)
                if t:
                    line += "   str=%r" % t
        print(line)


main()
