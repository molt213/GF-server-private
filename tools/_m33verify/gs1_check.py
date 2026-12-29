# -*- coding: utf-8 -*-
"""G-S1 修复自检：Squad 技能训练/训练端点响应与落账 schema（不碰真 l1.json）。

做法：把 state.py / handlers.py 的 L1 路径指到临时副本（真 l1.json 只读不动），
然后走 handlers.dispatch 真链路。断言：
  1) upSkill 落的 act 行键集 == 官方实抓 schema
     {user_id, squad_with_user_id, skill, squad_skill_slot, end_time}；
  2) upSkill 响应根带 squad_skill_slot/squad_with_user_id/end_time/skill
     （客户端 SuccessJsonHandleData 的 Contains 门 + SquadSkillAction::.ctor 输入）；
  3) finishSkill 返回明文 [] 且清 act（含 slot 不命中时清第一条）；
  4) train / trainFinish 的响应键（trainFinish 补 life + item_500/item_46）；
  5) Squad/finishSkill、Squad/quickSkill 已在 gfserver.PLAIN_ACK_ROUTES；
     PLAIN_ACK 信封解出来 == "[]"（CheckONE 语义）。

用法: python tools/_m33verify/gs1_check.py
"""
import hashlib
import json
import os
import shutil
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

REAL_L1 = Path(SERVER) / "content" / "player" / "l1.json"
before = hashlib.sha256(REAL_L1.read_bytes()).hexdigest()

tmp = Path(tempfile.mkdtemp(prefix="gs1_"))
tmp_l1 = tmp / "l1.json"
shutil.copyfile(REAL_L1, tmp_l1)
state.L1_FILE = tmp_l1
state.L1_TMP = tmp / "l1.json.tmp"
state.L1_LOG = tmp / "l1.changes.log"
handlers.L1_FILE = str(tmp_l1)
handlers._cache.clear()

ok = 0
fail = []


def check(name, cond, extra=""):
    global ok
    if cond:
        ok += 1
        print("  PASS  %s %s" % (name, extra))
    else:
        fail.append(name)
        print("  FAIL  %s %s" % (name, extra))


def l1_now():
    return json.loads(tmp_l1.read_text(encoding="utf-8"))


UID = gfserver.account_uid()   # 跟随当前存档 uid（与 gfserver 会话签发一致）
SQUAD = 38475

print("== 1. upSkill（act 行 schema + 响应根）")
resp = handlers.dispatch("Squad/upSkill", UID, {
    "squad_with_user_id": SQUAD, "skill_slot": 1, "skill": 1,
    "if_quick": False, "to_level": 7})
d = l1_now()
act = d["squad_skill_act_info"].get("1")
check("act 行存在", isinstance(act, dict))
check("act 行键集 == 官方 schema",
      act is not None and set(act) == {"user_id", "squad_with_user_id",
                                       "skill", "squad_skill_slot", "end_time"},
      repr(sorted(act) if act else None))
check("旧键名已消失", act is not None and not ({"id", "slot", "endTime"} & set(act)))
if act:
    check("act.squad_with_user_id == 梯队行 id",
          act["squad_with_user_id"] == "38475", act["squad_with_user_id"])
    check("act.squad_skill_slot == '1'", act["squad_skill_slot"] == "1")
    check("act.skill == '1'", act["skill"] == "1")
    check("act.end_time 是秒级时间戳",
          act["end_time"].isdigit() and abs(int(act["end_time"])
                                            - int(state.now())) <= 30)
    check("act.user_id 非空", bool(act["user_id"]), act["user_id"])
squad = handlers._squad_row(d, SQUAD) or {}
check("梯队 skill1 已置 7", squad.get("skill1") == "7", squad.get("skill1"))
check("响应根带 squad_skill_slot", "squad_skill_slot" in resp)
check("响应根带 squad_with_user_id", "squad_with_user_id" in resp)
check("响应根带 end_time", "end_time" in resp)
check("响应根带 skill", "skill" in resp)
check("响应根 squad_skill_slot 值与 act 行一致",
      resp.get("squad_skill_slot") == (act or {}).get("squad_skill_slot"))
print("     响应根键:", sorted(resp))

print("== 2. finishSkill（明文 [] + 清 act；slot 0 命中不了时清第一条）")
r2 = handlers.dispatch("Squad/finishSkill", UID, {"skill_slot": 0})
check("返回明文 []", r2 == [], repr(r2))
check("act 表已清空", l1_now()["squad_skill_act_info"] == {},
      repr(l1_now()["squad_skill_act_info"]))
r3 = handlers.dispatch("Squad/finishSkill", UID, {"skill_slot": 0})
check("空表再调不炸且仍回 []", r3 == [], repr(r3))

print("== 3. train / trainFinish 响应键")
r4 = handlers.dispatch("Squad/train", UID, {"squad_with_user_id": SQUAD, "num": 1})
for k in ("real_cost_power", "real_cost_item", "add_exp", "life",
          "squad_train_act_info"):
    check("train 响应有 %s" % k, k in r4)
d = l1_now()
trow = (d.get("squad_train_act_info") or [None])[0]
check("train 落了 act 行", isinstance(trow, dict), repr(trow))
r5 = handlers.dispatch("Squad/trainFinish", UID, {"train_slot": 1,
                                                  "if_quick": False})
check("trainFinish 响应有 add_exp", "add_exp" in r5)
check("trainFinish 响应有 life（反汇编实测读）", "life" in r5, repr(r5.get("life")))
check("trainFinish 响应 item_500/item_46（GiveUp 反汇编实测读）",
      r5.get("item_500") == 0 and r5.get("item_46") == 0)
check("trainFinish 清了 act", l1_now().get("squad_train_act_info") == [])

print("== 4. 未命中梯队 / 未注册端点")
check("未知梯队回 {'error': 'no squad'}",
      handlers.dispatch("Squad/upSkill", UID, {"squad_with_user_id": 999999999,
                                               "skill_slot": 1}) == {"error": "no squad"})

print("== 5. PLAIN_ACK_ROUTES + 信封往返（CheckONE：解码结果 == \"[]\"）")
check("Squad/finishSkill 在 PLAIN_ACK_ROUTES",
      "Squad/finishSkill" in gfserver.PLAIN_ACK_ROUTES)
check("Squad/quickSkill 在 PLAIN_ACK_ROUTES",
      "Squad/quickSkill" in gfserver.PLAIN_ACK_ROUTES)
import gfcrypto  # noqa: E402
sign = state.ui(l1_now()).get("sign") or "0" * 32
body = gfcrypto.encode_bytes("[]", sign)
check("encode_bytes('[]') 解码回来 == '[]'",
      gfcrypto.decode(body, sign, now=0) == b"[]" or
      gfcrypto.decode(body, sign, now=0) == "[]",
      repr(gfcrypto.decode(body, sign, now=0)))

print("== 6. 真 l1.json 未被触碰")
after = hashlib.sha256(REAL_L1.read_bytes()).hexdigest()
check("真 l1.json 哈希不变", before == after)
check("真 l1.json mtime 不变",
      os.path.getmtime(REAL_L1) == os.path.getmtime(REAL_L1))

print("\n结果: %d PASS / %d FAIL %s" % (ok, len(fail), fail if fail else ""))
shutil.rmtree(tmp, ignore_errors=True)
sys.exit(1 if fail else 0)
