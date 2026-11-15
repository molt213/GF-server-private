"""调试泛型实参解析：打印 typeIndex -> Il2CppType -> Il2CppGenericClass 的各级原始值。

用法: python dbggeneric.py <typeIndex>
"""
import struct
import sys
from pathlib import Path

sys.path.insert(0, r"D:\claude\gf\gfport\port\meta")
from gfmeta import Meta  # noqa: E402

OUT = Path(r"D:\claude\gf\gfport\port\out")
SO = OUT / "arm64-v8a_libil2cpp.so"
TYPES_VA = 0x7479040

with open(SO, "rb") as f:
    hdr = f.read(64)
    e_phoff, = struct.unpack_from("<Q", hdr, 0x20)
    e_phentsize, e_phnum = struct.unpack_from("<HH", hdr, 0x36)
    f.seek(e_phoff)
    ph = f.read(e_phentsize * e_phnum)
SEG = []
for i in range(e_phnum):
    o = i * e_phentsize
    p_type, p_flags = struct.unpack_from("<II", ph, o)
    p_off, p_va, p_pa, p_fsz, p_msz = struct.unpack_from("<QQQQQ", ph, o + 8)
    if p_type == 1:
        SEG.append((p_va, p_fsz, p_off))
RAW = open(SO, "rb").read()


def v2o(v):
    for va0, fsz, o in SEG:
        if va0 <= v < va0 + fsz:
            return o + (v - va0)
    return None


def u64(va):
    o = v2o(va)
    return struct.unpack_from("<Q", RAW, o)[0] if o is not None else None


def u32(va):
    o = v2o(va)
    return struct.unpack_from("<I", RAW, o)[0] if o is not None else None


for a in sys.argv[1:]:
    tidx = int(a, 0)
    p = u64(TYPES_VA + 8 * tidx)
    print("tidx=%d p=%s" % (tidx, hex(p) if p else None))
    if p is None:
        continue
    data = u64(p)
    bits = u32(p + 8)
    print("   data=%s bits=%#x type=%#x" % (hex(data), bits, (bits >> 16) & 0xFF))
    if (bits >> 16) & 0xFF != 0x15:
        continue
    print("   gclass @%s" % hex(data))
    print("   [gclass+0] u32 = %s" % u32(data))
    for off in (4, 8, 16, 24):
        v = u64(data + off)
        print("   [gclass+%d] u64 = %s" % (off, hex(v) if v else None))
    ci = u64(data + 8)
    if ci:
        print("   class_inst @%s argc=%s argv=%s" % (hex(ci), u32(ci), hex(u64(ci + 8)) if u64(ci + 8) else None))
        argv = u64(ci + 8)
        if argv:
            for i in range(min(u32(ci) or 0, 4)):
                pa = u64(argv + 8 * i)
                print("     argv[%d] = %s" % (i, hex(pa) if pa else None))
                if pa:
                    pb = u64(pa)
                    b2 = u32(pa + 8)
                    print("        -> data=%s type=%#x (tidx guess=%d)"
                          % (hex(pb) if pb else None, (b2 >> 16) & 0xFF, (pa - TYPES_VA) // 8))
