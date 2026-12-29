# -*- coding: utf-8 -*-
"""S1 复核：Squad 技能训练端点（真名重挂 + act 行 schema）。

手法沿用 tools/test_fixwiring.py：把 state.mutate 换成内存桩（绝不落盘），
先断言打桩生效，再调用业务函数；只读磁盘（state.load 走真实 l1.json 只读）。

跑法：python tools/_m33verify/s1_squad_skill.py
"""
import json
import sys
import time

from pathlib import Path

sys.path.insert(0, str(Path(__file__).absolute().parents[1]))
from test_isolation import require_isolated_root
from test_copy_runtime import enter_copy

ROOT = require_isolated_root()
enter_copy(ROOT)

import state     # noqa: E402
import handlers  # noqa: E402

NOW = int(time.time())

# ---------------------------------------------------------------- 0) 打桩
D = {}


def fake_mutate(fn, note=""):
    return fn(D)


state.mutate = fake_mutate
assert state.mutate is fake_mutate, "打桩未生效"
assert handlers.state is state, "handlers.state 不是同一模块"
assert handlers.state.mutate is fake_mutate, "handlers 侧看到的是旧 mutate"
print("[0] 打桩生效：state.mutate is fake_mutate，且 handlers.state.mutate 同一函数")

# ------------------------------------------------- 1) 7 个真名注册表核查
REAL = ["Squad/train", "Squad/trainFinish", "Squad/trainGiveUp",
        "Squad/strengthen", "Squad/upSkill", "Squad/finishSkill",
        "Squad/quickSkill"]
ALIAS = ["Squad/SquadTraining", "Squad/SquadTrainFinish",
         "Squad/SquadStrengthen", "Squad/SquadUpSkill",
         "Squad/SquadFinishSkill"]

print("\n[1] 注册表 HANDLERS 核查（handlers.HANDLERS 实际内容）")
for n in REAL:
    fn = handlers.HANDLERS.get(n)
    print("  真名 %-22s -> %s" % (n, getattr(fn, "__name__", None)))
    assert fn is not None, "真名未注册：%s" % n
    assert fn.__module__ == "handlers", "非 handlers 内函数：%s" % n
for n in ALIAS:
    fn = handlers.HANDLERS.get(n)
    print("  别名 %-22s -> %s" % (n, getattr(fn, "__name__", None)))
    assert fn is not None, "别名未注册：%s" % n

# 同一真名是否被后注册覆盖 / 是否有未注册兜底
for n in REAL:
    assert handlers.HANDLERS[n] is not None
print("  dispatch 命中检查：",
      {n: (handlers.HANDLERS.get(n) is not None) for n in REAL})

# ------------------------------------------------ 2) upSkill 干跑（样例载荷）
# 真实 l1.json 里 squad 38475 存在（squad_id=4, skill1=7, skill2=6, skill3=6）
D.clear()
D.update({
    "user_info": {"id": "2184747"},
    "squad_with_user_info": {"38475": {
        "id": "38475", "user_id": "2184747", "squad_id": "4",
        "squad_exp": "15001000", "squad_level": "100",
        "skill1": "7", "skill2": "6", "skill3": "6"}},
    "squad_skill_act_info": {},
    "squad_train_act_info": [],
    "item_with_user_info": [],
})

PAY = {"squad_with_user_id": 38475, "skill_slot": 1, "skill": 1,
       "if_quick": False, "to_level": 7}
print("\n[2] 干跑 Squad/upSkill 载荷=%s" % json.dumps(PAY))
resp = handlers.squad_up_skill("2184747", PAY)
acts = D["squad_skill_act_info"]
print("  squad_skill_act_info =", json.dumps(acts, ensure_ascii=False))
row = acts.get("1")
assert row is not None, "act 行没落在键 '1' 下：%s" % list(acts.keys())
keys = set(row.keys())
print("  行键集合 =", sorted(keys))
assert keys == {"id", "slot", "endTime", "skill"}, "键名不符：%s" % sorted(keys)
legacy = {"skill_slot", "start_time", "to_level"} & keys
assert not legacy, "残留旧键名：%s" % legacy
print("  行内容 =", json.dumps(row, ensure_ascii=False))
assert str(row["id"]) == "38475", row["id"]
assert int(row["slot"]) == 1, row["slot"]
assert int(row["skill"]) == 1, row["skill"]
assert isinstance(row["endTime"], str) and row["endTime"].isdigit(), row["endTime"]
assert abs(int(row["endTime"]) - NOW) < 5, row["endTime"]
print("  技能等级：skill1 =", D["squad_with_user_info"]["38475"]["skill1"])
assert D["squad_with_user_info"]["38475"]["skill1"] == "7"
print("  响应键：", sorted(resp.keys()))
print("  resp skill_slot=%s to_level=%s" % (resp.get("skill_slot"), resp.get("to_level")))
assert resp.get("skill_slot") == 1 and resp.get("to_level") == 7

# ---------------------------------- 3) 登录/领取 finishSkill 0 基兜底
print("\n[3] Squad/finishSkill 0 基请求兜底（实抓 skill_slot=0，act 键是 '1'）")
assert acts, "前置：act 行应存在"
resp2 = handlers.squad_finish_skill("2184747", {"skill_slot": 0})
print("  squad_skill_act_info =", json.dumps(D["squad_skill_act_info"], ensure_ascii=False))
assert D["squad_skill_act_info"] == {}, "0 基请求未清掉 act（会无限重发）"
print("  -> 0 基请求清掉第一条，act 表已空")

# 精确命中路径
D["squad_skill_act_info"] = {"1": {"id": "38475", "slot": 1,
                                   "endTime": str(NOW), "skill": 1}}
handlers.squad_finish_skill("2184747", {"skill_slot": 1})
print("  精确命中 skill_slot=1 后：", json.dumps(D["squad_skill_act_info"], ensure_ascii=False))
assert D["squad_skill_act_info"] == {}
# 空表不炸
print("  空表调用：", handlers.squad_finish_skill("2184747", {"skill_slot": 0}) is not None)

# ------------------------------------------ 4) train / trainFinish 0 基兜底
print("\n[4] Squad/train + Squad/trainFinish 0 基兜底")
D["item_with_user_info"] = [{"id": "1", "item_id": "9", "number": "10"}]
r = handlers.squad_training("2184747", {"squad_with_user_id": 38475, "num": 1})
print("  train 后 squad_train_act_info =",
      json.dumps(D["squad_train_act_info"], ensure_ascii=False))
print("  报告书余量 =", D["item_with_user_info"][0]["number"],
      " squad_exp =", D["squad_with_user_info"]["38475"]["squad_exp"])
assert len(D["squad_train_act_info"]) == 1
trow = D["squad_train_act_info"][0]
assert str(trow.get("slot")) == "1", trow
handlers.squad_train_finish("2184747", {"train_slot": 0})
print("  trainFinish(train_slot=0) 后 =",
      json.dumps(D["squad_train_act_info"], ensure_ascii=False))
assert D["squad_train_act_info"] == [], "trainFinish 0 基未清掉行"
# 别名 trainGiveUp 同一函数
assert handlers.HANDLERS["Squad/trainGiveUp"] is handlers.HANDLERS["Squad/trainFinish"]
print("  trainGiveUp / trainFinish 同一 handler：True")

# ------------------------------------------ 5) 未实现端点兜底行为
print("\n[5] 未实现端点（Squad/quickFix 等）当前行为")
for n in ["Squad/quickFix", "Squad/fixFinish", "Squad/dataChange",
          "Squad/addSquad", "Squad/researchUp", "Squad/cancelUpStart"]:
    print("  %-22s in HANDLERS = %s" % (n, n in handlers.HANDLERS))
assert "Squad/quickFix" not in handlers.HANDLERS
assert handlers.dispatch("Squad/quickFix", "u", {}) is None
print("  dispatch('Squad/quickFix', ...) -> None  => gfserver 回 {'gfserver_unhandled': key}")
print("\nALL ASSERTIONS PASSED")
