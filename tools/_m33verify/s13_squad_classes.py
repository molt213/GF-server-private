# -*- coding: utf-8 -*-
"""S13 复核辅助：列出所有 RequestSquad* 客户端请求类的字段与响应回调名。

只读 IL2CPP metadata（gfmeta），不改任何东西。用途：评估 13 个延后 Squad
端点的契约侦察难度（请求字段是否可直接静态枚举）+ 判断响应是 JSON 还是明文 ack
（SuccessJsonHandleData vs SuccessHandleData 命名口径）。
"""
import struct
import sys

sys.path.insert(0, r"D:\claude\gf\gfport\port\meta")
from gfmeta import Meta  # noqa: E402

m = Meta()
FO, FC = m.off["fields"], m.cnt["fields"]
RS_FIELD = 12
RS_METHOD = 52


def fields(td):
    d = m.td(td)
    fs, fc = d["fieldStart"], m.td_u16("field_count")[td]
    out = []
    for k in range(fs, fs + fc):
        if k * RS_FIELD + 12 > FC:
            break
        ni, ti, tok = struct.unpack_from("<iii", m.raw, FO + k * RS_FIELD)
        out.append(m.s(ni))
    return out


def methods(td):
    d = m.td(td)
    ms, mc = d["methodStart"], m.td_u16("method_count")[td]
    return [m.s(m.i32("methods", k, 0)) or "?" for k in range(ms, ms + mc)]


rows = []
for k in range(m.n_types):
    name = m.type_name(k)
    if not name.startswith("RequestSquad"):
        continue
    f = [x for x in fields(k) if not x.startswith("_c__") and "Hotfix" not in x]
    ms = methods(k)
    handler = [x for x in ms if "HandleData" in x]
    rows.append((name, k, f, handler))

for name, k, f, handler in sorted(rows):
    print("%-34s td=%d" % (name, k))
    print("    fields : %s" % ", ".join(f))
    print("    handler: %s" % (", ".join(handler) or "(无 HandleData 方法)"))
print("\n共 %d 个 RequestSquad* 类" % len(rows))
