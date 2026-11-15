# S12 复核：crashlog 里 10-10 之后的「对象不存在」条目（逐条带时间戳/行文）只读。
import re
from pathlib import Path

LOG = Path(r"D:\claude\gf\gfserver\server\logs\crashlog.txt")
txt = LOG.read_bytes().decode("utf-8", "replace")
cur = None
for chunk in txt.split("------------------------------------------------------------"):
    m = re.match(r"\s*\[(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)\]", chunk)
    if m:
        cur = m.group(1)
    if cur and cur >= "2026-10-10":
        hits = re.findall(r"([^\n\x00]{0,200}?对象即不存在[^\n\x00]{0,40})", chunk)
        more = re.findall(r"不存在\"([^\"\n]{2,140}?)\"资源", chunk)
        cond = re.findall(r'"condition":"([^"]{5,160})"', chunk)
        if hits or more or cond:
            print("[%s]" % cur)
            for h in hits:
                print("    MISS:", h[:200])
            for h in more:
                print("    NO  :", h)
            for c in set(cond):
                print("    COND:", c)
