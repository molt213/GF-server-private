# -*- coding: utf-8 -*-
"""S13 复核辅助：只读查看 l1 里重装部队（Squad）现状，用于给延后端点评优先级。

只读 content/player/l1.json（state.load），不改任何东西。
"""
import json
import sys

from pathlib import Path

sys.path.insert(0, str(Path(__file__).absolute().parents[1]))
from test_isolation import require_isolated_root
from test_copy_runtime import enter_copy

ROOT = require_isolated_root()
enter_copy(ROOT)
import state  # noqa: E402

d = state.load()

sq = d.get("squad_with_user_info") or {}
print("squad_with_user_info 行数 = %d" % len(sq))
keys = set()
for k, r in sq.items():
    keys.update(r.keys())
print("行内字段：", sorted(keys))
print()
for k, r in sorted(sq.items(), key=lambda kv: int(kv[0])):
    print("  id=%-6s squad_id=%-3s lv=%-4s life=%-5s rank=%-3s adv_lv=%-3s "
          "adv_prog=%-4s rank_prog=%-4s rank_end=%-11s s1=%s s2=%s s3=%s"
          % (k, r.get("squad_id"), r.get("squad_level"), r.get("life"),
             r.get("rank"), r.get("advanced_level"),
             r.get("current_adv_progress"), r.get("current_rank_progress"),
             r.get("rank_end_time"), r.get("skill1"), r.get("skill2"),
             r.get("skill3")))
print()
for t in ["squad_skill_slot", "squad_train_act_info", "squad_skill_act_info",
          "squad_data_daily", "squad_unlock", "squad_unlock_record"]:
    v = d.get(t)
    if v is None:
        print("%-22s = (缺)" % t)
    else:
        s = json.dumps(v, ensure_ascii=False)
        print("%-22s = %s%s" % (t, s[:180], " ..." if len(s) > 180 else ""))

# 重装部队相关道具（快速维修/原件等）：只列数量非零的候选
items = d.get("item_with_user_info") or []
want = {"4": "快速修复契约?", "14": "原始数据样本", "15": "纯净数据样本"}
print()
print("关注道具：")
for it in items:
    iid = str(it.get("item_id"))
    if iid in want or iid in {"27", "28"}:
        print("   item_id=%-4s number=%-8s %s" % (iid, it.get("number"), want.get(iid, "")))
