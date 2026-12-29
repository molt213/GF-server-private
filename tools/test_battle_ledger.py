"""战斗账本单测（只读运行：把 state.mutate 换成内存实现，不碰真 L1）。

覆盖 verifier 指定项「Mission/teamMove 服务端记账：扣行动点数并维护每回合
AP 账本，队伍点位/AP 落 L1」：
  startMission  → ap=2 / turn=1 / 点位=落位点，L1 记录写入
  teamMove #1   → ap=1，spot_act_info 行与 _BATTLE.spot_id 都改到目标点
  teamMove #2   → ap=0
  teamMove #3   → 点数不足：返回 {}（不回 ap 键），账本不动
  startTurn     → turn=2 / ap 补满 2
  abortMission  → L1 记录删除、内存账本复位

用法：python tools/test_battle_ledger.py
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).absolute().parent))
from test_isolation import require_isolated_root
from test_copy_runtime import enter_copy

enter_copy(require_isolated_root())

import state  # noqa: E402

# ---- 把落盘换成内存：真 L1 一个字节都不动 -------------------------------
_L1 = {}
NOTES = []


def _fake_mutate(fn, note=""):
    result = fn(_L1)
    NOTES.append(note)
    return result


state.mutate = _fake_mutate

import handlers  # noqa: E402  （必须在 patch 之后导入，属性查找在调用时）

FAIL = []


def check(name, cond, extra=""):
    print("%-46s %s%s" % (name, "OK" if cond else "**FAIL**",
                          ("  " + extra) if extra else ""))
    if not cond:
        FAIL.append(name)


def rec(mid):
    """扁平记录：mission_act_info 的值本身就是记录（客户端 ctor 直接吃它）。"""
    d = _L1.get("mission_act_info")
    if isinstance(d, dict) and str(d.get("mission_id")) == str(mid):
        return d
    return None


print("== startMission (mission 151, 落位 97253) ==")
r = handlers.dispatch("Mission/startMission", "u1",
                      {"mission_id": 151,
                       "spots": [{"spot_id": 97253, "team_id": 1}],
                       "squad_spots": [], "sangvis_spots": [],
                       "vehicle_spots": [], "ally_spots": [],
                       "mission_ally_spots": [], "ally_id": 1})
check("startMission 响应 ap == 2", r.get("ap") == 2, "ap=%r" % r.get("ap"))
check("startMission 回全图 night_spots(24)", len(r.get("night_spots") or []) == 24,
      "n=%d" % len(r.get("night_spots") or []))
e = rec(151)
check("L1 记录已写(扁平 dict)", isinstance(e, dict))
if isinstance(e, dict):
    check("L1 turn == '1'", e.get("turn") == "1", "turn=%r" % e.get("turn"))
    check("L1 ap == '2'", e.get("ap") == "2", "ap=%r" % e.get("ap"))
    check("L1 spot_id == '97253'", e.get("spot_id") == "97253",
          "spot_id=%r" % e.get("spot_id"))
    check("L1 spot_act_info 是真数组（不是字符串）",
          isinstance(e.get("spot_act_info"), list)
          and e["spot_act_info"][0]["spot_id"] == 97253)

print("== teamMove 97253 -> 97255 ==")
r = handlers.dispatch("Mission/teamMove", "u1",
                      {"person_type": 1, "person_id": 1, "from_spot_id": 97253,
                       "to_spot_id": 97255, "move_type": 1})
check("teamMove 响应 ap == 1", r.get("ap") == 1, "resp=%r" % r)
e = rec(151)
check("L1 ap == '1'", isinstance(e, dict) and e.get("ap") == "1")
check("L1 spot_id 跟到 '97255'",
      isinstance(e, dict) and e.get("spot_id") == "97255",
      "spot_id=%r" % (e or {}).get("spot_id"))
check("spot_act_info 行 spot_id 也改了",
      isinstance(e, dict) and e["spot_act_info"][0]["spot_id"] == 97255)
check("_BATTLE.spot_id 跟到 97255", handlers._BATTLE.get("spot_id") == 97255)

print("== teamMove 97255 -> 97257（第二次）==")
r = handlers.dispatch("Mission/teamMove", "u1",
                      {"person_type": 1, "person_id": 1, "from_spot_id": 97255,
                       "to_spot_id": 97257, "move_type": 1})
check("teamMove 响应 ap == 0", r.get("ap") == 0, "resp=%r" % r)
check("L1 ap == '0'", (rec(151) or {}).get("ap") == "0")

print("== teamMove 97257 -> 97258（第三次，点数不足）==")
r = handlers.dispatch("Mission/teamMove", "u1",
                      {"person_type": 1, "person_id": 1, "from_spot_id": 97257,
                       "to_spot_id": 97258, "move_type": 1})
check("点数不足返回 {}（不带 ap 键）", r == {}, "resp=%r" % r)
check("账本未动 ap == '0'", (rec(151) or {}).get("ap") == "0")

print("== startTurn ==")
r = handlers.dispatch("Mission/startTurn", "u1", {})
check("startTurn 响应 ap == 2", r.get("ap") == 2, "resp=%r" % r)
e = rec(151)
check("L1 turn == '2'", isinstance(e, dict) and e.get("turn") == "2",
      "turn=%r" % (e or {}).get("turn"))
check("L1 ap 补满 == '2'", isinstance(e, dict) and e.get("ap") == "2")

print("== abortMission ==")
r = handlers.dispatch("Mission/abortMission", "u1", {})
check("abort 后 L1 记录 -> null", _L1.get("mission_act_info") is None)
check("内存账本复位", handlers._BATTLE.get("mission_id") == 0
      and handlers._BATTLE.get("ap") == 2)

print("== _map_spots 抽查（mission 152）==")
sp = handlers._map_spots(152)
check("mission 152 有点位表", len(sp) >= 20, "n=%d" % len(sp))
ids = [s[0] for s in sp]
check("含 97277 / 97279", 97277 in ids and 97279 in ids)

print()
print("变更日志样例:", NOTES[:2])
if FAIL:
    print("FAILED: %d -> %s" % (len(FAIL), FAIL))
    sys.exit(1)
print("ALL PASS")
