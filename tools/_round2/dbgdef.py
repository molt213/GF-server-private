"""调试 fieldDefaultValues 布局：给定 field 下标，打印其默认值条目原始字节。

用法: python dbgdef.py <字段下标> [...]
"""
import struct
import sys

sys.path.insert(0, r"D:\claude\gf\gfport\port\meta")
from gfmeta import Meta  # noqa: E402

m = Meta()
DVO, DVC = m.off["fieldDefaultValues"], m.cnt["fieldDefaultValues"]
DDAT, DDATN = m.off["fieldAndParameterDefaultValueData"], m.cnt["fieldAndParameterDefaultValueData"]
FO = m.off["fields"]

print("fieldDefaultValues off=%d bytes=%d (n=%d)" % (DVO, DVC, DVC // 12))
print("data off=%d bytes=%d (n=%d)" % (DDAT, DDATN, DDATN // 4))

want = set(int(a) for a in sys.argv[1:])
n = DVC // 12
first = None
minv, maxv = 1 << 30, -1
for k in range(n):
    fi, ti, di = struct.unpack_from("<iii", m.raw, DVO + k * 12)
    if first is None:
        first = (fi, ti, di)
    minv = min(minv, fi)
    maxv = max(maxv, fi)
    if fi in want:
        ni, fti, tok = struct.unpack_from("<iii", m.raw, FO + fi * 12)
        print("k=%d field=%d name=%s type=%d dataIndex=%d rawdata=%d"
              % (k, fi, m.s(ni), ti, di,
                 struct.unpack_from("<i", m.raw, DDAT + di * 4)[0] if di * 4 + 4 <= DDATN else None))
print("first entry:", first, "fieldIndex range:", minv, maxv, "n_fields:", m.n_fields)
