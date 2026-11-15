"""字面量按子串搜索（含内存 metadata 兜底）。

用法: python scan_lits.py <substr> [<substr2> ...]
"""
import struct
import sys

sys.path.insert(0, r"D:\claude\gf\gfport\port\proto")
import dis_tool as dt  # noqa: E402


def lit_text(i):
    lo = dt.m.off["stringLiteral"]
    do = dt.m.off["stringLiteralData"]
    dc = dt.m.cnt["stringLiteralData"]
    ln, off = struct.unpack_from("<Ii", dt.m.raw, lo + i * 8)
    if 0 < ln <= 1024 and 0 <= off and off + ln <= dc:
        try:
            return dt.m.raw[do + off:do + off + ln].decode("utf-8")
        except UnicodeDecodeError:
            pass
    return dt._MEMLIT(i)


def main():
    subs = [s.lower() for s in sys.argv[1:]]
    out = {}
    for i in range(dt.m.cnt["stringLiteral"] // 8, 0, -1):
        t = lit_text(i)
        if not t or len(t) > 48:
            continue
        tl = t.lower()
        if any(s in tl for s in subs):
            out.setdefault(t, i)
    for t, i in sorted(out.items(), key=lambda kv: kv[1]):
        print(i, repr(t))


if __name__ == "__main__":
    main()
