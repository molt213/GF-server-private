"""读某枚举类型的成员默认值（fieldDefaultValues 12B/条 + data blob int32）。

用法: python enumvals.py <type_index|TypeName>
"""
import struct
import sys

sys.path.insert(0, r"D:\claude\gf\gfport\port\meta")
from gfmeta import Meta  # noqa: E402

m = Meta()


def main():
    arg = sys.argv[1]
    n = m.n_types
    if arg.isdigit():
        idx = int(arg)
    else:
        idx = None
        for k in range(n):
            if m.type_name(k) == arg:
                idx = k
                break
        if idx is None:
            print("not found: %s" % arg)
            return
    d = m.td(idx)
    print("td[%d] name=%s parent=%s fields=%d"
          % (idx, m.type_name(idx), m.type_name(d["parent"]) if 0 <= d["parent"] < n else "-",
             m.td_u16("field_count")[idx]))
    FO, FC = m.off["fields"], m.cnt["fields"]
    fs = d["fieldStart"]
    fc = m.td_u16("field_count")[idx]
    names = []
    for k in range(fs, fs + fc):
        ni, ti, tok = struct.unpack_from("<iii", m.raw, FO + k * 12)
        names.append((k, m.s(ni), ti))
    DOFF = m.off["fieldDefaultValues"]
    DC = m.cnt["fieldDefaultValues"]
    BOFF = m.off["fieldAndParameterDefaultValueData"]
    BC = m.cnt["fieldAndParameterDefaultValueData"]
    want = {k for k, _, _ in names}
    found = {}
    for e in range(DC // 12):
        fi, ti, di = struct.unpack_from("<iii", m.raw, DOFF + e * 12)
        if fi in want:
            found[fi] = (ti, di)
    for k, nm, ti in names:
        if k in found:
            _, di = found[k]
            b = struct.unpack_from("<i", m.raw, BOFF + di * 4) if di * 4 + 4 <= BC else None
            print("  %-24s value=%s (data_idx=%s)" % (nm, b, di))
        else:
            print("  %-24s value=<no default>" % nm)


main()
