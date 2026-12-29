"""行为验证：直接驱动 handlers 的批量制造/领取全部，检查响应形状。

用 server/content/player/l1.json 的副本做内存态，不落盘。
验证点（对应 2026-11-21 复核意见）：
  #1/#10  made<num 时占位槽必须是 0，不能与实造槽重复、不能越界
  #12     max_equip_build_slot='' 时 partial 降级仍要生效
  #6      领取全部每件装备发两个元素

用法（仓库根）：python -I -X utf8 tools/verify_factory.py
"""
import copy
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).absolute().parent))
from test_isolation import require_isolated_root
from test_copy_runtime import enter_copy

enter_copy(require_isolated_root())

import handlers as h
import state

BASE = json.load(open("server/content/player/l1.json", encoding="utf-8"))
LIVE = copy.deepcopy(BASE)

state.load = lambda: LIVE


def _mutate(fn, note=""):
    return fn(LIVE)


state.mutate = _mutate
h.state = state

FAIL = []


def check(name, cond, detail):
    print("%-5s %-46s %s" % ("ok" if cond else "FAIL", name, detail))
    if not cond:
        FAIL.append(name)


def reset(occupied=None, max_slot="8", quick="100", item2="1000", item3="1000"):
    LIVE.clear()
    LIVE.update(copy.deepcopy(BASE))
    ui = LIVE.setdefault("user_info", {})
    ui["max_equip_build_slot"] = max_slot
    ui["quickDevelop"] = quick
    LIVE["_equip_build_pending"] = dict(occupied or {})
    LIVE["develop_equip_act_info"] = {}
    LIVE["_fairy_build_pending"] = {}
    LIVE["develop_fairy_act_info"] = []
    items = LIVE.setdefault("item_with_user_info", [])
    for it in items:
        if str(it.get("item_id")) == "2":
            it["num"] = item2
        elif str(it.get("item_id")) == "3":
            it["num"] = item3


REQ = {"mp": 10, "ammo": 10, "mre": 10, "part": 10, "build_quick": 0,
       "build_heavy": 0}

# ---- 场景 1：占 1,2 / 要 10 件 / 栏位 8
# 槽号是「卡片号」：普通 = 2n-1（奇数）、重型 = 2n（偶数）。批量只分配奇数，
# 所以可用 1,3,5,7,9,11,13,15。占掉 1（普通）和 2（重型）后剩 7 个奇数。
reset(occupied={"1": "9", "2": "8"})
r = h.equip_develop_multi("2184747", dict(REQ, build_multi=10))
slots = [it["slot"] for it in r["equip_ids"]]
real = [s for s in slots if s != 0]
check("场景1 响应长度=10", len(slots) == 10, "len=%d" % len(slots))
check("场景1 实造槽 3,5,7,9,11,13,15", real == [3, 5, 7, 9, 11, 13, 15],
      "real=%s" % real)
check("场景1 批量槽号全奇数（不得落重型卡）",
      all(s % 2 == 1 for s in real), "real=%s" % real)
check("场景1 占位槽全为 0", slots[7:] == [0, 0, 0], "tail=%s" % slots[7:])
check("场景1 无重复无越界", len(set(real)) == len(real) and max(real) <= 15,
      "dup=%s max=%s" % (len(real) != len(set(real)), max(real) if real else "-"))
mp0 = int(json.loads(json.dumps(BASE.get("explore_info", {}))).get("mp", 0) or 0)
mp1 = int((LIVE.get("explore_info") or {}).get("mp") or 0)
check("场景1 只扣实造 7 份", mp0 - mp1 == 70, "扣了 %d（应 70）" % (mp0 - mp1))

# ---- 场景 2：官方 baseline 空串 + 槽1被占 → 必须降级而不是 slot-range
reset(occupied={"1": "9"}, max_slot="")
r2 = h.equip_develop_multi("2184747", dict(REQ, build_multi=3))
s2 = [it["slot"] for it in r2["equip_ids"]]
check("场景2 空串 baseline 仍落账", not r2.get("gfserver_unhandled") and r2.get("equip_id") != 0,
      "equip_id=%s slots=%s" % (r2.get("equip_id"), s2))
check("场景2 造 3 件在 3,5,7", s2[:3] == [3, 5, 7], "slots=%s" % s2[:3])

# ---- 场景 3：空工厂要 4 件
reset()
r3 = h.equip_develop_multi("2184747", dict(REQ, build_multi=4))
s3 = [it["slot"] for it in r3["equip_ids"]]
check("场景3 空工厂 1,3,5,7", s3 == [1, 3, 5, 7], "slots=%s" % s3)

# ---- 场景 4：8 个普通卡号全占 → 仍然拒绝（物理上造不出）
# 普通卡号 = 2n-1, n=1..8 → 1,3,5,7,9,11,13,15
reset(occupied={str(2 * i - 1): "1" for i in range(1, 9)})
r4 = h.equip_develop_multi("2184747", dict(REQ, build_multi=2))
check("场景4 普通卡全占仍拒绝", r4.get("equip_id") in (0, None) and
      all(it["info"]["equip_id"] == 0 for it in r4["equip_ids"]),
      "equip_id=%s" % r4.get("equip_id"))
# 只占满 1..8（槽位号）时不该拒绝：9/11/13/15 仍是空的普通卡
reset(occupied={str(i): "1" for i in range(1, 9)})
r4b = h.equip_develop_multi("2184747", dict(REQ, build_multi=2))
s4b = [it["slot"] for it in r4b["equip_ids"] if it["slot"]]
check("场景4b 只占 1..8 仍可造 9,11", s4b[:2] == [9, 11], "slots=%s" % s4b)

# ---- 场景 5：领取全部 → 每件两个元素
reset()
h.equip_develop_multi("2184747", dict(REQ, build_multi=2))
# 把倒计时拨到 30 天前，让两件都算「已完成」（未完成的被 _collect_equip
# 拒收是正确行为，不是本条要验的东西）
for row in (LIVE.get("develop_equip_act_info") or {}).values():
    if isinstance(row, dict):
        row["start_time"] = state.now() - 86400 * 30
r5 = h.finish_all_develop_equip("2184747", {"is_cost_item3": 0})
lst = r5["equip_with_user_add_list"]
check("场景5 add_list 元素数=2×件数", len(lst) == 4, "len=%d" % len(lst))
pack = [e for e in lst if "equip_with_user" in e]
clr = [e for e in lst if "equip_id" in e and "build_slot" in e]
check("场景5 入包元素数=2", len(pack) == 2, "入包=%d" % len(pack))
check("场景5 清卡片元素数=2", len(clr) == 2, "清卡片=%d" % len(clr))
check("场景5 清卡片槽号有效", all(e["build_slot"] in (1, 3) for e in clr),
      "slots=%s" % [e.get("build_slot") for e in clr])

print("-" * 60)
print("全部通过" if not FAIL else "失败 %d 条：%s" % (len(FAIL), FAIL))
sys.exit(1 if FAIL else 0)
