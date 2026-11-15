"""Small runtime memory reader for the client process (MuMu). Read-only.

usage:
  python re_mem.py <va_hex> [--abs] [--u32] [--str] [--cls] [--chain 0xb8,0x108]
  python re_mem.py --utf16 <ptr_hex> [--abs]

VA is interpreted as libil2cpp link-time VA unless --abs is given.
Env: GF_ADB (adb path), GF_SERIAL, GF_PID.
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


def page(addr, blocks=1):
    key = (addr & ~0xFFF, blocks)
    if key in _cache:
        return _cache[key]
    r = subprocess.run([ADB, "-s", SERIAL, "exec-out",
                        "dd", "if=/proc/%s/mem" % PID, "bs=4096",
                        "skip=%d" % ((addr & ~0xFFF) // 4096),
                        "count=%d" % blocks],
                       capture_output=True)
    d = r.stdout if r.returncode == 0 else b""
    _cache[key] = d
    return d


def read(addr, n):
    p = addr & ~0xFFF
    off = addr - p
    blocks = (off + n + 4095) // 4096
    d = page(addr, blocks)
    if len(d) < off + n:
        raise SystemExit("short read at %#x (got %d)" % (addr, len(d)))
    return d[off:off + n]


def u64(a):
    return struct.unpack("<Q", read(a, 8))[0]


def u32(a):
    return struct.unpack("<I", read(a, 4))[0]


def cstr(addr, n=80):
    d = read(addr, n)
    z = d.find(b"\x00")
    return d[:z if z >= 0 else n].decode("utf-8", "replace")


def netstr(addr):
    ln = struct.unpack("<i", read(addr + 0x10, 4))[0]
    if not (0 < ln < 400):
        return None
    return read(addr + 0x14, ln * 2).decode("utf-16-le", "replace")


def main():
    a = sys.argv[1:]
    if not a:
        print(__doc__)
        return
    if a[0] == "--utf16":
        ptr = int(a[1], 0)
        if "--abs" not in a:
            ptr += BASE
        print(repr(netstr(ptr)))
        return
    va = int(a[0], 0)
    if "--abs" not in a:
        va += BASE
    val = va if "--base" in a else u64(va)
    print("slot %#x = %#x" % (va, val))
    if "--u32" in a:
        print("  u32 = %d / %#x" % (u32(va), u32(va)))
    if "--str" in a:
        print("  .NET str = %r" % (netstr(val),))
    if "--cstr" in a:
        print("  cstr = %r" % (cstr(val, 64),))
    if "--cls" in a:
        try:
            klass = u64(val)
            print("  klass %#x name = %r" % (klass, cstr(u64(klass + 0x10), 48)))
        except SystemExit:
            print("  klass name unreadable")
    if "--chain" in a:
        cur = val
        for step in a[a.index("--chain") + 1].split(","):
            off = int(step, 0)
            nxt = u64(cur + off)
            print("  [%#x + %#x] = %#x" % (cur, off, nxt))
            try:
                print("    -> .NET str %r" % (netstr(nxt),))
            except SystemExit:
                pass
            cur = nxt


main()
