# -*- coding: utf-8 -*-
"""G-S2 修复自检：Equip/unequip 批量卸下 + gunEquip 双向清理（不碰真 l1.json）。

做法：合成一份最小 L1 写到临时文件，把 state.py / handlers.py 的 L1 路径指过去，
**真**走 state.mutate / state.log_note（因此变更日志也在临时目录），然后断言。

覆盖：
  1) Equip/unequip 已注册 + 在 PLAIN_ACK_ROUTES，handler 解析到 equip_unequip；
  2) 批量卸下：{equip_with_user_ids:[...]} → 装备行 gun_with_user_id=0 且原枪槽位清 0，
     返回明文 []；未知 id 不炸、返回 [] 且留 log_note；
  3) gunEquip 越权/参数不符的双向清理（复核 [7]/[9] 两例）+ note 带 if_outfit；
  4) 找不到枪时返回 [] 且留 log_note（不再静默无痕）；
  5) 真 l1.json 未被触碰（哈希/mtime）。

用法: python tools/_m33verify/gs2_check.py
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

tmp = Path(tempfile.mkdtemp(prefix="gs2_"))
tmp_l1 = tmp / "l1.json"


def base_l1():
    return {
        "user_info": {"id": UID},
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


def reset_l1():
    tmp_l1.write_text(json.dumps(base_l1(), ensure_ascii=False),
                      encoding="utf-8")
    handlers._cache.clear()


state.L1_FILE = tmp_l1
state.L1_TMP = tmp / "l1.json.tmp"
state.L1_LOG = tmp / "l1.changes.log"
handlers.L1_FILE = str(tmp_l1)

NOTES = []
_real_note = state.log_note


def rec_note(note):
    NOTES.append(note)
    _real_note(note)


state.log_note = rec_note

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


def gun(d, gid):
    return handlers._gun_row_by_id(d, gid)


print("== 1. 路由注册 / PLAIN_ACK")
check("Equip/unequip 在 HANDLERS", "Equip/unequip" in handlers.HANDLERS)
check("解析到 equip_unequip",
      handlers.HANDLERS.get("Equip/unequip") is handlers.equip_unequip)
check("Equip/unequip 在 PLAIN_ACK_ROUTES",
      "Equip/unequip" in gfserver.PLAIN_ACK_ROUTES)
check("Equip/gunEquip 仍在 PLAIN_ACK_ROUTES",
      "Equip/gunEquip" in gfserver.PLAIN_ACK_ROUTES)

print("== 2. 批量卸下 Equip/unequip")
reset_l1()
d = base_l1()
d["gun_with_user_info"][0]["equip1"] = "9001"
d["gun_with_user_info"][1]["equip1"] = "9002"
d["equip_with_user_info"]["9001"]["gun_with_user_id"] = "111"
d["equip_with_user_info"]["9002"]["gun_with_user_id"] = "222"
tmp_l1.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
handlers._cache.clear()
r = handlers.dispatch("Equip/unequip", UID,
                      {"equip_with_user_ids": [9001, 9002]})
d = l1_now()
check("返回明文 []", r == [], repr(r))
check("枪111 槽位清 0", gun(d, "111")["equip1"] == "0", gun(d, "111")["equip1"])
check("枪222 槽位清 0", gun(d, "222")["equip1"] == "0", gun(d, "222")["equip1"])
check("9001 解绑", d["equip_with_user_info"]["9001"]["gun_with_user_id"] == "0")
check("9002 解绑", d["equip_with_user_info"]["9002"]["gun_with_user_id"] == "0")
check("变更日志记了条数", "Equip/unequip n=2" in
      (tmp / "l1.changes.log").read_text(encoding="utf-8"))

NOTES.clear()
r = handlers.dispatch("Equip/unequip", UID, {"equip_with_user_ids": [777]})
check("未知 id 仍回 []", r == [], repr(r))
check("未知 id 留 log_note", any("无匹配装备" in n for n in NOTES), repr(NOTES))

print("== 3. gunEquip 双向清理（复核 [7]/[9] 两例）+ note 带 if_outfit")
# (a) 复核 [7]：if_outfit=0 且 equip_with_user_id=0 → 槽位里的装备也要解绑
reset_l1()
handlers.dispatch("Equip/gunEquip", UID, {"if_outfit": 1,
                                                 "gun_with_user_id": 111,
                                                 "equip_with_user_id": 9003,
                                                 "equip_slot": 1})
d = l1_now()
check("装入后双向绑定", gun(d, "111")["equip1"] == "9003" and
      d["equip_with_user_info"]["9003"]["gun_with_user_id"] == "111")
NOTES.clear()
handlers.dispatch("Equip/gunEquip", UID, {"if_outfit": 0,
                                                "gun_with_user_id": 111,
                                                "equip_with_user_id": 0,
                                                "equip_slot": 1})
d = l1_now()
check("(a) 槽位清 0", gun(d, "111")["equip1"] == "0")
check("(a) 原装备 9003 也解绑（不再留孤儿）",
      d["equip_with_user_info"]["9003"]["gun_with_user_id"] == "0",
      repr(d["equip_with_user_info"]["9003"]))
check("note 带 if_outfit", any("if_outfit=0" in n for n in
                              (tmp / "l1.changes.log").read_text(
                                  encoding="utf-8").splitlines()[-3:]))

# (b) 复核 [9]：把已绑在枪 222 的装备装到枪 111 → 枪 222 槽位要清
reset_l1()
handlers.dispatch("Equip/gunEquip", UID, {"if_outfit": 1,
                                                "gun_with_user_id": 222,
                                                "equip_with_user_id": 9001,
                                                "equip_slot": 1})
handlers.dispatch("Equip/gunEquip", UID, {"if_outfit": 1,
                                                "gun_with_user_id": 111,
                                                "equip_with_user_id": 9001,
                                                "equip_slot": 2})
d = l1_now()
check("(b) 新枪 111 绑定", gun(d, "111")["equip2"] == "9001" and
      d["equip_with_user_info"]["9001"]["gun_with_user_id"] == "111")
check("(b) 旧枪 222 槽位被清 0（不再留孤儿）",
      gun(d, "222")["equip1"] == "0", gun(d, "222")["equip1"])

print("== 4. 找不到枪：返回 [] 但留痕")
NOTES.clear()
r = handlers.dispatch("Equip/gunEquip", UID, {"if_outfit": 1,
                                                    "gun_with_user_id": 999999,
                                                    "equip_with_user_id": 9001,
                                                    "equip_slot": 1})
check("仍回 []（CheckONE 契约）", r == [], repr(r))
check("留 log_note", any("无匹配 gun" in n for n in NOTES), repr(NOTES))

print("== 5. 真 l1.json 未被触碰")
check("哈希不变", hashlib.sha256(REAL_L1.read_bytes()).hexdigest() == before)
check("mtime 不变", os.path.getmtime(REAL_L1) == before_mtime)

print("== 6. 真存档双向一致性（只读）")
real = json.loads(REAL_L1.read_text(encoding="utf-8"))
equips = real.get("equip_with_user_info") or {}
bad = []
for g in real.get("gun_with_user_info") or []:
    for i in range(1, 5):
        k = str(g.get("equip%d" % i) or "0")
        if k not in ("", "0"):
            row = equips.get(k)
            if row is None or str(row.get("gun_with_user_id")) != str(g.get("id")):
                bad.append((g.get("id"), i, k))
bad2 = []
for k, row in equips.items():
    gk = str(row.get("gun_with_user_id") or "0")
    if gk not in ("", "0"):
        g = handlers._gun_row_by_id(real, gk)
        if g is None or not any(str(g.get("equip%d" % i) or "0") == k
                                for i in range(1, 5)):
            bad2.append((k, gk))
check("正向绑定一致", not bad, repr(bad[:3]))
check("反向绑定一致", not bad2, repr(bad2[:3]))

print("\n结果: %d PASS / %d FAIL %s" % (ok, len(fail), fail if fail else ""))
state.log_note = _real_note
import shutil  # noqa: E402
shutil.rmtree(tmp, ignore_errors=True)
sys.exit(1 if fail else 0)
