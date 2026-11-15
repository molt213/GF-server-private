"""只读探针 2：精确读客户端 listExploreMall 的 356 个 ExploreMall 行。

- 校验 dict 条目 key 与行对象自身 id(+0x14) 是否一致；
- 打一行的对象头 hex，确认字段偏移；
- cost 是 Il2CppString：字符数据在对象 +0x10（长度 +0x08）。
用法: python r3_mall_rows.py [n]
"""
import collections
import os
import struct
import subprocess
import sys

ADB = r"E:\Program Files\Netease\MuMu\nx_main\adb.exe"
SERIAL = os.environ.get("GF_SERIAL", "127.0.0.1:16384")
PID = os.environ.get("GF_PID", "11364")
BASE = 0x400023a00000
DEV_TMP = "/data/local/tmp/r3_page.bin"
LOC_PAGE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_r3_page.bin")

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
        if not b:
            out += b"\x00" * min(0x1000 - off, n - len(out))
            continue
        want = min(0x1000 - off, n - len(out))
        out += b[off:off + want]
    return bytes(out)


def u64(a):
    return struct.unpack_from("<Q", read(a, 8), 0)[0]


def i32(a):
    return struct.unpack_from("<i", read(a, 4), 0)[0]


def i32o(b, o):
    return struct.unpack_from("<i", b, o)[0]


def u64o(b, o):
    return struct.unpack_from("<Q", b, o)[0]


def cstr(a, n=64):
    b = read(a, n)
    z = b.find(b"\x00")
    return b[:z if z >= 0 else n].decode("utf-8", "replace")


def ilstr(p, n=48):
    """Il2CppString：+0x08 长度，+0x10 字符数据。"""
    if not p:
        return "<null>"
    ln = i32(p + 0x08)
    if ln < 0 or ln > n:
        ln = n
    return read(p + 0x10, ln * 2 + 2).decode("utf-16-le", "replace").rstrip("\x00")


def deref(a):
    return u64(a) if a else 0


def kname(obj):
    k = deref(obj)
    np_ = deref(k + 0x10) if k else 0
    return cstr(np_, 48) if np_ else "?"


def main():
    n = int(sys.argv[1], 0) if len(sys.argv) > 1 else 12
    klass = deref(deref(BASE + 0x7abc918))
    sf = deref(klass + 0xB8)
    dic = deref(deref(sf + 0x988) + 0x18)
    e = deref(dic + 0x18)
    emax = i32(e + 0x18)
    cnt = i32(dic + 0x20)
    print("listExploreMall dict=%#x count=%d entries.max=%d" % (dic, cnt, emax))
    data = e + 0x20
    rows, zeros = [], 0
    for i in range(min(emax, 4096)):
        b = read(data + i * 0x18, 0x18)
        h = i32o(b, 0)
        if h == 0:
            continue
        key = i32o(b, 8)
        val = u64o(b, 0x10)
        if not val:
            zeros += 1
            continue
        head = read(val, 0x90)
        rows.append((key, val, head, h))
    print("live=%d nullval=%d" % (len(rows), zeros))
    if rows:
        b = rows[0][2]
        print("row0 obj=%#x klass=%s" % (rows[0][1], kname(rows[0][1])))
        print("head:", " ".join("%02x" % x for x in b[:0x90]))
        print("id@0x14=%d type@0x18=%d prize@0x1c=%d costp@0x20=%#x quota@0x28=%d "
              "cc@0x2c=%d num@0x58=%d n_time@0x5c=%d pkg@0x70=%#x coin@0x78=%#x"
              % (i32o(b, 0x14), i32o(b, 0x18), i32o(b, 0x1c), u64o(b, 0x20),
                 i32o(b, 0x28), i32o(b, 0x2C), i32o(b, 0x58), i32o(b, 0x5C),
                 u64o(b, 0x70), u64o(b, 0x78)))
        print("cost str =", repr(ilstr(u64o(b, 0x20))))
    same = sum(1 for k, v, b, h in rows if k == i32o(b, 0x14))
    print("key==row.id 的行数: %d / %d" % (same, len(rows)))
    types = collections.Counter(i32o(b, 0x18) for k, v, b, h in rows)
    print("type 分布:", dict(sorted(types.items())))
    ids = sorted(i32o(b, 0x14) for k, v, b, h in rows)
    print("row.id 范围:", ids[0] if ids else None, "..", ids[-1] if ids else None,
          " 唯一数:", len(set(ids)))
    print("pkgs 非空:", sum(1 for k, v, b, h in rows if u64o(b, 0x70)),
          " coinDic 非空:", sum(1 for k, v, b, h in rows if u64o(b, 0x78)))
    for k, v, b, h in rows[:n]:
        print("  key=%d id=%d type=%d prize=%d cost=%r quota=%d cc=%d num=%d nt=%d"
              % (k, i32o(b, 0x14), i32o(b, 0x18), i32o(b, 0x1C),
                 ilstr(u64o(b, 0x20)), i32o(b, 0x28), i32o(b, 0x2C),
                 i32o(b, 0x58), i32o(b, 0x5C)))
    idset2 = sorted(i32o(b, 0x14) for k, v, b, h in rows if i32o(b, 0x18) == 2)
    print("type==2 的 id:", idset2)


main()
