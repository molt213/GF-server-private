"""把 metadata 用法槽里的 <kind1#N>（类型）解析成类名。

用法: python resolve_kind1.py 83672 22579 ...

types 表（Il2CppMetadataRegistration）VA 0x7479040，139739 项，每项 8 字节
指针；Il2CppType 记录：data(8B) + 位域(4B)，type enum 在 bit16..23。
kind1 = IL2CPP_TYPE_CLASS/VALUETYPE -> data 是 typeDefinitionIndex。
"""
import struct
import sys

sys.path.insert(0, r"D:\claude\gf\gfport\port\meta")
from gfmeta import Meta  # noqa: E402

SO = r"D:\claude\gf\gfport\port\out\arm64-v8a_libil2cpp.so"
TYPES_VA = 0x7479040
TYPES_N = 139739

raw = open(SO, "rb").read()
e_phoff, = struct.unpack_from("<Q", raw, 0x20)
e_phentsize, e_phnum = struct.unpack_from("<HH", raw, 0x36)
SEG = []
for i in range(e_phnum):
    o = e_phoff + i * e_phentsize
    t, fl = struct.unpack_from("<II", raw, o)
    po, pv, pf, fsz, msz, al = struct.unpack_from("<QQQQQQ", raw, o + 8)
    if t == 1:
        SEG.append((po, pv, fsz))


def v2o(v):
    for po, pv, fsz in SEG:
        if pv <= v < pv + fsz:
            return po + (v - pv)
    return None


def u32(va):
    o = v2o(va)
    return struct.unpack_from("<I", raw, o)[0] if o is not None else None


def u64(va):
    o = v2o(va)
    return struct.unpack_from("<Q", raw, o)[0] if o is not None else None


m = Meta()


def type_of_index(idx):
    p = u64(TYPES_VA + 8 * idx)
    if p is None:
        return None
    data = u64(p)
    bits = u32(p + 8)
    t = (bits >> 16) & 0xFF
    return data, t


def name_of_typedef(k):
    return m.type_name(k)


def main():
    for a in sys.argv[1:]:
        idx = int(a)
        got = type_of_index(idx)
        if got is None:
            print("#%d: <unresolved>" % idx)
            continue
        data, t = got
        print("#%d: typeEnum=%d data=%s" % (idx, t, hex(data)))
        if t in (0x12, 0x11, 0x15, 0x14):  # CLASS/VALUETYPE/...
            print("      -> typedef #%d %s" % (data, name_of_typedef(data)))


if __name__ == "__main__":
    main()
