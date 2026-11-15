"""精确按页读客户端进程内存（dd 到设备临时文件 + adb pull，避免 exec-out 的
状态信息混入/换行转换；页内容按地址缓存）。

用法:
  python camp_rd.py q <addr> [+off]...      # 逐级解引用；入参为 .so 文件 VA，>0x1000000000 当绝对地址
  python camp_rd.py u64 <addr> [n]          # 打 n 个 u64
  python camp_rd.py u32 <addr> [n]          # 打 n 个 u32
  python camp_rd.py f <class_cell_VA> [n]   # [cell]=Il2CppClass → 列 fields[] 的 offset/name
  python camp_rd.py cls <klass_addr>        # 直接给 klass 地址，打 name/parent/instance_size
"""
import os
import struct
import subprocess
import sys

ADB = r"E:\Program Files\Netease\MuMu\nx_main\adb.exe"
SERIAL = os.environ.get("GF_SERIAL", "127.0.0.1:16384")
PID = os.environ.get("GF_PID", "11364")
BASE = 0x400023a00000
DEV_TMP = "/data/local/tmp/camp_page.bin"
LOC_PAGE = r"D:\claude\gf\gfserver\tools\_round3\_camp_page.bin"


def pull_page(pg):
    subprocess.run([ADB, "-s", SERIAL, "shell", "dd",
                    "if=/proc/%s/mem" % PID, "of=%s" % DEV_TMP,
                    "bs=4096", "skip=%d" % pg, "count=1"],
                   capture_output=True)
    subprocess.run([ADB, "-s", SERIAL, "pull", DEV_TMP, LOC_PAGE],
                   capture_output=True)
    with open(LOC_PAGE, "rb") as f:
        return f.read()


_CACHE = {}


def read_mem(addr, n):
    out = bytearray()
    cur, left = addr, n
    while left > 0:
        pg, off = cur >> 12, cur & 0xFFF
        if pg not in _CACHE:
            _CACHE[pg] = pull_page(pg)
        page = _CACHE[pg]
        want = min(0x1000 - off, left)
        if len(page) < off + want:
            raise SystemExit("short read @%#x (page %d len %d)" % (cur, pg, len(page)))
        out += page[off:off + want]
        cur += want
        left -= want
    return bytes(out)


def u64(a):
    return struct.unpack_from("<Q", read_mem(a, 8), 0)[0]


def absaddr(a):
    return a if a > 0x1000000000 else BASE + a


def cstr(addr, n=80):
    b = read_mem(addr, n)
    z = b.find(b"\x00")
    return b[:z if z >= 0 else n].decode("utf-8", "replace")


def klass_info(klass):
    name_p = u64(klass + 0x10)
    ns_p = u64(klass + 0x18)
    parent = u64(klass + 0x58)
    fields = u64(klass + 0x80)
    static_f = u64(klass + 0xB8)
    isize = struct.unpack_from("<I", read_mem(klass + 0x110, 4), 0)[0]
    print("klass=%#x name=%s ns=%s parent=%#x fields=%#x static=%#x size=%#x"
          % (klass, cstr(name_p) if name_p else "?", cstr(ns_p) if ns_p else "",
             parent, fields, static_f, isize))
    return fields


def dump_fields(fields, n=48):
    if not fields:
        print("  (no fields)")
        return
    raw = read_mem(fields, 0x20 * n)
    for k in range(n):
        fn, ft, fp, foff, ftok = struct.unpack_from("<QQQiI", raw, k * 0x20)
        if not fn:
            break
        print("  [%2d] off=%#06x tok=%#x %s" % (k, foff & 0xFFFFFFFF, ftok, cstr(fn)))


def main():
    m = sys.argv[1]
    if m == "q":
        args = sys.argv[2:]
        a = absaddr(int(args[0], 0))
        v = u64(a)
        print("[%#x] = %#x" % (a, v))
        for tok in args[1:]:
            v = u64(v + int(tok, 0))
            print("  -> %#x" % v)
    elif m in ("u64", "u32"):
        a = absaddr(int(sys.argv[2], 0))
        n = int(sys.argv[3], 0) if len(sys.argv) > 3 else 8
        if m == "u64":
            b = read_mem(a, n * 8)
            for k in range(n):
                print("  +%#05x %#018x" % (k * 8, struct.unpack_from("<Q", b, k * 8)[0]))
        else:
            b = read_mem(a, n * 4)
            for k in range(n):
                print("  +%#05x %#010x" % (k * 4, struct.unpack_from("<I", b, k * 4)[0]))
    elif m == "f":
        cell = absaddr(int(sys.argv[2], 0))
        klass = u64(cell)
        print("cell[%#x] = %#x" % (cell, klass))
        dump_fields(klass_info(klass))
    elif m == "cls":
        klass = absaddr(int(sys.argv[2], 0))
        n = int(sys.argv[3], 0) if len(sys.argv) > 3 else 48
        dump_fields(klass_info(klass), n)
    else:
        print(__doc__)


main()
