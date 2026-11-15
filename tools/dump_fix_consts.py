"""读取运行时修复公式的常量：GF.Battle.Gun::GetFixInformation/GetFixDuration
用的三个静态 List<float>（L1/L2/L3）与两张 Data 表。

用法: python dump_fix_consts.py <pid>

静态槽（ELF VA，运行时 = BASE + VA）：
  L1 = 0x7ab4a20  GetFixInformation 5 个常量（人力/零件系数）
  L2 = 0x7b24e98  GetFixDuration    6 个常量（时长曲线）
  L3 = 0x79a7568  GetFixDuration    2 个常量（未受伤分支）
  tblA = 0x7abef08 / tblB = 0x7a66420  GetFixInformation 的两张逐枪表
"""
import struct
import sys

sys.path.insert(0, r"D:\claude\gf\gfserver\tools")
import rtlit  # noqa: E402

SLOTS = {
    "L1": 0x7AB4A20,
    "L2": 0x7B24E98,
    "L3": 0x79A7568,
    "tblA": 0x7ABEF08,
    "tblB": 0x7A66420,
}


def cstr(va, n=64):
    try:
        b = rtlit.read(va, n)
    except ValueError:
        return None
    e = b.find(b"\x00")
    return b[:e if e >= 0 else n].decode("utf-8", "replace")


def klass_name(obj):
    try:
        k = rtlit.u64(obj)
        nm = rtlit.u64(k + 0x10)
        ns = rtlit.u64(k + 0x18)
    except ValueError:
        return None
    a, b = cstr(nm), cstr(ns)
    return ((b + ".") if b else "") + (a or "?")


def dump_list(obj):
    """List<T>：_items @0x10, _size @0x18；数组数据从 +0x20 起。"""
    items = rtlit.u64(obj + 0x10)
    size = struct.unpack("<i", rtlit.read(obj + 0x18, 4))[0]
    out = []
    for i in range(min(size, 16)):
        raw = rtlit.read(items + 0x20 + 4 * i, 4)
        out.append((struct.unpack("<f", raw)[0], struct.unpack("<i", raw)[0]))
    return size, out


def main():
    rtlit.PID = int(sys.argv[1])
    print("BASE=%#x pid=%d" % (rtlit.BASE, rtlit.PID))
    for name, slot in SLOTS.items():
        try:
            lvl1 = rtlit.u64(rtlit.BASE + slot)   # bss 镜像 -> usage 表项
            obj = rtlit.u64(lvl1)                 # usage 表项 -> 真实对象
        except ValueError:
            print("%-5s slot %#x: <unreadable>" % (name, slot))
            continue
        print("%-5s slot %#x -> lvl1 %#x -> obj %#x  klass=%s"
              % (name, slot, lvl1, obj, klass_name(obj)))
        try:
            size, vals = dump_list(obj)
            print("      size=%d  floats=%s" % (
                size, ["%.6g" % v[0] for v in vals]))
            print("      ints  =%s" % [v[1] for v in vals])
        except (ValueError, struct.error) as e:
            print("      (not a List<float>: %s)" % e)
            try:
                hdr = rtlit.read(obj, 0x40)
                print("      head:", hdr.hex())
            except ValueError:
                pass


if __name__ == "__main__":
    main()
