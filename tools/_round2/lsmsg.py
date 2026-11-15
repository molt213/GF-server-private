"""列出 ProtoMsg 里所有消息类型（含字段数），可按子串过滤。

用法: python lsmsg.py [子串] [--nofield]   # 默认只看有 *FieldNumber 常量的（= protobuf 消息）
"""
import struct
import sys

sys.path.insert(0, r"D:\claude\gf\gfport\port\meta")
from gfmeta import Meta  # noqa: E402

m = Meta()
FO = m.off["fields"]
RS = 12

needle = ""
for a in sys.argv[1:]:
    if not a.startswith("--"):
        needle = a


def has_parser(k):
    d = m.td(k)
    fs, fc = d["fieldStart"], m.td_u16("field_count")[k]
    for i in range(fs, fs + fc):
        ni = struct.unpack_from("<i", m.raw, FO + i * RS)[0]
        if m.s(ni) == "_parser":
            return True
    return False


for k in range(m.n_types):
    tn = m.type_name(k)
    if needle.lower() not in tn.lower():
        continue
    if not has_parser(k):
        continue
    print("%6d %-46s fields=%d" % (k, tn, m.td_u16("field_count")[k]))
