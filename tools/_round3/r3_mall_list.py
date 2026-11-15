"""只读探针：读运行中客户端 GameData 的 listItemInfo/listPrize/listExploreMall，
枚举 listExploreMall 的每个 ExploreMall 行（id/type/prize_id/cost/num/n_time/
package/coinDic），用于确定「响应必须覆盖哪些 id」以及行的可显示性。

布局（侦察结论 + camp_rd.py 的读法）：
  slot = [VA 0x7abc918] ; klass = [slot] ; sf = [klass+0xb8]
  listItemInfo   = [sf+0x000]   (Dictionary<int, CmdItem>)
  listPrize      = [sf+0x540]   (Dictionary<int, CmdPrize>)
  listExploreMall= [sf+0x988]   (Dictionary<int, ExploreMall>)
Dictionary: +0x10 buckets, +0x18 entries, +0x20 count ; Entry stride 0x18,
  hashCode@+0x00, next@+0x04, key(int32)@+0x08, value(ptr)@+0x10
ExploreMall: 基类 id@0x14 type@0x18 prize_id@0x1c cost@0x20 quota@0x28
  clear_cycle@0x2c ; 自身 num@0x58 n_time@0x5c ... package@0x70 coinDic@0x78
本脚本用 bass 平台读页缓存（低内存），只读不写。
用法: python r3_mall_list.py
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


def main():
    slot = BASE + 0x7abc918
    klass = deref(deref(slot))      # klass=[[VA]]（见 probe_dict.py 读法）
    sf = deref(klass + 0xB8)
    print("klass=%#x static_fields=%#x" % (klass, sf))
    item_d = deref(sf + 0x000)
    prize_d = deref(sf + 0x540)
    mall_d = deref(sf + 0x988)
    for nm, d in (("listItemInfo", item_d), ("listPrize", prize_d),
                  ("listExploreMall", mall_d)):
        print("%s dict=%#x count=%d" % (nm, d, i32(d + 0x20) if d else -1))

    if not mall_d:
        print("listExploreMall 为空/null —— 显示集无法用它确定")
        return
    entries = deref(mall_d + 0x18)
    emax = i32(entries + 0x18)
    cnt = i32(mall_d + 0x20)
    data = entries + 0x20
    rows = []
    for i in range(min(emax, 8192)):
        b = read(data + i * 0x18, 0x18)
        h, nxt, key = struct.unpack_from("<iiq", b, 0)
        if h == 0:
            continue
        val = struct.unpack_from("<Q", b, 0x10)[0]
        if not val:
            continue
        head = read(val + 0x14, 0x70)
        (rid,) = struct.unpack_from("<i", head, 0x14 - 0x14)
        rtype = struct.unpack_from("<i", head, 0x18 - 0x14)[0]
        prize = struct.unpack_from("<i", head, 0x1C - 0x14)[0]
        costp = struct.unpack_from("<Q", head, 0x20 - 0x14)[0]
        quota = struct.unpack_from("<i", head, 0x28 - 0x14)[0]
        cc = struct.unpack_from("<i", head, 0x2C - 0x14)[0]
        num = struct.unpack_from("<i", head, 0x58 - 0x14)[0]
        ntime = struct.unpack_from("<i", head, 0x5C - 0x14)[0]
        pkg = struct.unpack_from("<Q", head, 0x70 - 0x14)[0]
        coin = struct.unpack_from("<Q", head, 0x78 - 0x14)[0]
        cost = cstr(costp, 48) if costp else ""
        rows.append((key, rid, rtype, prize, cost, quota, cc, num, ntime, pkg, coin))

    print("entries max=%d live=%d" % (emax, len(rows)))
    print("key==id 一致:", all(k == r for k, r, *_ in rows))
    types = {}
    for r in rows:
        types[r[2]] = types.get(r[2], 0) + 1
    print("type 分布:", dict(sorted(types.items())))
    print("package==null 行数:", sum(1 for r in rows if not r[9]))
    print("coinDic==null 行数:", sum(1 for r in rows if not r[10]))
    show = [r for r in rows if r[2] == 2]
    print("type==2 行数:", len(show))
    print(" 先 40 行 (id,type,prize,cost,quota,cc,num,n_time,pkg?,coin?):")
    for r in show[:40]:
        print("  ", r[0], r[2], r[3], repr(r[4]), r[5], r[6], r[7], r[8],
              bool(r[9]), bool(r[10]))
    ids = sorted(r[0] for r in show)
    print("type==2 id 范围:", ids[0] if ids else None, "..", ids[-1] if ids else None)
    print("全部 id:", ids)


main()
