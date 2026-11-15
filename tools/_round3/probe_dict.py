"""侦察脚本(只读)：解 PlayerChessData::get_gunInfo 用的 GameData 静态表，枚举枪 id 键。

链（dis_one 140873 PlayerChessData::get_gunInfo 反汇编）：
  slot = [VA 0x7abc918]          -> 指向 klass 槽
  klass = [slot]
  static_fields = [klass + 0xb8]
  tbl  = [static_fields + 0x1a0]     -> tBaseDatas<GunInfo>  (clsfields: mDatas,mDicDatas,type,inited)
  list = [tbl + 0x10]                -> List<GunInfo>
  dic  = [tbl + 0x18]                -> Dictionary<int,GunInfo>
Dictionary: +0x10 buckets, +0x18 entries, +0x20 count, +0x24 version, +0x28 freeList
Il2CppArray: +0x18 max_length, 数据 +0x20
Entry: +0x00 hashCode, +0x04 next, +0x08 key(i64), +0x10 value(ptr)

用法: python probe_dict.py [slot_va] [--dict 0xADDR]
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

_cache = {}


def page(pg):
    if pg not in _cache:
        r = subprocess.run([ADB, "-s", SERIAL, "exec-out",
                            "dd", "if=/proc/%s/mem" % PID, "bs=4096",
                            "skip=%d" % pg, "count=1"], capture_output=True)
        _cache[pg] = r.stdout[:4096]
    return _cache[pg]


def read(addr, n):
    out = b""
    while len(out) < n:
        a = addr + len(out)
        b = page(a >> 12)
        off = a & 0xFFF
        chunk = b[off:off + (n - len(out))] if b else b""
        if not chunk:
            out += b"\x00" * min(4096 - off, n - len(out))
            continue
        out += chunk
    return out


def u64(a):
    return struct.unpack("<Q", read(a, 8))[0]


def i32(a):
    return struct.unpack("<i", read(a, 4))[0]


def cstr(a, n=64):
    b = read(a, n)
    z = b.find(b"\x00")
    return b[:z if z >= 0 else n].decode("utf-8", "replace")


def klass_name(obj):
    if not obj:
        return "<null>"
    k = u64(obj)
    nm = u64(k + 0x10) if k else 0
    return cstr(nm) if nm else "<no-name@%#x>" % k


def enumerate_dict(dic, stride=0x18, key_off=0x8, val_off=0x10, limit=4000):
    entries = u64(dic + 0x18)
    count = i32(dic + 0x20)
    emax = i32(entries + 0x18)
    data = entries + 0x20
    out = []
    for i in range(min(emax, limit)):
        b = read(data + i * stride, stride)
        h, nxt = struct.unpack_from("<ii", b, 0)
        if h == 0:
            continue
        key = struct.unpack_from("<q", b, key_off)[0]
        val = struct.unpack_from("<Q", b, val_off)[0]
        out.append((key, val, h))
    return count, emax, out


def main():
    slot_va = 0x7abc918
    if len(sys.argv) > 1 and not sys.argv[1].startswith("--"):
        slot_va = int(sys.argv[1], 0)
    if "--dict" in sys.argv:
        dic = int(sys.argv[sys.argv.index("--dict") + 1], 0)
    else:
        slot = BASE + slot_va
        p = u64(slot)
        klass = u64(p)
        sf = u64(klass + 0xb8)
        tbl = u64(sf + 0x1a0)
        lst = u64(tbl + 0x10)
        dic = u64(tbl + 0x18)
        print("slot[%#x]=%#x klass=%#x name=%r" % (slot, p, klass, klass_name(klass)))
        print("static_fields=%#x tbl=%#x klass=%r" % (sf, tbl, klass_name(tbl)))
        print("mDatas=%#x klass=%r" % (lst, klass_name(lst)))
        print("mDicDatas=%#x klass=%r" % (dic, klass_name(dic)))
    count, emax, items = enumerate_dict(dic)
    print("dict count=%d entries max_length=%d live=%d" % (count, emax, len(items)))
    if items:
        vk = klass_name(items[0][1])
        print("value klass sample = %r" % vk)
        kb = read(items[0][1], 0x60)
        print("first value obj head:", " ".join("%02x" % x for x in kb[:0x20]))
    keys = sorted(k for k, v, h in items)
    print("key range %s .. %s" % (keys[0] if keys else None, keys[-1] if keys else None))
    print("has 1..8 :", {i: (i in keys) for i in range(1, 9)})
    print("has 16..23:", {i: (i in keys) for i in range(16, 24)})
    print("has 34..41:", {i: (i in keys) for i in range(34, 42)})
    print("has 54..62:", {i: (i in keys) for i in range(54, 63)})
    print("has 75..84:", {i: (i in keys) for i in range(75, 85)})
    print("has 151..158:", {i: (i in keys) for i in range(151, 159)})
    l1 = r"D:\claude\gf\gfserver\server\content\player\l1.json"
    if os.path.exists(l1):
        d = json.load(open(l1, encoding="utf-8"))
        held = sorted({int(r["gun_id"]) for r in d.get("gun_with_user_info", [])})
        miss = [g for g in held if g not in keys]
        print("player held guns=%d, missing from client gun dict=%d %s"
              % (len(held), len(miss), miss[:20]))
        print("held sample:", held[:20])


main()
