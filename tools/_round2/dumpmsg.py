"""按类型名子串，列出该 protobuf 消息的**全部字段**：字段名 + FieldNumber 常量 + codec 字段名。

用法: python dumpmsg.py <类型子串> [more...]
"""
import struct
import sys

sys.path.insert(0, r"D:\claude\gf\gfport\port\meta")
from gfmeta import Meta  # noqa: E402

m = Meta()
FO = m.off["fields"]
RS = 12
DVO, DVC = m.off["fieldDefaultValues"], m.cnt["fieldDefaultValues"]
DDAT, DDATN = m.off["fieldAndParameterDefaultValueData"], m.cnt["fieldAndParameterDefaultValueData"]

_DEF = {}
for k in range(DVC // 12):
    fi, ti, di = struct.unpack_from("<iii", m.raw, DVO + k * 12)
    if DDAT + di + 4 <= DDAT + DDATN:
        _DEF[fi] = struct.unpack_from("<i", m.raw, DDAT + di)[0]

needles = [a.lower() for a in sys.argv[1:]]

for k in range(m.n_types):
    tn = m.type_name(k)
    if not any(n in tn.lower() for n in needles):
        continue
    d = m.td(k)
    fs, fc = d["fieldStart"], m.td_u16("field_count")[k]
    names = []
    for i in range(fs, fs + fc):
        ni = struct.unpack_from("<i", m.raw, FO + i * RS)[0]
        names.append((i, m.s(ni)))
    if not any(nm == "_parser" for _, nm in names):
        continue
    print("=== [%d] %s  fields=%d" % (k, tn, fc))
    for i, nm in names:
        if nm in ("_parser", "_unknownFields"):
            continue
        dv = _DEF.get(i)
        print("    %-34s const=%s" % (nm, dv if dv is not None else ""))
