# -*- coding: utf-8 -*-
"""G-S6 修复自检：情报中心数据监测枢纽（Dorm/get_data_cell）等级口径 + 枢纽缓冲。

合成 L1 写临时文件，state/handlers 路径指过去，**真**走 state.mutate/log_note。

用法: python tools/_m33verify/gs6_check.py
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

tmp = Path(tempfile.mkdtemp(prefix="gs6_"))
tmp_l1 = tmp / "l1.json"
state.L1_FILE = tmp_l1
state.L1_TMP = tmp / "l1.json.tmp"
state.L1_LOG = tmp / "l1.changes.log"
handlers.L1_FILE = str(tmp_l1)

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


def setup(lv_p1="50,20", lv_p2="450,180", store="4000,1600",
          num14="0", num15="0", ts14=0, ts15=0, extra_est=True):
    d = {
        "user_info": {"id": UID},
        "outhouse_establish_info": ([
            {"establish_type": "501", "establish_lv": "10",
             "parameter_1": lv_p1, "parameter_2": lv_p2},
            {"establish_type": "503", "establish_lv": "10",
             "parameter_1": store, "parameter_2": ""},
        ] if extra_est else []),
        "item_with_user_info": [
            {"item_id": "14", "number": num14, "last_recover_time": str(ts14)},
            {"item_id": "15", "number": num15, "last_recover_time": str(ts15)},
        ],
        "surplus_datacell_info": {"user_id": UID, "base": 0, "senior": 0},
    }
    tmp_l1.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    handlers._cache.clear()
    return d


def l1_now():
    return json.loads(tmp_l1.read_text(encoding="utf-8"))


def item(d, iid="14"):
    for it in d["item_with_user_info"]:
        if str(it.get("item_id")) == str(iid):
            return it
    return None


def buf(d):
    return d.get("surplus_datacell_info") or {}


NOW = int(sys.argv[1]) if len(sys.argv) > 1 else None

print("== 0. 常量/周期口径")
cfg = handlers._datacell_cfg({"outhouse_establish_info": []})
check("无行时兜底 (14,50,450,4000)", cfg[0] == (14, 50, 450, 4000), repr(cfg[0]))
check("无行时周期 = 26496（28800×0.92 ceil）", cfg[2] == 26496, repr(cfg[2]))
check("DATA_CELL_UNIT_SEC 派生值 = 26496",
      handlers.DATA_CELL_UNIT_SEC == 26496, repr(handlers.DATA_CELL_UNIT_SEC))
cfg2 = handlers._datacell_cfg({"outhouse_establish_info": [
    {"establish_type": "501", "parameter_1": "30,10", "parameter_2": "270,90"},
    {"establish_type": "503", "parameter_1": "3000,1200"}]})
check("等级行覆盖产量/暂存/仓库",
      cfg2[0] == (14, 30, 270, 3000) and cfg2[1] == (15, 10, 90, 1200),
      repr(cfg2[0]) + repr(cfg2[1]))

print("== 1. 旧档（ts=0）→ 枢纽按满；紧接二跑零收益")
now = state.now()
setup()
r1 = handlers.dispatch("Dorm/get_data_cell", UID, {})
d = l1_now()
check("首收 450/180", (r1["base_cell"], r1["senior_cell"]) == (450, 180), repr(r1))
check("响应三键不变",
      sorted(r1) == ["base_cell", "senior_cell", "surplus_datacell"], repr(sorted(r1)))
check("道具 14/15 入库", item(d, "14")["number"] == "450"
      and item(d, "15")["number"] == "180")
check("时钟起表（>0）", int(item(d, "14")["last_recover_time"]) > 0)
check("缓冲写回 L1 且为 0", int(buf(d).get("base")) == 0
      and int(buf(d).get("senior")) == 0, repr(buf(d)))
r2 = handlers.dispatch("Dorm/get_data_cell", UID, {})
d = l1_now()
check("紧接二跑零收益", (r2["base_cell"], r2["senior_cell"]) == (0, 0), repr(r2))
check("二跑后缓冲仍 0", int(buf(d).get("base")) == 0)

print("== 2. 等级行生效（产量 30/周期、暂存 270、仓库 3000）")
setup(lv_p1="30,10", lv_p2="270,90", store="3000,1200",
      num14="2900", num15="1190", ts14=now - 26496 * 20, ts15=now - 26496 * 20)
r = handlers.dispatch("Dorm/get_data_cell", UID, {})
d = l1_now()
check("按 501 行的暂存/产量结算（270 封顶后仓库只剩 100 位置）",
      (r["base_cell"], r["senior_cell"]) == (100, 10), repr(r))
check("surplus = 270-100 / 90-10",
      (r["surplus_datacell"]["base"], r["surplus_datacell"]["senior"]) == (170, 80),
      repr(r["surplus_datacell"]))
check("仓库封顶 3000/1200 生效",
      item(d, "14")["number"] == "3000" and item(d, "15")["number"] == "1200",
      "%s/%s" % (item(d, "14")["number"], item(d, "15")["number"]))

print("== 3. 缓冲跨调用保留（不再被时钟抹掉）+ 相位保留")
# 20 周期 × 50 = 1000 → 暂存封顶 450（用 5 周期只有 250，测不到 450 的情形）
setup(num14="3900", num15="1590", ts14=now - 26496 * 20, ts15=now - 26496 * 20)
base14 = now - 26496 * 20
r1 = handlers.dispatch("Dorm/get_data_cell", UID, {})
d = l1_now()
check("首次只进 100/10，缓冲 350/170",
      (r1["base_cell"], r1["surplus_datacell"]["base"]) == (100, 350), repr(r1))
check("时钟 = base + 20×周期（相位保留，不是 now）",
      item(d, "14")["last_recover_time"] == str(base14 + 20 * 26496),
      "%s vs %s" % (item(d, "14")["last_recover_time"], base14 + 20 * 26496))
# 一次性腾出仓库位置（模拟玩家消耗），再收 → 应拿到缓冲里的 350
d = l1_now()
item(d, "14")["number"] = "3000"
item(d, "15")["number"] = "1200"
tmp_l1.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
handlers._cache.clear()
r2 = handlers.dispatch("Dorm/get_data_cell", UID, {})
d = l1_now()
check("第二次拿到缓冲 350/170（不是 0，也不是再来满 450）",
      (r2["base_cell"], r2["senior_cell"]) == (350, 170), repr(r2))
check("缓冲已清零", int(buf(d).get("base")) == 0, repr(buf(d)))

print("== 4. 仓库满：缓冲跨多次调用都应保留")
# 20 周期 → 枢纽满 450；仓库已满 → 三次都应回 surplus 450 且收益 0
setup(num14="4000", num15="1600", ts14=now - 26496 * 20, ts15=now - 26496 * 20)
r1 = handlers.dispatch("Dorm/get_data_cell", UID, {})
r2 = handlers.dispatch("Dorm/get_data_cell", UID, {})
r3 = handlers.dispatch("Dorm/get_data_cell", UID, {})
check("三次都回 surplus 450/180 且收益 0",
      [r["surplus_datacell"]["base"] for r in (r1, r2, r3)] == [450, 450, 450]
      and all(r["base_cell"] == 0 for r in (r1, r2, r3)),
      repr([r["surplus_datacell"]["base"] for r in (r1, r2, r3)]))
# 5 周期（250）也应原样保留，不能被抹成 0
setup(num14="4000", num15="1600", ts14=now - 26496 * 5, ts15=now - 26496 * 5)
p1 = handlers.dispatch("Dorm/get_data_cell", UID, {})
p2 = handlers.dispatch("Dorm/get_data_cell", UID, {})
check("不满暂存上限时（250）同样保留",
      p1["surplus_datacell"]["base"] == 250 == p2["surplus_datacell"]["base"],
      "%s / %s" % (p1["surplus_datacell"]["base"], p2["surplus_datacell"]["base"]))

print("== 5. 部分累积 + 库存行缺失/脏数据")
setup(ts14=now - 26496 * 3, ts15=now - 26496 * 3)
r = handlers.dispatch("Dorm/get_data_cell", UID, {})
check("3 周期 → 150/60", (r["base_cell"], r["senior_cell"]) == (150, 60), repr(r))

setup()
d = l1_now()
d["item_with_user_info"] = []          # 道具行整个缺失 → 自动建行
tmp_l1.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
handlers._cache.clear()
r = handlers.dispatch("Dorm/get_data_cell", UID, {})
d = l1_now()
check("缺行自动建行并首收 450/180",
      (r["base_cell"], r["senior_cell"]) == (450, 180)
      and item(d, "14") is not None and item(d, "14")["number"] == "450")

setup()
d = l1_now()
item(d, "14")["number"] = "abc"
item(d, "14")["last_recover_time"] = "xyz"
tmp_l1.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
handlers._cache.clear()
try:
    r = handlers.dispatch("Dorm/get_data_cell", UID, {})
    check("脏 number/ времени 不炸且按满处理",
          (r["base_cell"], r["surplus_datacell"]["base"]) == (450, 0), repr(r))
except Exception as e:  # noqa: BLE001
    check("脏 number/时间 不炸", False, "%s: %s" % (type(e).__name__, e))

print("== 6. 真 l1.json 未被触碰")
check("哈希不变", hashlib.sha256(REAL_L1.read_bytes()).hexdigest() == before)
check("mtime 不变", os.path.getmtime(REAL_L1) == before_mtime)

print("\n结果: %d PASS / %d FAIL %s" % (ok, len(fail), fail if fail else ""))
import shutil  # noqa: E402
shutil.rmtree(tmp, ignore_errors=True)
sys.exit(1 if fail else 0)
