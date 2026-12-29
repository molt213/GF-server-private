# -*- coding: utf-8 -*-
"""S2 复核：Equip/gunEquip 装/卸干跑（state.mutate 打桩，绝不落盘）。

手法沿用 tools/test_fixwiring.py：把 state.mutate 换成内存桩，先确认打桩生效
（并断言桩被真正调用过），再调用业务函数。
"""
import json
import os
import sys
import time

from pathlib import Path

sys.path.insert(0, str(Path(__file__).absolute().parents[1]))
from test_isolation import require_isolated_root
from test_copy_runtime import enter_copy

ROOT = require_isolated_root()
enter_copy(ROOT)

import state          # noqa: E402
import handlers       # noqa: E402
import gfcrypto       # noqa: E402

L1 = str(ROOT / 'server/content/player/l1.json')
CHG = str(ROOT / 'server/content/player/l1.changes.log')


def stat_of(p):
    st = os.stat(p)
    return (st.st_mtime_ns, st.st_size)


before = {p: stat_of(p) for p in (L1, CHG)}

# ---------------------------------------------------------------- ① 路由注册
print("[1] 路由注册")
print("    Equip/gunEquip in handlers.HANDLERS:",
      "Equip/gunEquip" in handlers.HANDLERS)
print("    handler fn:", handlers.HANDLERS.get("Equip/gunEquip"))
import gfserver      # noqa: E402
print("    in gfserver.PLAIN_ACK_ROUTES:",
      "Equip/gunEquip" in gfserver.PLAIN_ACK_ROUTES)
print("    PLAIN_ACK_ROUTES:", sorted(gfserver.PLAIN_ACK_ROUTES))

# ---------------------------------------------------------------- ② 打桩生效
CALLS = []


def fake_mutate(fn, note=""):
    CALLS.append(note)
    return fn(d)


d = {
    "gun_with_user_info": [
        {"id": "111", "gun_id": "1", "equip1": "0", "equip2": "0",
         "equip3": "0", "equip4": "0"},
        {"id": "222", "gun_id": "2", "equip1": "0", "equip2": "0",
         "equip3": "0", "equip4": "0"},
    ],
    "equip_with_user_info": {
        "9001": {"id": "9001", "equip_id": "32", "gun_with_user_id": "0"},
        "9002": {"id": "9002", "equip_id": "72", "gun_with_user_id": "0"},
        "9003": {"id": "9003", "equip_id": "90", "gun_with_user_id": "0"},
    },
}
state.mutate = fake_mutate
assert handlers.state is state, "handlers 与本次 import 的 state 不是同一模块"
assert state.mutate is fake_mutate, "打桩未生效"

# 2026-10-12 G-S2 修复后：找不到枪/装备时 handler 会走 state.log_note 留痕
# （复核建议「至少写一条 l1.changes.log 备注」，见 handlers.equip_gun_equip /
# equip_unequip）。干跑把它一起打桩，否则真 l1.changes.log 会被写——
# [10] 的「不动盘」断言原意是**玩家存档不被改**，不是禁止一切诊断日志。
NOTE_CALLS = []
state.log_note = lambda note: NOTE_CALLS.append(note)


def gun(gid):
    return next(g for g in d["gun_with_user_info"] if g["id"] == gid)


print("\n[2] 打桩生效: handlers.state.mutate is fake_mutate ->",
      handlers.state.mutate is fake_mutate)

# ---------------------------------------------------------------- ③ 装备
print("\n[3] 装装备 if_outfit=1 gun=111 equip=9001 slot=2")
r = handlers.equip_gun_equip("u", {"if_outfit": 1, "gun_with_user_id": 111,
                                   "equip_with_user_id": 9001,
                                   "equip_slot": 2})
print("    return:", repr(r), type(r).__name__)
print("    gun111.equip2 =", gun("111")["equip2"],
      "| equip9001.gun_with_user_id =",
      d["equip_with_user_info"]["9001"]["gun_with_user_id"])
print("    mutate 调用:", CALLS[-1])
assert r == [] and isinstance(r, list)
assert gun("111")["equip2"] == "9001"
assert d["equip_with_user_info"]["9001"]["gun_with_user_id"] == "111"

# ---------------------------------------------------------------- ④ 换装
print("\n[4] 同槽换装 equip=9002（旧 9001 应回仓库）")
r = handlers.equip_gun_equip("u", {"if_outfit": 1, "gun_with_user_id": 111,
                                   "equip_with_user_id": 9002,
                                   "equip_slot": 2})
print("    return:", repr(r))
print("    gun111.equip2 =", gun("111")["equip2"],
      "| 9001.gun_with_user_id =",
      d["equip_with_user_info"]["9001"]["gun_with_user_id"],
      "| 9002.gun_with_user_id =",
      d["equip_with_user_info"]["9002"]["gun_with_user_id"])
assert gun("111")["equip2"] == "9002"
assert d["equip_with_user_info"]["9001"]["gun_with_user_id"] == "0"
assert d["equip_with_user_info"]["9002"]["gun_with_user_id"] == "111"

# ---------------------------------------------------------------- ⑤ 卸下
print("\n[5] 卸下 if_outfit=0 gun=111 equip=9002 slot=2")
r = handlers.equip_gun_equip("u", {"if_outfit": 0, "gun_with_user_id": 111,
                                   "equip_with_user_id": 9002,
                                   "equip_slot": 2})
print("    return:", repr(r))
print("    gun111.equip2 =", gun("111")["equip2"],
      "| 9002.gun_with_user_id =",
      d["equip_with_user_info"]["9002"]["gun_with_user_id"])
assert gun("111")["equip2"] == "0"
assert d["equip_with_user_info"]["9002"]["gun_with_user_id"] == "0"

# ---------------------------------------------------------------- ⑥ 明文 ack
print("\n[6] 响应编码（明文 ack 口径）")
sign = gfserver.LOCAL_SIGN
payload = json.dumps(r, ensure_ascii=False)
plain_body = gfcrypto.encode_bytes(payload, sign)
std_body = "#" + gfcrypto.encode_json_text(payload, sign)
print("    payload =", payload)
print("    明文路径 len =", len(plain_body), "以'#'开头:", plain_body.startswith("#"))
print("    标准路径 len =", len(std_body), "以'#'开头:", std_body.startswith("#"))
back = gfcrypto.decode(plain_body, sign)
print("    明文路径解码 =", back)
print("    标准路径解码 =", gfcrypto.decode(std_body[1:], sign))
assert not plain_body.startswith("#")
assert back == b"[]", back
assert gfcrypto.decode(std_body[1:], sign) == b"[]"   # 解压后同为 []，但带 '#' 前缀

# ---------------------------------------------------------------- ⑦ 边界
print("\n[7] 边界")
CALLS.clear()
r = handlers.equip_gun_equip("u", {"if_outfit": 1, "gun_with_user_id": 999,
                                   "equip_with_user_id": 9003,
                                   "equip_slot": 1})
print("    枪不存在 -> return", repr(r), "| 9003 绑定:",
      d["equip_with_user_info"]["9003"]["gun_with_user_id"])
r = handlers.equip_gun_equip("u", {"if_outfit": 1, "gun_with_user_id": 111,
                                   "equip_with_user_id": 8888,
                                   "equip_slot": 1})
print("    装备不存在 -> return", repr(r), "| gun111.equip1:", gun("111")["equip1"])
# if_outfit=0 但 equip 参数与槽位实际不符（客户端口径外的调用）
gun("111")["equip1"] = "9003"
d["equip_with_user_info"]["9003"]["gun_with_user_id"] = "111"
r = handlers.equip_gun_equip("u", {"if_outfit": 0, "gun_with_user_id": 111,
                                   "equip_with_user_id": 0, "equip_slot": 1})
print("    卸下但 equip=0 -> return", repr(r), "| gun111.equip1:",
      gun("111")["equip1"], "| 9003.gun_with_user_id:",
      d["equip_with_user_info"]["9003"]["gun_with_user_id"])

# ---------------------------------------------------------------- ⑨ 越权绑定
print("\n[9] 同一装备被别枪占用时再装到另一枪")
d["equip_with_user_info"]["9001"]["gun_with_user_id"] = "222"
gun("222")["equip1"] = "9001"
r = handlers.equip_gun_equip("u", {"if_outfit": 1, "gun_with_user_id": 111,
                                   "equip_with_user_id": 9001, "equip_slot": 1})
print("    return:", repr(r), "| gun111.equip1:", gun("111")["equip1"],
      "| gun222.equip1:", gun("222")["equip1"],
      "| 9001.gun_with_user_id:",
      d["equip_with_user_info"]["9001"]["gun_with_user_id"])

# ---------------------------------------------------------------- ⑩ 未落盘
after = {p: stat_of(p) for p in (L1, CHG)}
print("\n[10] 未落盘检查 (mtime_ns, size) 前后一致:",
      {os.path.basename(p): before[p] == after[p] for p in before})
assert before == after, "干跑动了磁盘！"
print("\nOK 全部断言通过；mutate 调用记录：")
for c in CALLS:
    print("   ", c)
