"""列类型字段 + 它们的编译期常量默认值（protobuf 生成的 *FieldNumber 就靠这个）。

用法:
  python consts.py <类型名子串> [--exact] [--all]

fieldDefaultValues 记录 12B: fieldIndex(int32) / typeIndex(int32) / dataIndex(int32)，
其中 dataIndex 是 fieldAndParameterDefaultValueData 的**字节**偏移（实测：
UserListFieldNumber 的 dataIndex=314305 → 该字节处 int32 = 1）。
"""
import struct
import sys

sys.path.insert(0, r"D:\claude\gf\gfport\port\meta")
from gfmeta import Meta  # noqa: E402

m = Meta()
FO, FC = m.off["fields"], m.cnt["fields"]
RS_FIELD = 12
DVO, DVC = m.off["fieldDefaultValues"], m.cnt["fieldDefaultValues"]
DDAT, DDATN = m.off["fieldAndParameterDefaultValueData"], m.cnt["fieldAndParameterDefaultValueData"]

target = sys.argv[1]
exact = "--exact" in sys.argv
allf = "--all" in sys.argv


_DEF = {}


def _build_defs():
    n = DVC // 12
    for k in range(n):
        fi, ti, di = struct.unpack_from("<iii", m.raw, DVO + k * 12)
        if DDAT + di + 4 <= DDAT + DDATN:
            _DEF[fi] = struct.unpack_from("<i", m.raw, DDAT + di)[0]


def default_of(field_index):
    return _DEF.get(field_index)


_build_defs()


for k in range(m.n_types):
    tn = m.type_name(k)
    if exact:
        if tn != target:
            continue
    elif target.lower() not in tn.lower():
        continue
    d = m.td(k)
    fs = d["fieldStart"]
    fc = m.td_u16("field_count")[k]
    print("=== [%d] %s  fields=%d" % (k, tn, fc))
    for i in range(fs, fs + fc):
        ni, ti, tok = struct.unpack_from("<iii", m.raw, FO + i * RS_FIELD)
        nm = m.s(ni)
        if (not allf) and nm in ("_parser", "_unknownFields"):
            continue
        dv = default_of(i)
        print("    [%d] %-28s type=%d const=%r" % (i, nm, ti, dv))
