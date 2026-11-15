"""调试2：把默认值条目按多种解释打印，找 '1/2/3/4' 这类小整数。

用法: python dbgdef2.py <fieldIndex> [...]
"""
import struct
import sys

sys.path.insert(0, r"D:\claude\gf\gfport\port\meta")
from gfmeta import Meta  # noqa: E402

m = Meta()
DVO, DVC = m.off["fieldDefaultValues"], m.cnt["fieldDefaultValues"]
DDAT, DDATN = m.off["fieldAndParameterDefaultValueData"], m.cnt["fieldAndParameterDefaultValueData"]
FO = m.off["fields"]

want = [int(a) for a in sys.argv[1:]]
n = DVC // 12
for k in range(n):
    rec = struct.unpack_from("<iii", m.raw, DVO + k * 12)
    if rec[0] not in want:
        continue
    fi, ti, di = rec
    ni = struct.unpack_from("<i", m.raw, FO + fi * 12)[0]
    print("field=%d name=%s type=%d dataIndex=%d" % (fi, m.s(ni), ti, di))
    print("   as dword[di]      = %d" % struct.unpack_from("<i", m.raw, DDAT + di * 4)[0])
    print("   as byte[di]       = %d" % struct.unpack_from("<i", m.raw, DDAT + di)[0])
    print("   bytes@dword[di]   = %s" % m.raw[DDAT + di * 4:DDAT + di * 4 + 16].hex())
    print("   bytes@byte[di]    = %s" % m.raw[DDAT + di:DDAT + di + 16].hex())
