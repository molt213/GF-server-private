"""侦察脚本(只读)：读 FlightChessData.chessDatas（tBaseDatas<PlayerChessData>）里
每个 PlayerChessData 的字段，看客户端实际收到了什么。

链：slot[0x7a93aa0] -> klass FlightChessData -> +0xb8 statics -> +0x28 tBaseDatas
    -> +0x10 List<PlayerChessData> -> +0x10 array / +0x18 size -> data@+0x20
PlayerChessData 字段（见 PlayerChessData..ctor VA 0x37903b4）：
    +0x10 gunId, +0x14 gunImage, +0x18 skin, +0x1c uid, +0x20 gunType
"""
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from probe_dict import u64, i32, cstr, klass_name, BASE  # noqa: E402


def main():
    slot = BASE + 0x7a93aa0
    p = u64(slot)
    klass = u64(p)
    sf = u64(klass + 0xb8)
    tbl = u64(sf + 0x28)
    print("FlightChessData klass=%#x statics=%#x chessDatas(tBaseDatas)=%#x klass=%r"
          % (klass, sf, tbl, klass_name(tbl)))
    if not tbl:
        print("!! chessDatas is NULL")
        return
    lst = u64(tbl + 0x10)
    arr = u64(lst + 0x10)
    n = i32(lst + 0x18)
    print("List=%#x array=%#x size=%d" % (lst, arr, n))
    if not arr:
        return
    data = arr + 0x20
    for i in range(max(0, min(n, 40))):
        obj = u64(data + i * 8)
        if not obj:
            print("  [%d] null" % i)
            continue
        b = None
        vals = []
        for off in (0x10, 0x14, 0x18, 0x1c, 0x20):
            v = struct.unpack("<i", __import__("probe_dict").read(obj + off, 4))[0]
            vals.append(v)
        print("  [%d] %#x klass=%-18r gunId=%d gunImage=%d skin=%d uid=%d gunType=%d"
              % (i, obj, klass_name(obj), vals[0], vals[1], vals[2], vals[3], vals[4]))


main()
