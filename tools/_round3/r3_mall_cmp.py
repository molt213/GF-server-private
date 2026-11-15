"""只读探针 3：读客户端 listExploreMall 的全部行，与 gfport tables2/5055.json 逐行比对，
确定 5055 的列 → ExploreMall 字段映射（不写任何文件，只打印）。
用法: python r3_mall_cmp.py [n]
"""
import json
import os
import struct
import subprocess
import sys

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


def ilstr(p, n=64):
    if not p:
        return ""
    ln = i32(p + 0x08)
    if ln < 0 or ln > n:
        ln = n
    return read(p + 0x10, ln * 2 + 2).decode("utf-16-le", "replace").rstrip("\x00")


def deref(a):
    return u64(a) if a else 0


def main():
    n = int(sys.argv[1], 0) if len(sys.argv) > 1 else 8
    klass = deref(deref(BASE + 0x7abc918))
    sf = deref(klass + 0xB8)
    dic = deref(deref(sf + 0x988) + 0x18)
    e = deref(dic + 0x18)
    emax = i32(e + 0x18)
    data = e + 0x20
    live = {}
    for i in range(min(emax, 4096)):
        b = read(data + i * 0x18, 0x18)
        h = i32o(b, 0)
        if h == 0 or h == -1:
            continue
        val = u64o(b, 0x10)
        if not val:
            continue
        head = read(val, 0xC0)
        rid = i32o(head, 0x14)
        live[rid] = {
            "type": i32o(head, 0x18), "prize_id": i32o(head, 0x1C),
            "cost": ilstr(u64o(head, 0x20)), "quota": i32o(head, 0x28),
            "cc": i32o(head, 0x2C), "f30": i32o(head, 0x30),
            "f34": i32o(head, 0x34), "f38": i32o(head, 0x38),
            "f40": i32o(head, 0x40), "f48": i32o(head, 0x48),
            "f50": i32o(head, 0x50), "num": i32o(head, 0x58),
            "n_time": i32o(head, 0x5C), "d_start": i32o(head, 0x60),
            "d_end": i32o(head, 0x64), "pkg": u64o(head, 0x70),
            "coin": u64o(head, 0x78),
        }
    print("live rows:", len(live))
    tbl = {r[0]: r for r in json.load(open(T5055, encoding="utf-8"))["rows"]}
    print("table rows:", len(tbl))
    print("table ids not live:", sorted(set(tbl) - set(live)))
    print("live ids not in table:", sorted(set(live) - set(tbl)))
    # 逐列判定：对每列测试「live 字段全体相等」
    cand = ("type", "prize_id", "cost", "quota", "cc", "f30", "f34", "f38",
            "f40", "f48", "f50")
    for ci in range(14):
        for f in cand:
            ok = 0
            tot = 0
            for rid, L in live.items():
                r = tbl.get(rid)
                if not r:
                    continue
                tot += 1
                v = r[ci]
                if L[f] == v:
                    ok += 1
            if tot and ok == tot:
                print("  col[%d] == %s  (%d rows)" % (ci, f, tot))
    print("--- 样例 (live vs 5055 row):")
    for rid in sorted(live)[:n]:
        print("  id=%-4d live=%s" % (rid, json.dumps(live[rid], ensure_ascii=False)))
        print("           tbl =%s" % (json.dumps(tbl[rid], ensure_ascii=False)))
    print("--- type2 行(表里有、客户端已剔除):")
    for rid in sorted(set(tbl) - set(live)):
        print("   ", tbl[rid])


main()
