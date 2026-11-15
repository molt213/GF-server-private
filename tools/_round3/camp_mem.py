"""读客户端进程内存的小工具（低内存：按页 dd，走 adb exec-out）。

用法:
  python camp_mem.py q <addr> [ +off ]...        # 逐级解引用（入参是 libil2cpp 文件 VA，
                                                 #  >0x1000000000 视为堆绝对地址）
  python camp_mem.py d <addr> <n_words_u64>      # 打 u64 字
  python camp_mem.py f <class_cell_VA>           # 读 [cell]=Il2CppClass，列 fields[] 的
                                                 #  name/offset（FieldInfo 0x20/条）
"""
import os
import struct
import subprocess
import sys

ADB = r"E:\Program Files\Netease\MuMu\nx_main\adb.exe"
SERIAL = os.environ.get("GF_SERIAL", "127.0.0.1:16384")
PID = os.environ.get("GF_PID", "11364")
BASE = 0x400023a00000


def read_mem(addr, n):
    out = bytearray()
    cur = addr
    left = n
    while left > 0:
        pg = cur >> 12
        off = cur & 0xFFF
        want = min(0x1000 - off, left)
        r = subprocess.run([ADB, "-s", SERIAL, "exec-out", "dd",
                            "if=/proc/%s/mem" % PID, "bs=4096",
                            "skip=%d" % pg, "count=1"], capture_output=True)
        if len(r.stdout) < off + want:
            raise SystemExit("short read @%#x got %d" % (cur, len(r.stdout)))
        out += r.stdout[off:off + want]
        cur += want
        left -= want
    return bytes(out)


def u64(addr):
    return struct.unpack_from("<Q", read_mem(addr, 8), 0)[0]


def cstr(addr, n=64):
    b = read_mem(addr, n)
    z = b.find(b"\x00")
    return b[:z if z >= 0 else n].decode("utf-8", "replace")


def main():
    mode = sys.argv[1]
    if mode == "q":
        args = sys.argv[2:]
        a = int(args[0], 0)
        a = a if a > 0x1000000000 else BASE + a
        v = u64(a)
        print("[%#x] = %#x" % (a, v))
        for tok in args[1:]:
            nxt = v + int(tok, 0)
            v = u64(nxt)
            print("  [%#x + %s] = %#x" % (nxt - int(tok, 0), tok, v))
    elif mode == "d":
        a = int(sys.argv[2], 0)
        a = a if a > 0x1000000000 else BASE + a
        n = int(sys.argv[3], 0)
        b = read_mem(a, n * 8)
        for k in range(n):
            print("  +%#05x  %#018x" % (k * 8, struct.unpack_from("<Q", b, k * 8)[0]))
    elif mode == "f":
        a = int(sys.argv[2], 0)
        a = a if a > 0x1000000000 else BASE + a
        klass = u64(a)
        print("klass = %#x" % klass)
        name_p = u64(klass + 0x10)
        print("name  = %s" % cstr(name_p))
        nfields = struct.unpack_from("<H", read_mem(klass + 0xA8, 2), 0)[0] \
            if False else None
        fields = u64(klass + 0x80)
        print("fields ptr = %#x" % fields)
        raw = read_mem(fields, 0x20 * 64)
        for k in range(64):
            fn, ft, fp, foff, ftok = struct.unpack_from("<QQQiI", raw, k * 0x20)
            if not fn:
                break
            print("  [%2d] off=%#06x  %s" % (k, foff & 0xFFFFFFFF, cstr(fn)))
    else:
        print(__doc__)


main()
