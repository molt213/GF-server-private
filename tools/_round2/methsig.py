"""列出方法签名（返回类型 + 参数类型），类型/方法名均可按子串过滤。

用法: python methsig.py <类型子串> [方法子串] [--all]
"""
import struct
import sys
from pathlib import Path

sys.path.insert(0, r"D:\claude\gf\gfport\port\meta")
from gfmeta import Meta  # noqa: E402
from fieldtypes import type_at  # noqa: E402  (复用类型解析；它会加载 .so)

m = Meta()
MO = m.off["methods"]
PO = m.off["parameters"]

args = [a for a in sys.argv[1:] if not a.startswith("--")]
tneedle = args[0].lower() if args else ""
mneedle = args[1].lower() if len(args) > 1 else ""

hits = 0
for k in range(m.n_types):
    tn = m.type_name(k)
    if tneedle not in tn.lower():
        continue
    d = m.td(k)
    ms, mc = d["methodStart"], m.td_u16("method_count")[k]
    for j in range(ms, ms + mc):
        base = MO + j * 52
        ni, decl, ret, pstart = struct.unpack_from("<iiii", m.raw, base)
        nm = m.s(ni)
        if mneedle and mneedle not in nm.lower():
            continue
        pc = struct.unpack_from("<H", m.raw, base + 50)[0]
        ps = []
        for q in range(pc):
            # 本 fork 的参数记录布局实测 {nameIndex, ?, typeIndex}（set_MissionId(int)
            # 的 +8 = 177 -> int；set_IsRobot(bool) +8 = 464 -> bool；set_PerformCreationId(string)
            # 的 +8 = 87 -> string）
            pni = struct.unpack_from("<i", m.raw, PO + (pstart + q) * 12)[0]
            pti = struct.unpack_from("<i", m.raw, PO + (pstart + q) * 12 + 8)[0]
            try:
                ps.append("%s %s" % (type_at(pti), m.s(pni)))
            except Exception:  # noqa: BLE001
                ps.append("?")
        try:
            rt = type_at(ret)
        except Exception:  # noqa: BLE001
            rt = "?"
        print("%s %s.%s(%s)" % (rt, tn, nm, ", ".join(ps)))
        hits += 1
        if hits > 400:
            raise SystemExit("... too many")
