"""读客户端内存里的 System.String 对象（klass* + monitor + length + UTF-16 chars）。

用法: python rtstr.py <obj_addr_hex> [--raw <addr>]
  <obj_addr>  .NET String 对象地址（>0x1000000000 视为绝对地址）
  --raw      从该绝对地址按 char*（UTF-8/NUL 结尾）打印

低内存：每次只 dd 一页。
"""
import os
import struct
import subprocess
import sys

ADB = r"E:\Program Files\Netease\MuMu\nx_main\adb.exe"
SERIAL = os.environ.get("GF_SERIAL", "127.0.0.1:16384")
PID = os.environ.get("GF_PID", "")
PKG = "com.sunborn.girlsfrontline.cn"


def device(args):
    return subprocess.run([ADB, "-s", SERIAL] + list(args),
                          capture_output=True, shell=False, check=False)


def cur_pid():
    if PID:
        return PID
    r = device(["exec-out", "pidof", PKG])
    return r.stdout.decode().strip().split("\n")[0].strip()


def read(addr, n):
    pg = addr >> 12
    off = addr & 0xFFF
    r = device(["exec-out", "dd", "if=/proc/%s/mem" % cur_pid(), "bs=4096",
                "skip=%d" % pg, "count=1"])
    data = r.stdout
    if len(data) < off + n:
        raise SystemExit("short read at %#x (got %d, stderr=%r)"
                         % (addr, len(data), r.stderr[-120:]))
    return data[off:off + n]


args = [a for a in sys.argv[1:] if not a.startswith("--")]
addr = int(args[0], 0)
if "--raw" in sys.argv:
    b = read(addr, 256)
    z = b.find(b"\x00")
    print(repr(b[:z if z >= 0 else 256].decode("utf-8", "replace")))
else:
    hdr = read(addr, 0x18)
    kls = struct.unpack_from("<Q", hdr, 0)[0]
    ln = struct.unpack_from("<i", hdr, 0x10)[0]
    nbytes = min(ln * 2, 512)
    body = read(addr + 0x14, nbytes)
    txt = body[:ln * 2].decode("utf-16-le", "replace")
    print("obj=%#x klass=%#x len=%d text=%r" % (addr, kls, ln, txt))
