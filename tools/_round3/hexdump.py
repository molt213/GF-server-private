"""侦察脚本(只读)：hexdump 客户端进程任意绝对地址区间。

用法: python hexdump.py <hexaddr> [len=0x100] [--qword]
"""
import os
import struct
import subprocess
import sys

ADB = r"E:\Program Files\Netease\MuMu\nx_main\adb.exe"
SERIAL = os.environ.get("GF_SERIAL", "127.0.0.1:16384")
PID = os.environ.get("GF_PID", "11364")
_cache = {}


def page(pg):
    if pg not in _cache:
        r = subprocess.run([ADB, "-s", SERIAL, "exec-out",
                            "dd", "if=/proc/%s/mem" % PID, "bs=4096",
                            "skip=%d" % pg, "count=1"], capture_output=True)
        _cache[pg] = r.stdout[:4096]
    return _cache[pg]


def read(addr, n):
    out = b""
    while len(out) < n:
        a = addr + len(out)
        b = page(a >> 12)
        off = a & 0xFFF
        chunk = b[off:off + (n - len(out))] if b else b""
        if not chunk:
            out += b"\x00" * min(4096 - off, n - len(out))
            continue
        out += chunk
    return out


def cstr(a, n=48):
    b = read(a, n)
    z = b.find(b"\x00")
    return b[:z if z >= 0 else n].decode("utf-8", "replace")


def main():
    addr = int(sys.argv[1], 0)
    n = int(sys.argv[2], 0) if len(sys.argv) > 2 else 0x100
    qw = "--qword" in sys.argv
    blk = read(addr, n)
    if "--str" in sys.argv:
        print("%#x: %r" % (addr, cstr(addr, n)))
        return
    for i in range(0, len(blk), 16):
        chunk = blk[i:i + 16]
        hexs = " ".join("%02x" % b for b in chunk)
        asc = "".join(chr(b) if 32 <= b < 127 else "." for b in chunk)
        anno = ""
        if qw:
            v = struct.unpack_from("<Q", chunk + b"\x00" * (8 - len(chunk)))[0]
            if 0x4000000000 < v < 0x8000000000:
                s = cstr(v, 40)
                if s and s.isprintable():
                    anno = "   -> %#x %r" % (v, s)
        print("%#014x  %-48s %s%s" % (addr + i, hexs, asc, anno))


main()
