"""Read .data/.bss slots at runtime: string literal or class name.

rtlit.lit_of_slot only follows the bss-mirror indirection; many adrp+ldr sites
point straight at a .data slot holding the object pointer, so try both, and for
klass pointers print the Il2CppClass name (klass+0x10 -> char*).

usage: python slotread.py <pid> 0x79a0ee0,0x7a9c0b08 [--cls]
"""
import struct
import sys

sys.path.insert(0, r"D:\claude\gf\gfserver\tools")
import rtlit  # noqa: E402


def cstr(va, n=64):
    d = rtlit.read(va, n)
    z = d.find(b"\x00")
    return d[:z if z >= 0 else n].decode("utf-8", "replace")


def main():
    rtlit.PID = int(sys.argv[1])
    cls = "--cls" in sys.argv
    for a in sys.argv[2].split(","):
        va = int(a, 16)
        try:
            v1 = rtlit.u64(rtlit.BASE + va)
        except Exception as exc:  # noqa: BLE001
            print("%#x: read fail %s" % (va, exc))
            continue
        print("%#x: [slot] = %#x" % (va, v1))
        for tag, p in (("direct", v1),):
            try:
                s = rtlit.csstring(p)
            except Exception:  # noqa: BLE001
                s = None
            if s is not None:
                print("   %s string %r" % (tag, s))
            if cls:
                try:
                    name_p = rtlit.u64(p + 0x10)
                    print("   %s klass name %r" % (tag, cstr(name_p)))
                except Exception as exc:  # noqa: BLE001
                    print("   %s klass? %s" % (tag, exc))
        try:
            v2 = rtlit.u64(v1)
            print("   [v1] = %#x" % v2)
            try:
                s2 = rtlit.csstring(v2)
            except Exception:  # noqa: BLE001
                s2 = None
            if s2 is not None:
                print("   ind string %r" % s2)
            if cls:
                try:
                    print("   ind klass name %r" % cstr(rtlit.u64(v2 + 0x10)))
                except Exception:  # noqa: BLE001
                    pass
        except Exception as exc:  # noqa: BLE001
            print("   [v1] fail %s" % exc)


if __name__ == "__main__":
    main()
