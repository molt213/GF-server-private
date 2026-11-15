# S12 复核：crashlog 中融合势力相关缺失路径的日期分布（只读）。
import re
from collections import defaultdict
from pathlib import Path

LOG = Path(r"D:\claude\gf\gfserver\server\logs\crashlog.txt")
txt = LOG.read_bytes().decode("utf-8", "replace")
# 按时间戳切段
segs = []
cur_ts = None
for chunk in txt.split("------------------------------------------------------------"):
    m = re.match(r"\s*\[(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)\]", chunk)
    if m:
        cur_ts = m.group(1)
    segs.append((cur_ts, chunk))

KEYS = ["ISC", "Scarecrow", "Destroyer_1", "sangvis_core", "sangviscore",
        "BossScarecrow", "BossArchitect", "bossarchitect", "sangvisgasha",
        "character_boss", "boss"]
want = "sangvis|Scarecrow|Architect|Destroyer|Excutioner|Hunter|Intruder|Gager|Cerberus|Weaver|Narciss|Justice|Beak|ISC"
seen = defaultdict(set)
for ts, chunk in segs:
    if not ts:
        continue
    for m in re.finditer(r"(?:Assets/[^\"\s\\]{5,240}?|Pics/[^\"\s\\]{3,200}?)对象即不存在", chunk):
        s = m.group(0)
        if re.search(want, s, re.I):
            seen[s[:150]].add(ts[:10])
for s, days in sorted(seen.items()):
    print("%-110s %s" % (s, sorted(days)))
print("--- 也检查 不存在\"X\"资源 形态")
seen2 = defaultdict(set)
for ts, chunk in segs:
    if not ts:
        continue
    for m in re.finditer(r"不存在\"([^\"\n]{2,140}?)\"资源", chunk):
        s = m.group(1)
        if re.search(want, s, re.I):
            seen2[s].add(ts[:10])
for s, days in sorted(seen2.items()):
    print("%-110s %s" % (s, sorted(days)))
