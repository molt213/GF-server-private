# -*- coding: utf-8 -*-
"""G-S4 修复自检：Gun/combineGun 副本装备解绑 / 锁定与在队跳过 / 脏 number 拒绝。

合成 L1 写临时文件，state/handlers 路径指过去，**真**走 state.mutate/log_note。

用法: python tools/_m33verify/gs4_check.py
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

tmp = Path(tempfile.mkdtemp(prefix="gs4_"))
tmp_l1 = tmp / "l1.json"
state.L1_FILE = tmp_l1
state.L1_TMP = tmp / "l1.json.tmp"
state.L1_LOG = tmp / "l1.changes.log"
handlers.L1_FILE = str(tmp_l1)

NOTES = []
_real_note = state.log_note
state.log_note = lambda n: (NOTES.append(n), _real_note(n))[1]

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


def setup(target_number="1", extra=None, equips=None, core="100000"):
    d = {
        # v0.2.2：核心库存真源 = user_info.core（不再查 item 10 行）。
        # core="0" 用于「没有有效副本 → 核心不足拒绝、数量不变」的旧语义用例。
        "user_info": {"id": UID, "core": str(core)},
        "gun_with_user_info": [
            {"id": "T1", "gun_id": "369", "number": target_number,
             "equip1": "0", "equip2": "0", "equip3": "0", "equip4": "0"},
        ] + (extra or []),
        "equip_with_user_info": equips or {},
    }
    tmp_l1.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    handlers._cache.clear()
    NOTES.clear()
    return d


def l1_now():
    return json.loads(tmp_l1.read_text(encoding="utf-8"))


def ids(d):
    return [g["id"] for g in d["gun_with_user_info"]]


def num(d):
    return handlers._gun_row_by_id(d, "T1")["number"]


print("== 1. 正常扩编 + 响应形状")
setup("1", [{"id": "C1", "gun_id": "369", "number": "1"}])
r = handlers.dispatch("Gun/combineGun", UID,
                      {"gun_with_user_id": "T1", "combine": ["C1"]})
d = l1_now()
check("number 1→2", num(d) == "2", num(d))
check("副本已移除", ids(d) == ["T1"], repr(ids(d)))
check("响应为明文 ack []（CheckONE）", r == [], repr(r))

print("== 2. 副本装备解绑回仓库")
setup("1", [{"id": "C1", "gun_id": "369", "number": "1", "equip1": "E1"}],
      {"E1": {"id": "E1", "gun_with_user_id": "C1", "equip_id": "90"}})
handlers.dispatch("Gun/combineGun", UID,
                  {"gun_with_user_id": "T1", "combine": ["C1"]})
d = l1_now()
check("副本已移除", "C1" not in ids(d))
check("装备行改为未绑定（不再悬挂在已删枪上）",
      d["equip_with_user_info"]["E1"]["gun_with_user_id"] == "0",
      d["equip_with_user_info"]["E1"]["gun_with_user_id"])

print("== 3. 锁定副本 / 在队副本 → 跳过不吃")
setup("1", [{"id": "C1", "gun_id": "369", "number": "1", "is_locked": "1"}],
      core="0")
handlers.dispatch("Gun/combineGun", UID,
                  {"gun_with_user_id": "T1", "combine": ["C1"]})
d = l1_now()
check("锁定副本保留", "C1" in ids(d))
check("number 不变", num(d) == "1", num(d))
check("留痕（锁定）", any("跳过锁定副本" in n for n in NOTES), repr(NOTES))

setup("1", [{"id": "C1", "gun_id": "369", "number": "1", "team_id": "3"}],
      core="0")
handlers.dispatch("Gun/combineGun", UID,
                  {"gun_with_user_id": "T1", "combine": ["C1"]})
d = l1_now()
check("在队副本保留", "C1" in ids(d))
check("number 不变", num(d) == "1", num(d))
check("留痕（在队）", any("跳过在队副本" in n for n in NOTES), repr(NOTES))

print("== 4. 目标 number 脏数据 → 拒绝整单；缺字段 → 视为 1")
setup("abc", [{"id": "C1", "gun_id": "369", "number": "1"}])
r = handlers.dispatch("Gun/combineGun", UID,
                      {"gun_with_user_id": "T1", "combine": ["C1"]})
d = l1_now()
check("回明文 ack []（拒绝）", r == [], repr(r))
check("数据零变动", num(d) == "abc" and "C1" in ids(d), repr(ids(d)))
check("留痕（number 非法）", any("number 非法" in n for n in NOTES), repr(NOTES))

setup(None, [{"id": "C1", "gun_id": "369", "number": "1"}])
d = l1_now()
d["gun_with_user_info"][0].pop("number", None)
tmp_l1.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
handlers._cache.clear()
handlers.dispatch("Gun/combineGun", UID,
                  {"gun_with_user_id": "T1", "combine": ["C1"]})
d = l1_now()
check("缺 number → 视为 1 并吃", num(d) == "2" and ids(d) == ["T1"],
      "%s %s" % (num(d), ids(d)))

print("== 5. 上限 5 / 异 id / 自吃")
setup("5", [{"id": "C1", "gun_id": "369", "number": "1"}])
handlers.dispatch("Gun/combineGun", UID,
                  {"gun_with_user_id": "T1", "combine": ["C1"]})
d = l1_now()
check("满编不再吃", num(d) == "5" and "C1" in ids(d), "%s %s" % (num(d), ids(d)))

setup("4", [{"id": "C1", "gun_id": "369", "number": "1"},
            {"id": "C2", "gun_id": "369", "number": "1"}])
handlers.dispatch("Gun/combineGun", UID,
                  {"gun_with_user_id": "T1", "combine": ["C1", "C2"]})
d = l1_now()
check("4+2 → 5（有效副本全部消耗，扩编 +1）",
      num(d) == "5" and ids(d) == ["T1"],
      "%s %s" % (num(d), ids(d)))

setup("1", [{"id": "C1", "gun_id": "118", "number": "1"}], core="0")
handlers.dispatch("Gun/combineGun", UID,
                  {"gun_with_user_id": "T1", "combine": ["C1", "T1", "NOPE"]})
d = l1_now()
check("异 gun_id/自吃/不存在 → 忽略", num(d) == "1" and "C1" in ids(d),
      "%s %s" % (num(d), ids(d)))

print("== 6. 真 l1.json 未被触碰")
check("哈希不变", hashlib.sha256(REAL_L1.read_bytes()).hexdigest() == before)
check("mtime 不变", os.path.getmtime(REAL_L1) == before_mtime)

print("\n结果: %d PASS / %d FAIL %s" % (ok, len(fail), fail if fail else ""))
state.log_note = _real_note
import shutil  # noqa: E402
shutil.rmtree(tmp, ignore_errors=True)
sys.exit(1 if fail else 0)
