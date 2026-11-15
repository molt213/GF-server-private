# S12 复核：crashlog 按 [YYYY-MM-DD HH:MM:SS] 分段，列出每段的首行与日期分布（只读）。
import re
from collections import Counter, OrderedDict
from pathlib import Path

LOG = Path(r"D:\claude\gf\gfserver\server\logs\crashlog.txt")
txt = LOG.read_bytes().decode("utf-8", "replace")
parts = txt.split("------------------------------------------------------------")
print("segments:", len(parts))
rows = []
for p in parts:
    m = re.match(r"\s*\[(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)\]", p)
    if not m:
        continue
    ts = m.group(1)
    body = p[m.end():]
    # first meaningful line
    lines = [l.strip() for l in body.splitlines() if l.strip()]
    head = lines[0][:110] if lines else ""
    rows.append((ts, head, len(body)))
days = Counter(ts[:10] for ts, _, _ in rows)
print("days:", sorted(days.items()))
print("first:", rows[0][0], "|", rows[0][1])
print("last :", rows[-1][0], "|", rows[-1][1])
print("=== last 12 segments")
for ts, head, n in rows[-12:]:
    print(ts, "(%d B)" % n, head)
