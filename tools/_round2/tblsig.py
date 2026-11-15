"""把 Cmd.Stc* 类的字段类型拼成 .stc 的 col_types 签名，再去 tables2 里找同签名的表。

用法: python tblsig.py StcChess_       # 前缀/子串过滤
      python tblsig.py StcChess_ --exact   # 精确签名匹配 + 展示样例行
"""
import json
import struct
import sys
from pathlib import Path

sys.path.insert(0, r"D:\claude\gf\gfport\port\meta")
sys.path.insert(0, r"D:\claude\gf\gfserver\tools\_round2")
from gfmeta import Meta  # noqa: E402
import fieldtypes as FT  # noqa: E402

BASE = Path(r"D:\claude\gf\gfport\port\out\stc\tables2")
m = Meta()
FO = m.off["fields"]
RS = 12

T = {"int": "i", "uint": "i", "long": "i", "ulong": "i", "short": "i", "ushort": "i",
     "float": "f", "double": "f", "string": "s", "bool": "b", "byte": "b", "sbyte": "b"}

needle = sys.argv[1] if len(sys.argv) > 1 else "Stc"

idx = json.loads((BASE / "_index.json").read_text(encoding="utf-8"))
by_types = {}
for e in idx:
    by_types.setdefault(e["types"], []).append(e["id"])

for k in range(m.n_types):
    tn = m.type_name(k)
    if not tn.startswith("Cmd.") or "List" in tn or "Proxy" in tn:
        continue
    if needle.lower() not in tn.lower():
        continue
    d = m.td(k)
    fs, fc = d["fieldStart"], m.td_u16("field_count")[k]
    sig = ""
    names = []
    for i in range(fs, fs + fc):
        ni, ti, tok = struct.unpack_from("<iii", m.raw, FO + i * RS)
        nm = m.s(ni)
        if nm.startswith("__Hotfix") or nm.startswith("_c__Hotfix"):
            continue
        try:
            ty = FT.type_at(ti)
        except Exception:  # noqa: BLE001
            ty = "?"
        sig += T.get(ty, "?")
        names.append((nm, ty))
    hits = by_types.get(sig, [])
    print("%-34s %s (%d cols) -> tables %s"
          % (tn, sig, len(names), hits if hits else "—"))
    if hits and "--exact" in sys.argv:
        tid = hits[0]
        dd = json.loads((BASE / ("%d.json" % tid)).read_text(encoding="utf-8"))
        rows = dd.get("rows") or []
        print("      cols: %s" % ", ".join("%s:%s" % (a, b) for a, b in names))
        if rows:
            print("      row0: %s" % json.dumps(rows[0], ensure_ascii=False)[:220])
