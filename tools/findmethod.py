"""按 类型名/方法名 子串定位方法，输出可喂给 lit_slot.py --scan 的全局方法下标。

用法:
  python findmethod.py <TypeSubstr> [MethodSubstr] [--all]

输出每行: <type>.<method>  midx=<全局表下标>  (meta_idx=<metadata 内下标>)

methodIndex 在 method 记录 +20（v21 fork 布局，M4 定案）。
"""
import struct
import sys

sys.path.insert(0, r"D:\claude\gf\gfport\port\meta")
from gfmeta import Meta  # noqa: E402

m = Meta()

args = [a for a in sys.argv[1:] if not a.startswith("--")]
show_all = "--all" in sys.argv
if not args:
    print(__doc__)
    raise SystemExit
tneedle = args[0].lower()
mneedle = args[1].lower() if len(args) > 1 else ""

n = m.n_types
hits = 0
for k in range(n):
    name = m.type_name(k)
    if tneedle not in name.lower():
        continue
    d = m.td(k)
    ms = d["methodStart"]
    mc = m.td_u16("method_count")[k]
    for j in range(ms, ms + mc):
        mname = m.s(m.i32("methods", j, 0)) or "?"
        if mneedle and mneedle not in mname.lower():
            continue
        midx = m.i32("methods", j, 20)
        print("%s.%s\tmidx=%d\tmeta=%d" % (name, mname, midx, j))
        hits += 1
        if not show_all and hits > 400:
            print("... (truncated; use --all)")
            raise SystemExit
print("# hits=%d" % hits)
