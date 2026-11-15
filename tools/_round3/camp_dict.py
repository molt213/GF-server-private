"""读客户端内存里的 Dictionary<int,Ref>（.NET/IL2CPP 布局）：
  +0x10 buckets, +0x18 entries, +0x20 count, Entry = {int hashCode; int next; int key; pad; void* value} (0x18)

用法:
  python camp_dict.py <dict_addr> [max_entries]
"""
import os
import re
import struct
import subprocess
import sys

ADB = r"E:\Program Files\Netease\MuMu\nx_main\adb.exe"
SERIAL = os.environ.get("GF_SERIAL", "127.0.0.1:16384")
PID = os.environ.get("GF_PID", "11364")
BASE = 0x400023a00000
DEV_TMP = "/data/local/tmp/camp_page.bin"
LOC_PAGE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_camp_page.bin")
_CACHE = {}


def pull_page(pg):
    subprocess.run([ADB, "-s", SERIAL, "shell", "dd",
                    "if=/proc/%s/mem" % PID, "of=%s" % DEV_TMP,
                    "bs=4096", "skip=%d" % pg, "count=1"], capture_output=True)
    subprocess.run([ADB, "-s", SERIAL, "pull", DEV_TMP, LOC_PAGE],
                   capture_output=True)
    with open(LOC_PAGE, "rb") as f:
        return f.read()


def read_mem(addr, n):
    out = bytearray()
    cur, left = addr, n
    while left > 0:
        pg, off = cur >> 12, cur & 0xFFF
        if pg not in _CACHE:
            _CACHE[pg] = pull_page(pg)
        want = min(0x1000 - off, left)
        out += _CACHE[pg][off:off + want]
        cur += want
        left -= want
    return bytes(out)


def u64(a):
    return struct.unpack_from("<Q", read_mem(a, 8), 0)[0]


def i32(a):
    return struct.unpack_from("<i", read_mem(a, 4), 0)[0]


def cstr(addr, n=64):
    if not addr:
        return ""
    b = read_mem(addr, n)
    z = b.find(b"\x00")
    return b[:z if z >= 0 else n].decode("utf-8", "replace")


def klass_name(obj):
    k = u64(obj)
    if not k:
        return "?nullklass"
    return cstr(u64(k + 0x10))


def main():
    d = int(sys.argv[1], 0)
    lim = int(sys.argv[2], 0) if len(sys.argv) > 2 else 200
    print("dict %#x" % d)
    buckets = u64(d + 0x10)
    entries = u64(d + 0x18)
    cnt = i32(d + 0x20)
    print("  buckets=%#x entries=%#x count=%d" % (buckets, entries, cnt))
    n = max(0, min(cnt, lim))
    if n == 0:
        return
    raw = read_mem(entries, 0x18 * n)
    for k in range(n):
        h, nx, key, val = struct.unpack_from("<iiiQ", raw, k * 0x18)
        print("  [%3d] key=%d  value=%#x  %s" % (k, key, val,
                                                 klass_name(val) if val else "NULL"))
    print("... total count = %d" % cnt)


main()
