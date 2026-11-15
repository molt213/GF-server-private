"""反汇编 GetServerListHandle 协程完整方法体，抽出全部 XML 选择器（tag 名）。

用法: python gf_dis_move.py [方法名]
"""
import re
import sys
from pathlib import Path

sys.path.insert(0, r"D:\claude\gf\gfport\port\proto")
from dis_tool import dis, find  # noqa: E402

meth = sys.argv[1] if len(sys.argv) > 1 else "MoveNext"
cls = sys.argv[2] if len(sys.argv) > 2 else "<GetServerListHandle>d__19"

hits = find("", cls, meth)
if not hits:
    print("method not found")
    sys.exit(1)
g, va, tn = hits[0]
print("%s::%s  va=%#x" % (tn, meth, va))

lines = list(dis(va, 1600))
print("instructions:", len(lines))
lit_re = re.compile(r'= ("[^"]*"|<bad-lit \d+ len=-?\d+>)')
seen = []
for ln in lines:
    m = lit_re.search(ln)
    if m:
        seen.append((ln.strip(), m.group(1)))
print("\n--- literals in order ---")
for ln, lit in seen:
    print(" ", lit, "  @", ln.split()[0])
