# -*- coding: utf-8 -*-
"""S13 复核：Squad 族延后端点「未实现」声明核查（只读 + 内存打桩）。

手法沿用 tools/test_fixwiring.py：state.mutate 换内存桩，先断言打桩生效再调用。
本脚本只做三件事：
  1) 打印 HANDLERS 里所有 Squad/ 前缀的注册项（真实注册表内容）；
  2) 逐个查 13 个延后端点是否已注册；
  3) 对未注册的走 handlers.dispatch，确认返回 None（= gfserver.py 的未注册兜底路径）。
不落盘、不发网络请求。

跑法：python tools/_m33verify/s13_defer_survey.py
"""
import json
import sys

from pathlib import Path

sys.path.insert(0, str(Path(__file__).absolute().parents[1]))
from test_isolation import require_isolated_root
from test_copy_runtime import enter_copy

ROOT = require_isolated_root()
enter_copy(ROOT)

import state     # noqa: E402
import handlers  # noqa: E402

# ---------------------------------------------------------------- 0) 打桩
D = {}


def fake_mutate(fn, note=""):
    return fn(D)


state.mutate = fake_mutate
assert state.mutate is fake_mutate, "打桩未生效"
assert handlers.state is state, "handlers.state 不是同一模块"
assert handlers.state.mutate is fake_mutate, "handlers 侧看到的是旧 mutate"
print("[0] 打桩生效：state.mutate is fake_mutate（内存，不落盘）")

# ------------------------------------------- 1) 全部 Squad/ 注册项
print("\n[1] HANDLERS 中所有 Squad/ 前缀注册项：")
sq = sorted(k for k in handlers.HANDLERS if k.startswith("Squad/"))
for k in sq:
    print("   %-28s -> %s" % (k, handlers.HANDLERS[k].__name__))
print("   共 %d 条" % len(sq))

# ------------------------------------------- 2) 13 个延后端点逐个查
DEFERRED = ["Squad/researchUp", "Squad/quickFix", "Squad/fixFinish",
            "Squad/fixSquads", "Squad/addSquad", "Squad/upSquadStar",
            "Squad/startUpStart", "Squad/cancelUpStart",
            "Squad/finishUpStart", "Squad/speedUpStar",
            "Squad/addSquadProgress", "Squad/addUpStartProgress",
            "Squad/dataChange"]
print("\n[2] 13 个延后端点注册状态：")
registered = []
for n in DEFERRED:
    fn = handlers.HANDLERS.get(n)
    print("   %-26s %s" % (n, ("已注册 -> " + fn.__name__) if fn else "未注册"))
    if fn:
        registered.append(n)
print("   已注册 %d / 13" % len(registered))

# ------------------------------------------- 3) dispatch 实测（未注册 → None）
print("\n[3] dispatch 实测（未注册端点应回 None → gfserver.py:673-676 兜底）：")
for n in DEFERRED:
    r = handlers.dispatch(n, "u", {})
    if r is None:
        r2 = {"gfserver_unhandled": n}
        print("   %-26s dispatch=None  客户端将收到 %s"
              % (n, json.dumps(r2, ensure_ascii=False)))
    else:
        print("   %-26s dispatch=%r" % (n, r))

# ------------------------------------------- 4) 旧 CamelCase 别名是否存在
print("\n[4] 旧 CamelCase 别名（文档说『旧名保留别名』）实际注册情况：")
for n in ["Squad/SquadTraining", "Squad/SquadTrainFinish", "Squad/SquadUpSkill",
          "Squad/SquadFinishSkill", "Squad/SquadStrengthen",
          "Squad/SquadQuickFix", "Squad/SquadFixFinish", "Squad/SquadFixSquads",
          "Squad/SquadAddSquad", "Squad/SquadUpStar", "Squad/SquadResearchUp",
          "Squad/SquadDataChange", "Squad/SquadQuickSkill"]:
    fn = handlers.HANDLERS.get(n)
    print("   %-28s %s" % (n, fn.__name__ if fn else "未注册"))

# ------------------------------------------- 5) Gun/ 修复族（易混淆项）
print("\n[5] 已注册的 Gun/ 修复族（与 Squad/quickFix、Squad/fixFinish 不同族）：")
for n in ["Gun/quickFix", "Gun/fixFinish", "Gun/fixGuns"]:
    fn = handlers.HANDLERS.get(n)
    print("   %-16s %s" % (n, fn.__name__ if fn else "未注册"))

print("\n[6] 延后端点是否在 l1 中留下任何表结构（用于判断实现成本）：")
l1d = handlers.l1()
for k in ["squad_with_user_info", "squad_skill_act_info", "squad_train_act_info",
          "squad_skill_slot", "squad_data_daily"]:
    v = l1d.get(k)
    t = type(v).__name__
    n = len(v) if isinstance(v, (list, dict)) else "-"
    print("   %-24s type=%s len=%s" % (k, t, n))
