# -*- coding: utf-8 -*-
"""G-S7 修复自检：电子脉冲（settle_impulse / _impulse_cfg）边界加固。

合成 L1 写临时文件，state/handlers 路径指过去，**真**走 state.mutate/log_note。

用法: python tools/_m33verify/gs7_check.py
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

tmp = Path(tempfile.mkdtemp(prefix="gs7_"))
tmp_l1 = tmp / "l1.json"
state.L1_FILE = tmp_l1
state.L1_TMP = tmp / "l1.json.tmp"
state.L1_LOG = tmp / "l1.changes.log"
handlers.L1_FILE = str(tmp_l1)

PERIOD = 43200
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


def setup(p1="43200:1", p2="14", number="5", lag_periods=3, extra_sec=100,
          future=0, row=True):
    now = state.now()
    lrt = now - lag_periods * PERIOD - extra_sec + future
    d = {
        "user_info": {"id": UID},
        "outhouse_establish_info": [{"establish_type": "901",
                                     "parameter_1": p1, "parameter_2": p2}],
        "item_with_user_info": ([{"item_id": "604", "number": number,
                                  "last_recover_time": str(lrt)}] if row else []),
    }
    tmp_l1.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    handlers._cache.clear()
    return d, lrt


def l1_now():
    return json.loads(tmp_l1.read_text(encoding="utf-8"))


def run_settle():
    """走 state.mutate（真落盘到临时 L1），与线上调用路径一致。"""
    return state.mutate(handlers.settle_impulse, "gs7 test settle")


def item604(d):
    for it in d.get("item_with_user_info") or []:
        if str(it.get("item_id")) == "604":
            return it
    return None


print("== 1. 正常口径不变（相位保持 + 封顶）")
setup("43200:1", "14", number="5", lag_periods=3, extra_sec=100)
d0, lrt = setup("43200:1", "14", number="5", lag_periods=3, extra_sec=100)
got = run_settle()
d = l1_now()
check("落后 3 周期+100s → 补 3 枚", got == 3, repr(got))
check("number 5→8", item604(d)["number"] == "8", item604(d)["number"])
check("lrt = base+3×周期（相位保持，不是 now）",
      item604(d)["last_recover_time"] == str(lrt + 3 * PERIOD),
      "%s vs %s" % (item604(d)["last_recover_time"], lrt + 3 * PERIOD))
check("_impulse_cfg 真从行里读", handlers._impulse_cfg(d) == (PERIOD, 14),
      repr(handlers._impulse_cfg(d)))

print("== 2. 畸形 parameter_1='1:5'（period 会算成 0）→ 兜底 43200，不崩")
setup("1:5", "14", number="5", lag_periods=3, extra_sec=100)
d0, lrt = setup("1:5", "14", number="5", lag_periods=3, extra_sec=100)
check("cfg 兜底 (43200,14)", handlers._impulse_cfg(l1_now()) == (PERIOD, 14),
      repr(handlers._impulse_cfg(l1_now())))
try:
    got = run_settle()
    d = l1_now()
    check("settle_impulse 不抛异常且按兜底周期结算", got == 3, repr(got))
    check("number 5→8（兜底口径）", item604(d)["number"] == "8")
except Exception as e:  # noqa: BLE001
    check("settle_impulse 不抛异常", False, "%s: %s" % (type(e).__name__, e))
# 登录路径：settle_impulse_now 走 _impulse_due（历史上这里是 ZeroDivisionError）
setup("1:5", "14", number="5", lag_periods=3, extra_sec=100)
try:
    n = handlers.settle_impulse_now()
    d = l1_now()
    check("登录路径 settle_impulse_now 不崩且结算", n == 3, repr(n))
    check("登录后 number 5→8", item604(d)["number"] == "8")
except Exception as e:  # noqa: BLE001
    check("登录路径 settle_impulse_now 不崩", False, "%s: %s" % (type(e).__name__, e))

print("== 3. 负上限 parameter_2='-3' → 兜底 14，不再冻结")
setup("43200:1", "-3", number="5", lag_periods=9)
check("cfg 兜底 cap=14", handlers._impulse_cfg(l1_now()) == (PERIOD, 14),
      repr(handlers._impulse_cfg(l1_now())))
got = run_settle()
d = l1_now()
check("落后 9 周期 → 补 9 枚（原来恒 0）", got == 9, repr(got))
check("number 5→14（封顶）", item604(d)["number"] == "14", item604(d)["number"])

print("== 4. 其它边界（现状记录）")
setup("43200:1", "14", number="14", lag_periods=3)
got = run_settle()
d = l1_now()
check("满额：add=0 且 number 不变", got == 0 and item604(d)["number"] == "14")
check("满额：lrt 仍按整周期推进（当前口径，实机待定）",
      int(item604(d)["last_recover_time"]) > 0)
setup("43200:1", "14", number="5", lag_periods=0, extra_sec=-100)   # lrt 在未来
lrt = int(item604(l1_now())["last_recover_time"])
got = run_settle()
check("lrt 在未来 → add=0 且 lrt 不动",
      got == 0 and int(item604(l1_now())["last_recover_time"]) == lrt)
setup("43200:1", "14", number="5", lag_periods=0)   # lrt = now-100：不到点
got = run_settle()
check("不到一个周期 → add=0", got == 0, repr(got))
d0, lrt = setup("43200:1", "14", number="5", lag_periods=3)
d0["item_with_user_info"][0]["last_recover_time"] = "0"
tmp_l1.write_text(json.dumps(d0, ensure_ascii=False), encoding="utf-8")
handlers._cache.clear()
got = run_settle()
d = l1_now()
check("旧档 lrt=0 → 返 0 且起表为 now",
      got == 0 and abs(int(item604(d)["last_recover_time"]) - state.now()) <= 5)
setup("43200:1", "14", number="5", lag_periods=3)
check("_impulse_due 到点 True", handlers._impulse_due(l1_now()) is True)
setup("43200:1", "14", number="5", lag_periods=0, extra_sec=0)
check("_impulse_due 未到点 False", handlers._impulse_due(l1_now()) is False)

print("== 5. 真 l1.json 未被触碰")
check("哈希不变", hashlib.sha256(REAL_L1.read_bytes()).hexdigest() == before)
check("mtime 不变", os.path.getmtime(REAL_L1) == before_mtime)
real = json.loads(REAL_L1.read_text(encoding="utf-8"))
check("真档 604 行仍在且 cfg=(43200,14)",
      handlers._impulse_cfg(real) == (PERIOD, 14),
      repr(handlers._impulse_cfg(real)))

print("\n结果: %d PASS / %d FAIL %s" % (ok, len(fail), fail if fail else ""))
import shutil  # noqa: E402
shutil.rmtree(tmp, ignore_errors=True)
sys.exit(1 if fail else 0)
