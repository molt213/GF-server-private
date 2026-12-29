"""S6 复核：Dorm/get_data_cell 干跑（内存桩，绝不落盘）。

手法沿用 tools/test_fixwiring.py：sys.path 加 server/tools，
把 state.mutate / state.load / state.log_note 全换成内存桩（log_note 也会写盘，
必须一起桩掉），先断言打桩生效，再调用 handlers.dorm_get_data_cell。
"""
import copy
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

import state  # noqa: E402
import handlers  # noqa: E402
import gfserver  # noqa: E402

UID = gfserver.account_uid()   # 跟随当前存档 uid（与 gfserver 会话签发一致）

L1 = str(ROOT / 'server/content/player/l1.json')
LOG = str(ROOT / 'server/content/player/l1.changes.log')

st_before = (os.path.getsize(L1), os.path.getmtime(L1))
lg_before = (os.path.getsize(LOG), os.path.getmtime(LOG))

NOW = int(time.time())
D = {}  # 当前干跑用 L1


def fake_mutate(fn, note=""):
    return fn(D)


def fake_load():
    return D


def fake_log_note(note):
    CALLS["log_note"].append(note)


CALLS = {"log_note": []}
state.mutate = fake_mutate
state.load = fake_load
state.log_note = fake_log_note
handlers.state = state  # handlers 里是 import state，同一模块对象

# --- 打桩生效自证 --------------------------------------------------------
probe = {"k": 0}
state.mutate(lambda d: d.__setitem__("k", 1), "probe")
assert probe["k"] == 0, "打桩未生效：真实 mutate 被调用"
assert state.mutate is fake_mutate and state.load is fake_load
assert state.load() is D
print("[stub] state.mutate/load/log_note 均为内存桩；真实落盘未触发")


def fresh(items):
    D.clear()
    D["user_info"] = {"id": UID, "user_id": UID}
    D["item_with_user_info"] = copy.deepcopy(items)
    CALLS["log_note"] = []


def row(iid):
    for it in D["item_with_user_info"]:
        if str(it.get("item_id")) == str(iid):
            return it
    return None


def call():
    r = handlers.dorm_get_data_cell(UID, {})
    return r


print("\n=== 0) 常量口径 ===")
print("DATA_CELL_UNIT_SEC=%d (7.36h=%d)  RAW=%s  PURE=%s"
      % (handlers.DATA_CELL_UNIT_SEC, int(7.36 * 3600),
         handlers.DATA_CELL_RAW, handlers.DATA_CELL_PURE))
print("每周期产量/暂存上限: 14 -> %d/%d ; 15 -> %d/%d"
      % (handlers.DATA_CELL_RAW[1], handlers.DATA_CELL_RAW[2],
         handlers.DATA_CELL_PURE[1], handlers.DATA_CELL_PURE[2]))

print("\n=== 1) 旧档 last_recover_time=0 → 首次收取应满 450/180 ===")
fresh([{"item_id": "14", "number": "0", "last_recover_time": "0"},
       {"item_id": "15", "number": "0", "last_recover_time": "0"}])
r1 = call()
print("resp1:", json.dumps(r1, ensure_ascii=False))
print("rows1:", json.dumps(D["item_with_user_info"], ensure_ascii=False))
print("log_note:", CALLS["log_note"])
assert r1["base_cell"] == 450 and r1["senior_cell"] == 180, r1
assert r1["surplus_datacell"] == {"base": 0, "senior": 0}, r1
assert row("14")["number"] == "450" and row("15")["number"] == "180"
assert abs(int(row("14")["last_recover_time"]) - NOW) <= 2

print("\n=== 2) 紧接着再跑一次 → 零收益、时钟不变语义 ===")
r2 = call()
print("resp2:", json.dumps(r2, ensure_ascii=False))
print("rows2:", json.dumps(D["item_with_user_info"], ensure_ascii=False))
assert r2 == {"base_cell": 0, "senior_cell": 0,
              "surplus_datacell": {"base": 0, "senior": 0}}, r2
assert row("14")["number"] == "450" and row("15")["number"] == "180"

print("\n=== 3) 缺行 → 自动建行（形状对比官方档） ===")
fresh([{"id": "1", "item_id": "4", "number": "10"}])
r3 = call()
print("resp3:", json.dumps(r3, ensure_ascii=False))
print("rows3:", json.dumps(D["item_with_user_info"], ensure_ascii=False))
assert r3["base_cell"] == 450 and r3["senior_cell"] == 180, r3
assert "id" not in row("14"), "新建行带 id 会与官方档形状不一致"

print("\n=== 4) 部分累积：base = now - 3 周期 → 3*50=150 / 3*20=60 ===")
fresh([{"item_id": "14", "number": "0",
        "last_recover_time": str(NOW - 3 * handlers.DATA_CELL_UNIT_SEC)},
       {"item_id": "15", "number": "0",
        "last_recover_time": str(NOW - 3 * handlers.DATA_CELL_UNIT_SEC)}])
r4 = call()
print("resp4:", json.dumps(r4, ensure_ascii=False), "rows:",
      row("14")["number"], row("15")["number"])
assert r4["base_cell"] == 150 and r4["senior_cell"] == 60, r4

print("\n=== 5) 枢纽暂存封顶：base 很久以前 → 仍只 450/180 ===")
fresh([{"item_id": "14", "number": "0", "last_recover_time": "1"},
       {"item_id": "15", "number": "0", "last_recover_time": "1"}])
r5 = call()
print("resp5:", json.dumps(r5, ensure_ascii=False))
assert r5["base_cell"] == 450 and r5["senior_cell"] == 180, r5

print("\n=== 6) 仓库封顶 4000/1600：number=3900 + 满缓冲 450 → 只进 100，surplus=350 ===")
fresh([{"item_id": "14", "number": "3900", "last_recover_time": "0"},
       {"item_id": "15", "number": "1590", "last_recover_time": "0"}])
r6 = call()
print("resp6:", json.dumps(r6, ensure_ascii=False),
      "rows:", row("14")["number"], row("15")["number"])
assert r6["base_cell"] == 100 and r6["surplus_datacell"]["base"] == 350, r6
assert r6["senior_cell"] == 10 and r6["surplus_datacell"]["senior"] == 170, r6
assert row("14")["number"] == "4000" and row("15")["number"] == "1600"

print("\n=== 7) 仓库已满（4000）再收 → 收益 0、surplus 450；紧接着再收 ===")
fresh([{"item_id": "14", "number": "4000", "last_recover_time": "0"},
       {"item_id": "15", "number": "1600", "last_recover_time": "0"}])
r7a = call()
print("resp7a:", json.dumps(r7a, ensure_ascii=False))
r7b = call()
print("resp7b(紧接着):", json.dumps(r7b, ensure_ascii=False),
      "时钟:", row("14")["last_recover_time"])
r7c = call()  # 再等一会也一样
print("resp7c:", json.dumps(r7c, ensure_ascii=False))

print("\n=== 8) 时钟倒退（base 在未来）行为 ===")
fresh([{"item_id": "14", "number": "0", "last_recover_time": str(NOW + 99999)},
       {"item_id": "15", "number": "0", "last_recover_time": str(NOW + 99999)}])
r8 = call()
print("resp8:", json.dumps(r8, ensure_ascii=False),
      "时钟被改回:", row("14")["last_recover_time"], "(now=%d)" % NOW)

print("\n=== 9) 非整数/异常 number 容错 ===")
fresh([{"item_id": "14", "number": "", "last_recover_time": "0"},
       {"item_id": "15", "number": None, "last_recover_time": "0"}])
try:
    r9 = call()
    print("resp9:", json.dumps(r9, ensure_ascii=False))
except Exception as e:
    print("resp9 EXC:", type(e).__name__, e)

st_after = (os.path.getsize(L1), os.path.getmtime(L1))
lg_after = (os.path.getsize(LOG), os.path.getmtime(LOG))
print("\n[disk] l1.json before=%s after=%s ; changes.log before=%s after=%s"
      % (st_before, st_after, lg_before, lg_after))
assert st_before == st_after and lg_before == lg_after, "干跑写盘了！"
print("OK 全部断言通过（含不落盘自证）")
