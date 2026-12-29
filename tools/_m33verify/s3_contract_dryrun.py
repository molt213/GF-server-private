"""S3 复核：誓约（Gun/contract）干跑。

只读：以真 l1.json 为内存 fixture（deepcopy），把 state.mutate/load 换成内存桩，
state.save 换成抛异常的哨兵——若任何代码试图落盘立即炸出来。
跑完对比 l1.json 的字节与 mtime，证明零写入。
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

import state      # noqa: E402
import handlers   # noqa: E402

L1 = state.L1_FILE
_before_bytes = L1.read_bytes()
_before_mtime = os.path.getmtime(L1)

# ---------------------------------------------------------------- 打桩
d = copy.deepcopy(json.loads(_before_bytes.decode("utf-8")))   # 真档只读入内存
_calls = {"mutate": 0}


def fake_mutate(fn, note=""):
    _calls["mutate"] += 1
    return fn(d)


def fake_load():
    return d


def boom(*a, **k):
    raise AssertionError("禁止落盘：有代码调用了 state.save")


state.mutate = fake_mutate
state.load = fake_load
state.save = boom
# G-S3 修复后：无戒指/库存 0 时 handler 会 state.log_note 留痕（复核建议），
# 为守住本脚本「只读真档」的原意，把它一并打桩（真 l1.changes.log 不该被干跑写）。
NOTE_CALLS = []
state.log_note = lambda note: NOTE_CALLS.append(note)

# 打桩生效自检（handler 通过 handlers.state 引用同一模块对象）
assert handlers.state.mutate is fake_mutate, "state.mutate 桩未生效"
assert handlers.state.load is fake_load, "state.load 桩未生效"

NOW = int(time.time())

guns = d["gun_with_user_info"]
items = d["item_with_user_info"]
by_id = {str(g["id"]): g for g in guns}


def item7():
    for it in items:
        if str(it.get("item_id")) == "7":
            return it
    return None


def snap(gid):
    g = by_id[gid]
    i = item7()
    return {"soul_bond": g.get("soul_bond"), "soul_bond_time": g.get("soul_bond_time"),
            "favor_toplimit": g.get("favor_toplimit"), "favor": g.get("favor"),
            "item7": i.get("number") if i else None}


print("=== 基线 ===")
print("item7 row:", item7())
print("l1 md5 pre:", __import__("hashlib").md5(_before_bytes).hexdigest())

# ---------------------------------------------------------------- 1) 正常契约
# 选一把 soul_bond=0、favor_toplimit=1000000 的枪（真档数据）
target = next(g for g in guns
              if str(g.get("soul_bond")) == "0"
              and str(g.get("favor_toplimit")) == "1000000")
gid = str(target["id"])
print("\n=== 1) 正常契约 gun=%s ===" % gid)
print("before:", snap(gid))
resp = handlers.gun_contract("u", {"gun_with_user_id": gid})
print("after :", snap(gid))
print("resp keys:", sorted(resp.keys()), "n_guns=%d" % len(resp["gun_with_user_info"]))
t = by_id[gid]
assert t["soul_bond"] == "1", "soul_bond 未置 1"
assert abs(int(t["soul_bond_time"]) - NOW) < 5, "soul_bond_time 未置 now"
assert t["favor_toplimit"] == "2000000", "favor_toplimit 未翻倍: %r" % t["favor_toplimit"]
assert item7()["number"] == "4", "戒指未扣 1: %r" % item7()["number"]

# ---------------------------------------------------------------- 2) 重复契约（幂等性）
print("\n=== 2) 对同一把已誓约枪再发一次契约 ===")
print("before:", snap(gid))
resp2 = handlers.gun_contract("u", {"gun_with_user_id": gid})
print("after :", snap(gid))
print("resp2 keys:", sorted(resp2.keys()))

# ---------------------------------------------------------------- 3) 无戒指（item7 行整行不存在）
gid2 = str(next(g for g in guns
                if str(g.get("soul_bond")) == "0" and str(g["id"]) != gid)["id"])
saved_item7 = item7()
items.remove(saved_item7)          # 内存里整行拿掉：模拟背包里根本没有戒指
print("\n=== 3) 无戒指（无 item7 行）gun=%s ===" % gid2)
print("before:", snap(gid2))
resp3 = handlers.gun_contract("u", {"gun_with_user_id": gid2})
print("after :", snap(gid2))
print("item7 行是否被新建:", item7() is not None)
print("resp3 keys:", sorted(resp3.keys()))
items.append(saved_item7)          # 还原

# ---------------------------------------------------------------- 4) 戒指库存 0
gid3 = str(next(g for g in guns
                if str(g.get("soul_bond")) == "0"
                and str(g["id"]) not in (gid, gid2))["id"])
saved_item7["number"] = "0"
print("\n=== 4) 戒指行存在但 number=0，gun=%s ===" % gid3)
print("before:", snap(gid3))
resp4 = handlers.gun_contract("u", {"gun_with_user_id": gid3})
print("after :", snap(gid3))
print("resp4 keys:", sorted(resp4.keys()))
saved_item7["number"] = "5"

# ---------------------------------------------------------------- 5) 未知枪 id
gid4 = "999999999"
print("\n=== 5) 未知 gun id ===")
print("before:", snap(gid) if False else {"item7": item7().get("number")})
resp5 = handlers.gun_contract("u", {"gun_with_user_id": gid4})
print("resp5:", resp5, "item7:", item7().get("number"))

# ---------------------------------------------------------------- 6) 好感未满也能誓约？
gid5 = str(next(g for g in guns
                if str(g.get("soul_bond")) == "0"
                and str(g["id"]) not in (gid, gid2, gid3))["id"])
low = by_id[gid5]
low["favor"] = "0"
print("\n=== 6) favor=0 的枪直接契约 gun=%s ===" % gid5)
print("before:", snap(gid5))
handlers.gun_contract("u", {"gun_with_user_id": gid5})
print("after :", snap(gid5))

# ---------------------------------------------------------------- 零落盘自检
_after_bytes = L1.read_bytes()
_after_mtime = os.path.getmtime(L1)
print("\n=== 落盘自检 ===")
print("mutate 桩调用次数:", _calls["mutate"])
print("l1 字节不变:", _after_bytes == _before_bytes,
      "| mtime 不变:", _after_mtime == _before_mtime)
assert _after_bytes == _before_bytes and _after_mtime == _before_mtime
print("OK 干跑结束（未落盘）")
