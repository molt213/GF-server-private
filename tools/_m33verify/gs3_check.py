# -*- coding: utf-8 -*-
"""G-S3 修复自检：Gun/contract 幂等 + 戒指钳位（不碰真 l1.json）。

合成 L1 写临时文件，state/handlers 的路径指过去，**真**走 state.mutate/log_note。
断言：
  1) 正常誓约：soul_bond=1、soul_bond_time=now、favor_toplimit ×2、戒指 5→4，
     响应仍是三键（gun_with_user_info/item_with_user_info/user_info）；
  2) 重复契约幂等：favor_toplimit 不再翻倍、戒指不再扣、soul_bond_time 不变；
  3) 无 item 7 行：仍放行（与客户端 RequestContractHandle 无失败分支一致），
     不新建行、不写负数，且 log_note 留痕；
  4) item 7 行 number='0'：不写 -1，钳在 '0'，log_note 留痕；
  5) 未知 gun → {'status': 0}，盘上零变动；
  6) favor=0 也放行（门在客户端 UI；服务端加 gate 会与客户端脱勾）——现状记录；
  7) 真 l1.json 哈希/mtime 不变。

用法: python tools/_m33verify/gs3_check.py
"""
import hashlib
import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).absolute().parents[1]))
from test_isolation import require_isolated_root
from test_copy_runtime import enter_copy

ROOT = require_isolated_root()
enter_copy(ROOT)
SERVER = str(ROOT / 'server')

import state          # noqa: E402
import handlers       # noqa: E402
import gfserver       # noqa: E402

UID = gfserver.account_uid()   # 跟随当前存档 uid（与 gfserver 会话签发一致）

REAL_L1 = Path(SERVER) / "content" / "player" / "l1.json"
before = hashlib.sha256(REAL_L1.read_bytes()).hexdigest()
before_mtime = os.path.getmtime(REAL_L1)

tmp = Path(tempfile.mkdtemp(prefix="gs3_"))
tmp_l1 = tmp / "l1.json"
state.L1_FILE = tmp_l1
state.L1_TMP = tmp / "l1.json.tmp"
state.L1_LOG = tmp / "l1.changes.log"
handlers.L1_FILE = str(tmp_l1)


def base_l1():
    return {
        "user_info": {"id": UID},
        "gun_with_user_info": [
            {"id": "111", "gun_id": "1", "soul_bond": "0", "soul_bond_time": "0",
             "favor": "1000000", "favor_toplimit": "1000000"},
            {"id": "222", "gun_id": "2", "soul_bond": "0", "soul_bond_time": "0",
             "favor": "0", "favor_toplimit": "1000000"},
        ],
        "item_with_user_info": [
            {"id": "14469419", "item_id": "7", "number": "5",
             "last_recover_time": "0"},
        ],
    }


def reset_l1():
    tmp_l1.write_text(json.dumps(base_l1(), ensure_ascii=False),
                      encoding="utf-8")
    handlers._cache.clear()


def l1_now():
    return json.loads(tmp_l1.read_text(encoding="utf-8"))


def gun(d, gid):
    return handlers._gun_row_by_id(d, gid)


def ring(d):
    for it in d.get("item_with_user_info") or []:
        if str(it.get("item_id")) == "7":
            return it
    return None


ok = 0
fail = []
NOTES = []
_real_note = state.log_note
state.log_note = lambda n: (NOTES.append(n), _real_note(n))[1]


def check(name, cond, extra=""):
    global ok
    if cond:
        ok += 1
        print("  PASS  %s %s" % (name, extra))
    else:
        fail.append(name)
        print("  FAIL  %s %s" % (name, extra))


print("== 1. 正常誓约")
reset_l1()
r = handlers.dispatch("Gun/contract", UID, {"gun_with_user_id": 111})
d = l1_now()
check("响应三键不变", sorted(r) == ["gun_with_user_info", "item_with_user_info",
                                    "user_info"], repr(sorted(r)))
check("soul_bond=1", gun(d, "111")["soul_bond"] == "1")
check("soul_bond_time=now",
      abs(int(gun(d, "111")["soul_bond_time"]) - int(state.now())) <= 30)
check("favor_toplimit ×2 = 2000000",
      gun(d, "111")["favor_toplimit"] == "2000000", gun(d, "111")["favor_toplimit"])
check("戒指 5→4", ring(d)["number"] == "4", ring(d)["number"])

print("== 2. 重复契约幂等")
t_before = gun(d, "111")["soul_bond_time"]
NOTES.clear()
r2 = handlers.dispatch("Gun/contract", UID, {"gun_with_user_id": 111})
d = l1_now()
check("favor_toplimit 不再翻倍（仍 2000000）",
      gun(d, "111")["favor_toplimit"] == "2000000", gun(d, "111")["favor_toplimit"])
check("戒指不再扣（仍 4）", ring(d)["number"] == "4", ring(d)["number"])
check("soul_bond_time 不变", gun(d, "111")["soul_bond_time"] == t_before)
check("响应三键不变", sorted(r2) == ["gun_with_user_info", "item_with_user_info",
                                     "user_info"])

print("== 3. 无 item 7 行")
reset_l1()
d0 = l1_now()
d0["item_with_user_info"] = []
tmp_l1.write_text(json.dumps(d0, ensure_ascii=False), encoding="utf-8")
handlers._cache.clear()
NOTES.clear()
handlers.dispatch("Gun/contract", UID, {"gun_with_user_id": 222})
d = l1_now()
check("仍放行（soul_bond=1）", gun(d, "222")["soul_bond"] == "1")
check("未新建 item 7 行", ring(d) is None)
check("log_note 留痕（缺行）", any("无戒指仍放行" in n and "缺行" in n
                                   for n in NOTES), repr(NOTES))

print("== 4. item 7 行 number='0'")
reset_l1()
d0 = l1_now()
d0["item_with_user_info"][0]["number"] = "0"
tmp_l1.write_text(json.dumps(d0, ensure_ascii=False), encoding="utf-8")
handlers._cache.clear()
NOTES.clear()
handlers.dispatch("Gun/contract", UID, {"gun_with_user_id": 222})
d = l1_now()
check("不写负数（仍 '0'）", ring(d)["number"] == "0", ring(d)["number"])
check("log_note 留痕（库存 0）", any("无戒指仍放行" in n and "ring=0" in n
                                     for n in NOTES), repr(NOTES))

print("== 5. 未知 gun / favor=0 现状")
reset_l1()
snap = json.dumps(l1_now(), ensure_ascii=False, sort_keys=True)
r5 = handlers.dispatch("Gun/contract", UID, {"gun_with_user_id": 999999})
check("未知 gun 回 {'status': 0}", r5 == {"status": 0}, repr(r5))
check("未知 gun 零变动",
      json.dumps(l1_now(), ensure_ascii=False, sort_keys=True) == snap)
handlers.dispatch("Gun/contract", UID, {"gun_with_user_id": 222})
check("favor=0 仍放行（门在客户端 UI）",
      gun(l1_now(), "222")["soul_bond"] == "1")

print("== 6. 真 l1.json 未被触碰")
check("哈希不变", hashlib.sha256(REAL_L1.read_bytes()).hexdigest() == before)
check("mtime 不变", os.path.getmtime(REAL_L1) == before_mtime)

print("\n结果: %d PASS / %d FAIL %s" % (ok, len(fail), fail if fail else ""))
state.log_note = _real_note
import shutil  # noqa: E402
shutil.rmtree(tmp, ignore_errors=True)
sys.exit(1 if fail else 0)
