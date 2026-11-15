# S12 复核：crashlog 里全部「对象不存在」类文案（两种形态）+ 融合势力相关关键词。
import re
from collections import Counter
from pathlib import Path

LOG = Path(r"D:\claude\gf\gfserver\server\logs\crashlog.txt")
txt = LOG.read_bytes().decode("utf-8", "replace")

forms = {
    "A 对象即不存在(全路径)": r"(Assets/[^\"\s\\]{5,240}?)对象即不存在",
    "B 不存在\"X\"资源": r"不存在\"([^\"\n]{2,120}?)\"资源",
    "C 不存在X资源": r"不存在([^\s\"\n]{2,120}?)资源",
    "D 占位图": r"占位图",
    "E 未找到Live2D": r"未找到Live2D[^\n\x00]{0,140}",
}
for label, p in forms.items():
    hits = Counter(m.group(1) if m.groups() else m.group(0)
                   for m in re.finditer(p, txt))
    print("=== %s : %d distinct" % (label, len(hits)))
    for s, c in hits.most_common(50):
        print("%4d  %s" % (c, s[:200]))
