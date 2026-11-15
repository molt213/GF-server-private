# S12 复核：crashlog 中每次 shader platform 报错前的「加载热更资源包名」上下文（只读）。
import re
from pathlib import Path

LOG = Path(r"D:\claude\gf\gfserver\server\logs\crashlog.txt")
txt = LOG.read_bytes().decode("utf-8", "replace")
seg = txt.split("------------------------------------------------------------")
cur = None
for chunk in seg:
    m = re.match(r"\s*\[(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)\]", chunk)
    if m:
        cur = m.group(1)
    if not cur or cur < "2026-10-11":
        continue
    if "shader compiler platform" not in chunk:
        continue
    # 上下文里的 包名 (unicode escaped)
    ctx = re.findall(r"\\u52A0\\u8F7D\\u70ED\\u66F4\\u8D44\\u6E90\\u5305\\u540D([^\\\"]{20,120})", chunk)
    if not ctx:
        ctx = re.findall(r"加载热更资源包名([^\s\\]{20,120})", chunk)
    names = sorted(set(re.sub(r"\d+\.\d+$", "", c) for c in ctx))
    print("[%s] %d ctx" % (cur, len(names)))
    for n in names:
        print("    ", n)
