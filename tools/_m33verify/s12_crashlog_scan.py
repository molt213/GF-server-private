# S12 复核：从 crashlog 里抽出所有「对象即不存在配置数据中」的缺失路径（只读）。
import re
from collections import Counter
from pathlib import Path

LOG = Path(r"D:\claude\gf\gfserver\server\logs\crashlog.txt")
txt = LOG.read_bytes().decode("utf-8", "replace")
pat = re.compile(r"(Assets/[^\"\s\\]{5,240}?)对象即不存在")
hits = Counter(m.group(1) for m in pat.finditer(txt))
print("distinct missing paths:", len(hits), "occurrences:", sum(hits.values()))
for p, c in hits.most_common(80):
    print("%4d  %s" % (c, p))
