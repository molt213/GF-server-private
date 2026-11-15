"""只读探针 4：枚举客户端 GameData.listPrize 的键（奖池表），核对 5055 表 356 个
prize_id 是否都在客户端奖池里（缺 → ExploreMall::Init 的 package 为 null → 卡片 NRE）。
顺带打一条奖池行的 klass 与头部 hex。
用法: python r3_listprize.py
"""
import json
import os
import struct
import subprocess

ADB = r"E:\Program Files\Netease\MuMu\nx_main\adb.exe"
SERIAL = os.environ.get("GF_SERIAL", "127.0.0.1:16384")
PID = os.environ.get("GF_PID", "11364")
BASE = 0x400023a00000
DEV_TMP = "/data/local/tmp/r3_page.bin"
LOC_PAGE = r"D:\claude\gf\gfserver\tools\_round3\_r3_page.bin"
T5055 = r"D:\claude\gf\gfport\port\out\stc\tables2\5055.json"

_C = {}


def page(pg):
    if pg not in _C:
        subprocess.run([ADB, "-s", SERIAL, "shell", "dd",
                        "if=/proc/%s/mem" % PID, "of=%s" % DEV_TMP,
                        "bs=4096", "skip=%d" % pg, "count=1"],
                       capture_output=True)
        subprocess.run([ADB, "-s", SERIAL, "pull", DEV_TMP, LOC_PAGE],
                       capture_output=True)
        with open(LOC_PAGE, "rb") as f:
            _C[pg] = f.read()
    return _C[pg]


def read(a, n):
    out = bytearray()
    while len(out) < n:
        cur = a + len(out)
        pg, off = cur >> 12, cur & 0xFFF
        b = page(pg)
        want = min(0x1000 - off, n - len(out))
        if not b:
            out += b"\x00" * want
            continue
        out += b[off:off + want]
    return bytes(out)


def u64(a):
    return struct.unpack_from("<Q", read(a, 8), 0)[0]


def i32(a):
    return struct.unpack_from("<i", read(a, 4), 0)[0]


def u64o(b, o):
    return struct.unpack_from("<Q", b, o)[0]


def i32o(b, o):
    return struct.unpack_from("<i", b, o)[0]


def cstr(a, n=64):
    b = read(a, n)
    z = b.find(b"\x00")
    return b[:z if z >= 0 else n].decode("utf-8", "replace")


def deref(a):
    return u64(a) if a else 0


def kname(obj):
    k = deref(obj)
    np_ = deref(k + 0x10) if k else 0
    return cstr(np_, 48) if np_ else "?"


def main():
    klass = deref(deref(BASE + 0x7abc918))
    sf = deref(klass + 0xB8)
    dic = deref(deref(sf + 0x540) + 0x18)
    e = deref(dic + 0x18)
    emax = i32(e + 0x18)
    data = e + 0x20
    keys = set()
    vals = {}
    for i in range(min(emax, 20000)):
        b = read(data + i * 0x18, 0x18)
        h = i32o(b, 0)
        if h == 0 or h == -1:
            continue
        k = i32o(b, 8)
        keys.add(k)
        if len(vals) < 3:
            vals[k] = u64o(b, 0x10)
    print("listPrize count(field)=%d live keys=%d max=%d"
          % (i32(dic + 0x20), len(keys), emax))
    t = json.load(open(T5055, encoding="utf-8"))["rows"]
    want = {r[2] for r in t}
    miss = sorted(want - keys)
    print("5055 prize_ids=%d, missing from client listPrize=%d %s"
          % (len(want), len(miss), miss[:20]))
    for k, v in list(vals.items())[:2]:
        print("prize %s obj=%#x klass=%s" % (k, v, kname(v)))
        if v:
            print("   head:", " ".join("%02x" % x for x in read(v, 0x70)))


main()
