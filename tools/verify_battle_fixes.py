"""行为验证：2026-11-21 三处战斗/回归修复。

1. `_settle_spot_capture` 不再把「守军还在」的点判成己方
   —— 「走到敌方指挥部就自动结算胜利」的根因。
2. `_returnback_due` 不再给官方存档（`return_back_event=0`）凭空点亮回归活动
   —— 用户报「官方账号没有回归活动，导入存档却显示有」。
3. `_mission_rank` 的 S 评价不再要求银牌条件
   —— 官方 L1 2431 行实证 rank 与 medal4 独立。

用法（仓库根）：python -I -X utf8 tools/verify_battle_fixes.py
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).absolute().parent))
from test_isolation import require_isolated_root
from test_copy_runtime import enter_copy

enter_copy(require_isolated_root())

import handlers as h

FAIL = []


def check(name, cond, detail=""):
    print("%-5s %-52s %s" % ("ok" if cond else "FAIL", name, detail))
    if not cond:
        FAIL.append(name)


# ---- 1. 占点：守军还在不占领 -------------------------------------------
h._BATTLE.clear()
h._BATTLE.update({
    "mission_id": 1, "turn": 1, "belong": None, "captured_spots": [],
    "spot_act_info": [
        {"spot_id": 7, "team_id": 1, "enemy_team_id": 9120301, "belong": 2},
    ],
})
changed = h._settle_spot_capture(1)
row = h._BATTLE["spot_act_info"][0]
check("守军还在 → 不记占领", changed == [], "changed=%s" % changed)
check("守军还在 → belong 保持敌方", h._spot_row_belong(row.get("belong")) == 2,
      "belong=%s" % row.get("belong"))
check("守军还在 → captured_spots 为空",
      h._BATTLE.get("captured_spots") == [],
      "captured=%s" % h._BATTLE.get("captured_spots"))

# 清敌后（battleFinish 把 enemy_team_id 清零）才允许占领
h._BATTLE.clear()
h._BATTLE.update({
    "mission_id": 1, "turn": 1, "belong": None, "captured_spots": [],
    "spot_act_info": [
        {"spot_id": 7, "team_id": 1, "enemy_team_id": 0, "belong": 2},
    ],
})
changed = h._settle_spot_capture(1)
check("清敌后 → 正常占领", changed == [7], "changed=%s" % changed)
check("清敌后 → belong=1",
      h._spot_row_belong(h._BATTLE["spot_act_info"][0].get("belong")) == 1,
      "belong=%s" % h._BATTLE["spot_act_info"][0].get("belong"))

# ---- 2. 回归活动：官方存档不点亮 ---------------------------------------
off = {"returnback_event_info": {"return_back_event": 0, "invite_event": 0}}
check("官方存档 event=0 → 不点亮", h._returnback_due(off) is False,
      "due=%s" % h._returnback_due(off))
h.settle_returnback_init(off)
check("官方存档 settle 后仍为 0",
      off["returnback_event_info"]["return_back_event"] == 0,
      "event=%s" % off["returnback_event_info"]["return_back_event"])

on = {"returnback_event_info": {"return_back_event": 1,
                                "rt_start_time": 1790000000}}
check("本服点亮过 event=1 → 触发关闭", h._returnback_due(on) is True,
      "due=%s" % h._returnback_due(on))
h.settle_returnback_init(on)
check("本服点亮过 → settle 关掉",
      on["returnback_event_info"]["return_back_event"] == 0,
      "event=%s" % on["returnback_event_info"]["return_back_event"])

# ---- 3. 评级：银牌不再是 S 的条件 -------------------------------------
r5 = h._mission_rank(1, {"gundie_num": 0, "enemydie_num": 9999, "turn": 1})
check("零阵亡+达标+无银牌 → S(5)", r5 == 5, "rank=%s" % r5)
r4 = h._mission_rank(1, {"gundie_num": 1, "enemydie_num": 0, "turn": 99})
check("有阵亡 → B(3)（expect_gun=0 是不限制）", r4 == 3, "rank=%s" % r4)

# ---- 4. 经验基数 = exp_parameter × 10 ---------------------------------
# 依据：PC `AutoMissionInfo::GetExpectedTeamExp`(0x18258BA80) 的
# `mulss xmm0, xmm12`，xmm12 = 10.0f（0x183940A84）；官方存档平均单关
# 经验 440~706，主线 exp_parameter 12~60 → ×10 = 120~600 同量级。
ep = h._mi_int(h._mission_row(5) or {}, "exp_parameter")
exp5 = h._mission_exp(5, {})
want = ep * 10 * h._mission_exp_multiplier()
check("1-1 经验 = exp_parameter×10（=120）", exp5["user_exp"] == want,
      "exp_parameter=%s → user_exp=%s（期望 %s）"
      % (ep, exp5["user_exp"], want))
check("1-1 逐枪经验与指挥官同基数", exp5["gun_exp"] == exp5["user_exp"],
      "gun_exp=%s" % exp5["gun_exp"])
check("全局经验 = 指挥官经验×50%", exp5["free_exp"] == exp5["user_exp"] // 2,
      "free_exp=%s" % exp5["free_exp"])

# ---- 5. 占领变化不丢：pending_spot_change ------------------------------
# 客户端只在 `Mission/startTurn` 里走 `MissionAction::ReadChangeSpot`
# （增量），不重读全量 spot_act_info；teamMove/battleFinish 的响应不解析
# 归属。所以 battleFinish 里清敌后变 belong=1 的点必须攒到下一次 startTurn。
h._BATTLE.clear()
h._BATTLE.update({
    "mission_id": 1, "turn": 1, "belong": None, "captured_spots": [],
    "pending_spot_change": [],
    "spot_act_info": [
        {"spot_id": 7, "team_id": 1, "enemy_team_id": 0, "belong": 2},
    ],
})
h._settle_spot_capture(1)
check("占领后记进 pending", h._BATTLE.get("pending_spot_change") == [7],
      "pending=%s" % h._BATTLE.get("pending_spot_change"))
again = h._settle_spot_capture(1)
check("下一回合 changed 为空、pending 仍保留",
      again == [] and h._BATTLE.get("pending_spot_change") == [7],
      "changed=%s pending=%s" % (again, h._BATTLE.get("pending_spot_change")))
raw = h._spot_change_for([7])
parsed = json.loads(raw) if raw else []
check("new_spot_change 是「装着 JSON 的字符串」", isinstance(raw, str)
      and bool(parsed),
      "type=%s raw=%.60s" % (type(raw).__name__, raw))
check("行按字段名给值（spot_id/belong/change_belong）",
      parsed and parsed[0].get("spot_id") == 7
      and parsed[0].get("belong") == 1
      and parsed[0].get("change_belong") == 1,
      "row=%s" % (parsed[0] if parsed else None))
check("无变化 → 空串（调用方必须整键省略，不能发 []/\"\"）",
      h._spot_change_for([]) == "", "val=%r" % h._spot_change_for([]))
_pc = {}
h._put_spot_change(_pc, [])
check("_put_spot_change 无变化不放键", "new_spot_change" not in _pc,
      "keys=%s" % list(_pc))
h._put_spot_change(_pc, [7])
check("_put_spot_change 有变化放字符串",
      isinstance(_pc.get("new_spot_change"), str),
      "type=%s" % type(_pc.get("new_spot_change")).__name__)

# ---- 6. 银星 = 占领所有据点（medal_type_silver 空串不是「无条件」）------
# 游戏内文本 MISSIONSELECTION,40111「占领所有据点」/40110「银星勋章」；
# 官方 1-1 存档 medal4=1，而 1-1 的 medal_type_silver 恰好是空串。
# 归属判定走 `_battle_belong()`（以 STC 5002 为初值，由 _settle_spot_capture
# 写回），所以这里直接给运行时归属表。
h._BATTLE.clear()
h._BATTLE.update({
    "mission_id": 5, "belong": {88: 1, 89: 1, 90: 1, 91: 1},
    "spot_act_info": [
        {"spot_id": s, "team_id": 0, "enemy_team_id": 0, "belong": 1}
        for s in (88, 89, 90, 91)
    ],
})
check("1-1 四点全归我方 → 银星达成", h._mission_silver_ok(5, {}) is True,
      "silver=%s" % h._mission_silver_ok(5, {}))
h._BATTLE["belong"][89] = 3
check("1-1 漏一个中立点 → 银星未达成",
      h._mission_silver_ok(5, {}) is False,
      "silver=%s" % h._mission_silver_ok(5, {}))

# ---- 7. expect_enemy_die_num > 98 是哨兵（不要求击杀数）-----------------
# mission 116 的 expect_enemy_die_num=99、expect_turn=9：零击杀零阵亡
# 1 回合通关也应给 S（旧实现要杀 99 个，永远拿不到）。
row116 = h._mission_row(116) or {}
check("mission 116 的 expect_enemy_die_num 确实是 99",
      h._mi_int(row116, "expect_enemy_die_num") == 99,
      "val=%s" % h._mi_int(row116, "expect_enemy_die_num"))
r = h._mission_rank(116, {"gundie_num": 0, "enemydie_num": 0, "turn": 1})
check("击杀数 0 但哨兵 99 → 仍给 S(5)", r == 5, "rank=%s" % r)

# ---- 8. 纯 win_spot 关必须补 win_type（否则客户端永远不判胜）-----------
# 反汇编依据：CheckAllWinType(0x22b5ecc) 只判 useWinStep / win_type / lose_type，
# 没有 win_spot 分支；winSpotId 只在 RefreshUI→CheckWinTarget 里画目标标记。
wt = h._synthesize_win_type(5, 91)
row_wt = h._win_type_row(wt) if wt else None
check("1-1（win_spot=91,type=1）→ 合成 win_type='1'", wt == "1",
      "win_type=%r" % wt)
check("合成的条件在 5073 里是 1102:1（所有 type=1 点归我方）",
      h._mi_int(row_wt or {}, "type") == 1102
      and h._mi_str(row_wt or {}, "arguments") == "1",
      "type=%s args=%s" % (h._mi_int(row_wt or {}, "type"),
                           h._mi_str(row_wt or {}, "arguments")))
# 有 win_type 的关卡不能被动：不再合成
check("有 win_type 的关不合成（mission 125 原值 '1'）",
      h._synthesize_win_type(125, 0) == "",
      "synthesized=%r" % h._synthesize_win_type(125, 0))

# ---- 9. 1207 = 建筑达成（args 是 building_id，不是敌队/点位 id）----------
# 实证：5073 里 1207 的全部参数（331402 等）都能在 map_buildings.json 的
# building_id 里查到（331402 → 图 10307 / 点位 80084），5002 的 61,294 个
# 点位全表查无；5015 该族 is_destroy 全 '0' ⇒ 非摧毁语义。
row1207 = h._win_type_row("331401") or {}
check("5073 331401 确实是 1207",
      h._mi_int(row1207, "type") == 1207,
      "type=%s args=%s" % (h._mi_int(row1207, "type"),
                           h._mi_str(row1207, "arguments")))
h._BATTLE.clear()
h._BATTLE.update({
    "mission_id": 10307,
    "belong": {80082: 1, 80084: 1, 80089: 3},
})
check("1207 两栋建筑归我方 → 达成",
      h._win_type_check(row1207, "win", 10307) is True,
      "val=%s" % (h._win_type_check(row1207, "win", 10307),))
h._BATTLE["belong"][80082] = 3
check("1207 漏一栋 → 未达成",
      h._win_type_check(row1207, "win", 10307) is False,
      "val=%s" % (h._win_type_check(row1207, "win", 10307),))

row1205 = h._win_type_row("335401") or {}
check("5073 335401 是 1205（建筑族，阈值为 0）",
      h._mi_int(row1205, "type") == 1205,
      "type=%s args=%s" % (h._mi_int(row1205, "type"),
                           h._mi_str(row1205, "arguments")))
h._BATTLE.clear()
h._BATTLE.update({"mission_id": 10347, "belong": {13179: 1}})
check("1205 建筑归我方 → 达成",
      h._win_type_check(row1205, "win", 10347) is True,
      "val=%s" % (h._win_type_check(row1205, "win", 10347),))
h._BATTLE["belong"][13179] = 3
check("1205 建筑未归我方 → 未达成",
      h._win_type_check(row1205, "win", 10347) is False,
      "val=%s" % (h._win_type_check(row1205, "win", 10347),))

print("-" * 62)
print("全部通过" if not FAIL else "失败 %d 条：%s" % (len(FAIL), FAIL))
sys.exit(1 if FAIL else 0)
