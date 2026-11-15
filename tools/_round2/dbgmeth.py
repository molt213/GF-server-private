"""打印一个方法的原始 Il2CppMethodDefinition 记录 + 其参数记录，用于校准布局。

用法: python dbgmeth.py <类型精确名> <方法名>
"""
import struct
import sys

sys.path.insert(0, r"D:\claude\gf\gfport\port\meta")
from gfmeta import Meta  # noqa: E402

m = Meta()
MO = m.off["methods"]
PO = m.off["parameters"]
print("methods off=%d cnt=%d ; parameters off=%d cnt=%d (n=%d)"
      % (MO, m.cnt["methods"], PO, m.cnt["parameters"], m.cnt["parameters"] // 12))

tname, mname = sys.argv[1], sys.argv[2]
for k in range(m.n_types):
    if m.type_name(k) != tname:
        continue
    d = m.td(k)
    ms, mc = d["methodStart"], m.td_u16("method_count")[k]
    for j in range(ms, ms + mc):
        base = MO + j * 52
        ni = struct.unpack_from("<i", m.raw, base)[0]
        if m.s(ni) != mname:
            continue
        print("method idx=%d rec off=%d" % (j, base))
        for off in range(0, 52, 4):
            v = struct.unpack_from("<i", m.raw, base + off)[0]
            print("   +%2d = %d (%#x)  %s" % (off, v, v & 0xFFFFFFFF,
                                              m.s(v) if off in (0, 4) else ""))
        pstart = struct.unpack_from("<i", m.raw, base + 12)[0]
        pc = struct.unpack_from("<H", m.raw, base + 50)[0]
        print("   parameterStart=%d parameterCount=%d" % (pstart, pc))
        for q in range(min(pc, 6)):
            po = PO + (pstart + q) * 12
            vals = struct.unpack_from("<iii", m.raw, po)
            print("   param[%d] @%d: name=%s(%d) typeIndex=%d token=%#x"
                  % (q, po, m.s(vals[0]), vals[0], vals[1], vals[2]))
