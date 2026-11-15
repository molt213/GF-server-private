"""扫 tables2/*.stc 的头，按「列类型指纹」找表（表号不可信，用内容配）。

.stc 头：[u16 表号][u32 payload=size-6][u32 行数][u8 列数][列类型×N]...
列类型：05=int32、01=bool、08=int32 变体、09=float32、0B=字符串。

用法：
  python stchead.py                 # 全部打印（表号/行数/列数/类型串/文件名）
  python stchead.py 0505050705      # 只打类型串含该子串的
"""
import struct
import sys
from pathlib import Path

D = Path(r"D:\claude\gf\gfport\port\out\stc\tables2")
names = {"05": "i", "01": "b", "08": "I", "09": "f", "0B": "s", "0A": "d",
         "02": "c", "03": "S", "04": "u", "06": "l", "07": "y"}
want = sys.argv[1] if len(sys.argv) > 1 else None

rows = []
for p in sorted(D.glob("*.stc")):
    b = p.read_bytes()[:64]
    if len(b) < 8:
        continue
    tno, payload, nrows, ncols = struct.unpack_from("<HIIB", b, 0)
    types = b[11:11 + ncols]
    ts = "".join("%02X" % t for t in types)
    pretty = "".join(names.get("%02X" % t, "?") for t in types)
    rows.append((p.name, tno, nrows, ncols, ts, pretty))

for fname, tno, nrows, ncols, ts, pretty in rows:
    if want and want.lower() not in (ts + pretty).lower():
        continue
    print("%-14s tbl=%-6d rows=%-6d cols=%-3d %s  %s" % (fname, tno, nrows, ncols, ts, pretty))
