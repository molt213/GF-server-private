"""Read-only inspector for managed List`1 / Dictionary`2 / arrays in the client.

usage:
  python re_obj.py <obj_va> [--abs] [--list N] [--dict N] [--str] [--fields 0x10,0x18]

Outputs list count and first N elements (strings when they look like .NET strings),
or dictionary count and first N key/value pairs. No writes.
"""
import os
import struct
import subprocess
import sys

ADB = os.environ.get("GF_ADB", r"D:\claude\通用目录\.tools\platform-tools\adb.exe")
SERIAL = os.environ.get("GF_SERIAL", "127.0.0.1:16384")
PID = os.environ.get("GF_PID", "7015")
BASE = int(os.environ.get("GF_BASE", "0x400023a00000"), 0)

_cache = {}


def _page(addr, blocks):
    key = (addr & ~0xFFF, blocks)
    if key in _cache:
        return _cache[key]
    r = subprocess.run([ADB, "-s", SERIAL, "exec-out",
                        "dd", "if=/proc/%s/mem" % PID, "bs=4096",
                        "skip=%d" % ((addr & ~0xFFF) // 4096),
                        "count=%d" % blocks], capture_output=True)
    d = r.stdout if r.returncode == 0 else b""
    _cache[key] = d
    return d


def read(addr, n):
    off = addr & 0xFFF
    d = _page(addr, (off + n + 4095) // 4096)
    if len(d) < off + n:
        raise ValueError("short read %#x" % addr)
    return d[off:off + n]


def u64(a):
    return struct.unpack("<Q", read(a, 8))[0]


def i32(a):
    return struct.unpack("<i", read(a, 4))[0]


def cstr(a, n=64):
    d = read(a, n)
    z = d.find(b"\x00")
    return d[:z if z >= 0 else n].decode("utf-8", "replace")


def netstr(a):
    try:
        ln = i32(a + 0x10)
        if not (0 < ln < 300):
            return None
        return read(a + 0x14, ln * 2).decode("utf-16-le", "replace")
    except ValueError:
        return None


def show_value(a):
    s = netstr(a)
    if s is not None:
        return repr(s)
    try:
        return "obj klass=%s" % cstr(u64(u64(a) + 0x10), 32)
    except ValueError:
        return "?"


def main():
    a = sys.argv[1:]
    if not a:
        print(__doc__)
        return
    va = int(a[0], 0)
    if "--abs" not in a:
        va += BASE
    if "--fields" in a:
        for step in a[a.index("--fields") + 1].split(","):
            off = int(step, 0)
            print("  [+%#x] = %#x" % (off, u64(va + off)))
    if "--list" in a:
        n = int(a[a.index("--list") + 1])
        size = i32(va + 0x18)
        items = u64(va + 0x10)
        print("List size=%d items=%#x" % (size, items))
        for i in range(min(n, size)):
            try:
                el = u64(items + 0x20 + 8 * i)
            except ValueError:
                print("  [%d] unreadable" % i)
                break
            print("  [%d] %s" % (i, show_value(el)))
    if "--dict" in a:
        n = int(a[a.index("--dict") + 1])
        cnt = i32(va + 0x20)
        ent = u64(va + 0x18)
        print("Dict count=%d entries=%#x" % (cnt, ent))
        shown = 0
        i = 0
        while shown < n and i < cnt + 8:
            base = ent + 0x20 + i * 0x18
            try:
                key = u64(base + 0x8)
                val = u64(base + 0x10)
            except ValueError:
                break
            if key:
                print("  {%s: %s}" % (show_value(key), show_value(val)))
                shown += 1
            i += 1


main()
