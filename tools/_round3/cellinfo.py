"""侦察脚本(只读)：把 adrp 目标页+偏移 解析成运行时地址并打印其内容。

两种地址模型都试：
  A = BASE + cell                      (vaddr 空间)
  B = 0x40002ad14000 + (cell-0x7304000) (ph1 以文件偏移映射)
值若是 Il2CppString（klass 名 System.String）则打印字符；若是 Il2CppClass* 则打印类名。

用法: python cellinfo.py 0x7b42db0 [...]
"""
import os
import struct
import subprocess
import sys

ADB = r"E:\Program Files\Netease\MuMu\nx_main\adb.exe"
SERIAL = os.environ.get("GF_SERIAL", "127.0.0.1:16384")
PID = os.environ.get("GF_PID", "11364")
BASE = 0x400023a00000
RW_RT = 0x40002ad14000      # ph1 运行时起点
RW_FOFF = 0x7304000        # ph1 文件偏移起点

_c = {}


def page(pg):
    if pg not in _c:
        r = subprocess.run([ADB, "-s", SERIAL, "exec-out",
                            "dd", "if=/proc/%s/mem" % PID, "bs=4096",
                            "skip=%d" % pg, "count=1"], capture_output=True)
        _c[pg] = r.stdout
    return _c[pg]


def read(a, n):
    out = b""
    while len(out) < n:
        cur = a + len(out)
        b = page(cur >> 12)
        off = cur & 0xFFF
        chunk = b[off:off + (n - len(out))] if b else b""
        if not chunk:
            out += b"\x00" * min(4096 - off, n - len(out))
            continue
        out += chunk
    return out


def u64(a):
    return struct.unpack("<Q", read(a, 8))[0]


def u32(a):
    return struct.unpack("<I", read(a, 4))[0]


def cstr(a, n=64):
    b = read(a, n)
    z = b.find(b"\x00")
    return b[:z if z >= 0 else n].decode("utf-8", "replace")


def il2cpp_str(obj):
    b = read(obj, 0x18)
    if len(b) < 0x18:
        return None
    k = struct.unpack_from("<Q", b, 0)[0]
    kn = u64(k + 0x10) if k else 0
    kname = cstr(kn) if kn else "?"
    ln = struct.unpack_from("<i", b, 0x10)[0]
    if kname != "String" or not (0 <= ln <= 200):
        return None
    raw = read(obj + 0x14, 2 * ln)
    return raw.decode("utf-16-le", "replace")


def klass_name(obj):
    if not obj:
        return "<null>"
    k = u64(obj)
    nm = u64(k + 0x10) if k else 0
    return cstr(nm) if nm else "<no-name@%#x>" % k


def main():
    for cell in sys.argv[1:]:
        c = int(cell, 0)
        for tag, addr in (("A base+vaddr", BASE + c),
                          ("B ph1-off", RW_RT + (c - RW_FOFF) if c >= RW_FOFF else None)):
            if addr is None:
                continue
            v = u64(addr)
            print("cell %#x  %-12s rt=%#x  [rt]=%#x" % (c, tag, addr, v))
            if v:
                s = il2cpp_str(v)
                if s is not None:
                    print("      -> Il2CppString %r" % s)
                else:
                    print("      -> obj klass=%r" % klass_name(v))


main()
