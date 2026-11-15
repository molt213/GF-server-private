"""S10 复核：2326 个曾含 PC blob 的包 × .pre_shaderswap.bak 时间线交叉核对（只读）。

回答两个问题：
  Q1 2326 个包里，有多少在 10-12 15:40-16:00 的批量窗口里落了备份（=被批量工具写过）？
  Q2 每个包的「扫描前 shader 集」与「残留 shader 集」的差，能否复现「换装 2325」的口径？
"""
import json
import os
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
TOOLS = ROOT / "tools"
BAK = ROOT / "server" / "data" / "cdn" / "_bak_android"

pc = json.loads((TOOLS / "pc_shaders.json").read_text(encoding="utf-8"))
final = json.loads((TOOLS / "pc_shaders_final.json").read_text(encoding="utf-8"))
after = json.loads((TOOLS / "pc_shaders_after.json").read_text(encoding="utf-8"))
rest = json.loads((TOOLS / "pc_shaders_rest.json").read_text(encoding="utf-8"))
hp = json.loads((TOOLS / "pc_shaders_hp.json").read_text(encoding="utf-8"))
smoke = json.loads((TOOLS / "pc_shaders_smoke.json").read_text(encoding="utf-8"))

bak_mtime = {}
for fn in os.listdir(BAK):
    if fn.endswith(".pre_shaderswap.bak"):
        bak_mtime[fn[:-len(".pre_shaderswap.bak")]] = os.path.getmtime(BAK / fn)

print("pc_shaders.json 包数:", len(pc))
print("备份（.pre_shaderswap.bak）数:", len(bak_mtime))

buckets = Counter()
no_bak = []
for fn in pc:
    if fn not in bak_mtime:
        no_bak.append(fn)
        continue
    buckets[time.strftime("%m-%d %H:%M", time.localtime(bak_mtime[fn]))] += 1
print("2326 个包的备份时间分布:")
for k in sorted(buckets):
    print("   ", k, buckets[k])
print("没有备份的:", len(no_bak), no_bak[:10])

win = [f for f in pc if f in bak_mtime and
       time.strftime("%m-%d %H:%M", time.localtime(bak_mtime[f])) >= "10-12 15:40"]
print("批量窗口(10-12 15:40 起)内落备份的包数:", len(win))

print()
print("== 残留对比 ==")
print("after(15:47) 包数", len(after), "rest", len(rest), "hp", len(hp), "final", len(final))
print("smoke 包数", len(smoke), "-> 都在 pc 里?", all(f in pc for f in smoke))
for name, d in (("pc(15:36)", pc), ("after(15:47)", after), ("rest", rest), ("hp(16:02)", hp), ("final(16:05)", final)):
    print("--", name)
    for f in sorted(d):
        print("   ", f[:58], [(n, pl) for n, pl, _l in d[f]][:3])
