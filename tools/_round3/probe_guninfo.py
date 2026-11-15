"""侦察脚本(只读)：读 GameData 枪表里某个 gun id 的 GunInfo 对象，扫出其中的
Il2CppString 字段（看 code/name 等），并判定字典里是否有 key=0。

用法: python probe_guninfo.py 7 1 0
"""
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import probe_dict as P  # noqa: E402


def il2cpp_str(obj):
    b = P.read(obj, 0x18)
    if len(b) < 0x18:
        return None
    k = struct.unpack_from("<Q", b, 0)[0]
    kn = P.u64(k + 0x10) if k else 0
    if (P.cstr(kn) if kn else "") != "String":
        return None
    ln = struct.unpack_from("<i", b, 0x10)[0]
    if not (0 <= ln <= 120):
        return None
    raw = P.read(obj + 0x14, 2 * ln)
    return raw.decode("utf-16-le", "replace")


def main():
    # 链同 probe_dict：GameData 静态 +0x1a0 = tBaseDatas<GunInfo> -> +0x18 字典
    slot = P.BASE + 0x7abc918
    klass = P.u64(P.u64(slot))
    sf = P.u64(klass + 0xb8)
    tbl = P.u64(sf + 0x1a0)
    dic = P.u64(tbl + 0x18)
    count, emax, items = P.enumerate_dict(dic)
    bykey = {}
    for k, v, h in items:
        bykey.setdefault(k, v)
    print("gun dict count=%d live=%d" % (count, len(items)))
    for want in sys.argv[1:] or ["7"]:
        key = int(want)
        if key not in bykey:
            print("key %d -> MISSING (dict lookup returns null)" % key)
            continue
        obj = bykey[key]
        print("key %d -> GunInfo %#x klass=%r" % (key, obj, P.klass_name(obj)))
        for off in range(0x10, 0x120, 8):
            v = P.u64(obj + off)
            if 0x4000000000 < v < 0x8000000000:
                s = il2cpp_str(v)
                if s:
                    print("     +%#04x str=%r" % (off, s))
                else:
                    print("     +%#04x ptr=%#x klass=%r" % (off, v, P.klass_name(v)))


main()
