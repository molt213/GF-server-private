"""只读探针：先校验 GameData 静态表容器的读法（直接 Dictionary 还是 tBaseDatas 包装），
再枚举 listExploreMall（客户端黑市行集合）确定「响应必须覆盖哪些 id」。

读法（本轮实测）：
  slot=VA 0x7abc918 ; klass=[[slot]] ; static=[klass+0xb8]
  静态字段偏移见 cls 输出：listItemInfo+0x0 listPrize+0x540 listExploreMall+0x988
  tBaseDatas<T> 包装：+0x10 List<T>, +0x18 Dictionary<int,T>, +0x20 type, +0x24 inited
Dictionary: +0x10 buckets, +0x18 entries, +0x20 count ; 条目 stride 0x18，key(i32)@+8, value@+0x10
用法: python r3_probe_tables.py [nrows]
"""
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


def dump(dic, label):
    print("  %s obj=%#x klass=%s count(+0x20)=%d"
          % (label, dic, kname(dic), i32(dic + 0x20)))
    e = deref(dic + 0x18)
    print("     entries=%#x entries.max(+0x18)=%d buckets=%#x"
          % (e, i32(e + 0x18) if e else -1, deref(dic + 0x10)))


def entries_of(dic, stride=0x18, key_i32=True):
    e = deref(dic + 0x18)
    emax = i32(e + 0x18)
    data = e + 0x20
    out = []
    for i in range(min(emax, 9000)):
        b = read(data + i * stride, stride)
        h, nxt = struct.unpack_from("<ii", b, 0)
        if h == 0:
            continue
        key = struct.unpack_from("<i" if key_i32 else "<q", b, 8)[0]
        out.append((key, struct.unpack_from("<Q", b, 0x10)[0]))
    return i32(dic + 0x20), emax, out


def main():
    nrows = int(sys.argv[1], 0) if len(sys.argv) > 1 else 200
    klass = deref(deref(BASE + 0x7abc918))
    sf = deref(klass + 0xB8)
    print("GameData klass=%#x static=%#x" % (klass, sf))
    for nm, off in (("listItemInfo", 0x0), ("listPrize", 0x540),
                    ("listExploreMall", 0x988)):
        obj = deref(sf + off)
        print("[%s] static cell=%#x obj=%#x" % (nm, sf + off, obj))
        dump(obj, "as-dict")
        inner = deref(obj + 0x18)
        if inner:
            dump(inner, "inner(+0x18)")

    # 取 listExploreMall 的内层 Dictionary 并枚举
    outer = deref(sf + 0x988)
    for cand in (outer, deref(outer + 0x18)):
        cnt, emax, ents = entries_of(cand)
        if cnt:
            print("cand=%#x count=%d emax=%d live=%d" % (cand, cnt, emax, len(ents)))
            if len(ents) > 5000:
                continue
            ids = sorted(k for k, v in ents)
            print("  ids(%d): %s" % (len(ids), ids))
            bad = [v for k, v in ents if not v]
            print("  null 值条目:", len(bad))
            for k, v in ents[:nrows]:
                if not v:
                    continue
                h = read(v + 0x14, 0x70)
                t = struct.unpack_from("<i", h, 0x18 - 0x14)[0]
                prize = struct.unpack_from("<i", h, 0x1C - 0x14)[0]
                costp = struct.unpack_from("<Q", h, 0x20 - 0x14)[0]
                quota = struct.unpack_from("<i", h, 0x28 - 0x14)[0]
                cc = struct.unpack_from("<i", h, 0x2C - 0x14)[0]
                num = struct.unpack_from("<i", h, 0x58 - 0x14)[0]
                nt = struct.unpack_from("<i", h, 0x5C - 0x14)[0]
                pkg = struct.unpack_from("<Q", h, 0x70 - 0x14)[0]
                coin = struct.unpack_from("<Q", h, 0x78 - 0x14)[0]
                cost = cstr(costp, 40) if costp else ""
                print("   id=%d klass=%s type=%d prize=%d cost=%r quota=%d cc=%d "
                      "num=%d n_time=%d pkg=%s coin=%s"
                      % (k, kname(v), t, prize, cost, quota, cc, num, nt,
                         "Y" if pkg else "null", "Y" if coin else "null"))
            break


main()
