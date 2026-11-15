# S12 复核：crashlog 里其它加载失败类文案（只读）。
import re
from collections import Counter
from pathlib import Path

LOG = Path(r"D:\claude\gf\gfserver\server\logs\crashlog.txt")
txt = LOG.read_bytes().decode("utf-8", "replace")

pats = [
    r"[^\x00-\x1f]{0,120}加载[^\x00-\x1f]{0,160}",
    r"[^\x00-\x1f]{0,80}失败[^\x00-\x1f]{0,160}",
    r"[^\x00-\x1f]{0,80}GetObjectByPathAsync[^\x00-\x1f]{0,120}",
]
for p in pats:
    hits = Counter(m.group(0) for m in re.finditer(p, txt))
    print("=== pattern %s : %d distinct" % (p[:30], len(hits)))
    for s, c in hits.most_common(40):
        print("%4d  %s" % (c, s[:220]))
