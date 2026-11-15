"""按关键字列出 IL2CPP 类型 + 它们的字段名（低内存：只走 gfmeta 的列视图）。

用法:
  python clsfields.py <substr> [more...]        # 类型名含关键字的，列字段
  python clsfields.py --methods <substr>        # 顺带列方法名
  python clsfields.py --exact <Full.Type.Name>  # 精确类型名
"""
import struct
import sys

sys.path.insert(0, r"D:\claude\gf\gfport\port\meta")
from gfmeta import Meta  # noqa: E402

m = Meta()

FO, FC = m.off["fields"], m.cnt["fields"]
RS_FIELD = 12


def field_names(td_index, want_methods=False):
    d = m.td(td_index)
    out = []
    fs = d["fieldStart"]
    fc = m.td_u16("field_count")[td_index]
    for k in range(fs, fs + fc):
        if k * RS_FIELD + 12 > FC:
            break
        ni, ti, tok = struct.unpack_from("<iii", m.raw, FO + k * RS_FIELD)
        out.append(m.s(ni))
    return out


def method_names(td_index):
    d = m.td(td_index)
    ms = d["methodStart"]
    mc = m.td_u16("method_count")[td_index]
    out = []
    for k in range(ms, ms + mc):
        ni = m.i32("methods", k, 0)
        out.append(m.s(ni))
    return out


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    want_methods = "--methods" in sys.argv
    exact = "--exact" in sys.argv
    if not args:
        print(__doc__)
        return
    needles = [a.lower() for a in args]
    n = m.n_types
    for k in range(n):
        name = m.type_name(k)
        low = name.lower()
        if exact:
            if low not in needles:
                continue
        else:
            if not any(x in low for x in needles):
                continue
        d = m.td(k)
        flds = field_names(k)
        par = d["parent"]
        pname = m.type_name(par) if 0 <= par < n else "-"
        print("=== [%d] %s  (parent=%s, fields=%d)" % (k, name, pname, len(flds)))
        print("    F: " + ", ".join(str(f) for f in flds))
        if want_methods:
            print("    M: " + ", ".join(str(x) for x in method_names(k)))


main()
