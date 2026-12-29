"""S4 复核：Gun/combineGun 打桩干跑（state.mutate 内存桩，绝不落盘）。

用法：python _m33verify/s4_combine_dryrun.py
"""
import copy
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).absolute().parents[1]))
from test_isolation import require_isolated_root
from test_copy_runtime import enter_copy

enter_copy(require_isolated_root())

import state      # noqa: E402
import handlers   # noqa: E402

# ---- 打桩：替换 state.mutate（沿用 tools/test_fixwiring.py 手法） ----------
CALLS = []
CUR = {}


def fake_mutate(fn, note=""):
    CALLS.append(note)
    CUR["note"] = note
    return fn(CUR["d"])


state.mutate = fake_mutate
# state.load() 也要打桩，否则 handler 尾部 state.load() 会读真盘
state.load = lambda: CUR["d"]
# G-S4 修复后：跳过锁定/在队副本、number 非法时会走 state.log_note 留痕，
# 为守住本脚本「绝不落盘」的原意，把它一并打桩（真 l1.changes.log 不该被干跑写）。
NOTE_CALLS = []
state.log_note = lambda note: NOTE_CALLS.append(note)
assert state.mutate is fake_mutate, "打桩未生效"

# 先确认打桩生效：一次最小调用不得碰盘
_probe = {"gun_with_user_info": []}
CUR["d"] = _probe
handlers.gun_combine("u", {"gun_with_user_id": "1", "combine": []})
print("PROBE note=%r rows=%d" % (CUR["note"], len(_probe["gun_with_user_info"])))


def mk(target_id="T1", target_gun="369", target_number="1", extra=None,
       core="100000"):
    rows = [{"id": target_id, "gun_id": target_gun, "number": target_number,
             "gun_level": "115", "life": "100"}]
    for e in (extra or []):
        rows.append(e)
    # v0.2.2：核心库存真源 = user_info.core（不再查 item 10 行）。
    return {"gun_with_user_info": rows, "item_with_user_info": [],
            "user_info": {"mp": "1000", "core": str(core)}}


def run(d, req):
    CUR["d"] = d
    out = handlers.gun_combine("u", req)
    return out


def ids(d):
    return [g["id"] for g in d["gun_with_user_info"]]


def num(d, gid="T1"):
    for g in d["gun_with_user_info"]:
        if g["id"] == gid:
            return g["number"]
    return None


def case(name, ok, detail):
    print("%-4s %-46s %s" % ("PASS" if ok else "FAIL", name, detail))
    return ok


results = []

# --- 1) 正常扩编：一只同 gun_id 副本 ---------------------------------------
d = mk(extra=[{"id": "C1", "gun_id": "369", "number": "1"}])
out = run(d, {"gun_with_user_id": "T1", "combine": ["C1"]})
ok = num(d) == "2" and "C1" not in ids(d) and len(d["gun_with_user_info"]) == 1
ok = ok and out == []
results.append(case("1 正常扩编 +1 且副本移除", ok,
                    "number=%s ids=%s resp=%r"
                    % (num(d), ids(d), out)))

# --- 2) 一次两只副本 ------------------------------------------------------
d = mk(extra=[{"id": "C1", "gun_id": "369", "number": "1"},
              {"id": "C2", "gun_id": "369", "number": "1"}])
run(d, {"gun_with_user_id": "T1", "combine": ["C1", "C2"]})
results.append(case("2 一次两只副本 → +1 且两只均消耗",
                    num(d) == "2" and ids(d) == ["T1"],
                    "number=%s ids=%s" % (num(d), ids(d))))

# --- 3) 目标已 number=5：再扩编是否拒绝（关键项） --------------------------
d = mk(target_number="5", extra=[{"id": "C1", "gun_id": "369", "number": "1"}])
run(d, {"gun_with_user_id": "T1", "combine": ["C1"]})
results.append(case("3 满编(5)再扩编不得变 6", num(d) == "5" and "C1" in ids(d),
                    "number=%s ids=%s" % (num(d), ids(d))))

# --- 4) 满编边界：4 + 两只副本 → +1 到 5 且两只均消耗 ---------------------
d = mk(target_number="4", extra=[{"id": "C1", "gun_id": "369", "number": "1"},
                                 {"id": "C2", "gun_id": "369", "number": "1"}])
run(d, {"gun_with_user_id": "T1", "combine": ["C1", "C2"]})
results.append(case("4 4+2 副本 → 5 且两只均消耗",
                    num(d) == "5" and ids(d) == ["T1"],
                    "number=%s ids=%s" % (num(d), ids(d))))

# --- 5) 空列表 ------------------------------------------------------------
d = mk(core="0")
out = run(d, {"gun_with_user_id": "T1", "combine": []})
ok = num(d) == "1" and ids(d) == ["T1"] and out == []
results.append(case("5 空列表+核心不足 → 拒绝且回明文 []", ok,
                    "number=%s resp=%r" % (num(d), out)))

# --- 5b) 空列表 + 核心充足：纯核心扩编成功（不走副本抵扣） -----------------
d = mk(core="100000")
out = run(d, {"gun_with_user_id": "T1", "combine": []})
ok = num(d) == "2" and ids(d) == ["T1"] and out == []
results.append(case("5b 空列表+核心充足 → 纯核心扩编 +1", ok,
                    "number=%s core=%s resp=%r"
                    % (num(d), d["user_info"].get("core"), out)))

# --- 6) 副本不在仓库（id 不存在） -----------------------------------------
d = mk(core="0")
run(d, {"gun_with_user_id": "T1", "combine": ["999999"]})
results.append(case("6 副本不在仓库 → 忽略", num(d) == "1" and ids(d) == ["T1"],
                    "number=%s ids=%s" % (num(d), ids(d))))

# --- 7) 不同 gun_id 的副本必须拒绝 ----------------------------------------
d = mk(extra=[{"id": "C1", "gun_id": "118", "number": "1"}], core="0")
run(d, {"gun_with_user_id": "T1", "combine": ["C1"]})
results.append(case("7 异 gun_id 副本拒绝", num(d) == "1" and "C1" in ids(d),
                    "number=%s ids=%s" % (num(d), ids(d))))

# --- 8) 把自己放进 combine ------------------------------------------------
d = mk(core="0")
run(d, {"gun_with_user_id": "T1", "combine": ["T1"]})
results.append(case("8 自吃自身 → 不变", num(d) == "1" and ids(d) == ["T1"],
                    "number=%s ids=%s" % (num(d), ids(d))))

# --- 9) combine 非 list（dict / None / 字符串） ---------------------------
for bad in (None, {"a": 1}, "C1", 3):
    d = mk(extra=[{"id": "C1", "gun_id": "369", "number": "1"}], core="0")
    try:
        out = run(d, {"gun_with_user_id": "T1", "combine": bad})
        ok = num(d) == "1" and "C1" in ids(d) and out == []
        det = "combine=%r number=%s resp=%r" % (bad, num(d), out)
    except Exception as e:  # noqa: BLE001
        ok, det = False, "combine=%r 抛 %s: %s" % (bad, type(e).__name__, e)
    results.append(case("9 combine 非 list (%r)" % (bad,), ok, det))

    funded = mk(extra=[{'id': 'C1', 'gun_id': '369', 'number': '1'}], core='100')
    before = copy.deepcopy(funded)
    out = run(funded, {'gun_with_user_id': 'T1', 'combine': bad})
    results.append(case('9b 非法 combine 核心充足 (%r)' % (bad,),
                        funded == before and out == [], repr(funded)))

# --- 10) 同 id 在列表里重复 -----------------------------------------------
d = mk(extra=[{"id": "C1", "gun_id": "369", "number": "1"}])
run(d, {"gun_with_user_id": "T1", "combine": ["C1", "C1"]})
results.append(case("10 同 id 重复 → 只吃一次", num(d) == "2" and ids(d) == ["T1"],
                    "number=%s ids=%s" % (num(d), ids(d))))

# --- 11) 目标枪不存在 / gun_with_user_id 缺失 ------------------------------
d = mk()
out = run(d, {"gun_with_user_id": "NOPE", "combine": []})
results.append(case("11a 目标不存在 → 明文 []", out == [], "out=%r" % (out,)))
d = mk()
out = run(d, {"combine": []})
results.append(case("11b gun_with_user_id 缺失 → 明文 []", out == [], "out=%r" % (out,)))

# --- 12) 混合：一只合法 + 一只异型 ----------------------------------------
d = mk(extra=[{"id": "C1", "gun_id": "369", "number": "1"},
              {"id": "C2", "gun_id": "118", "number": "1"}])
run(d, {"gun_with_user_id": "T1", "combine": ["C2", "C1"]})
results.append(case("12 混合列表只吃同名", num(d) == "2" and ids(d) == ["T1", "C2"],
                    "number=%s ids=%s" % (num(d), ids(d))))

# --- 13) 目标缺 number 键 -------------------------------------------------
d = {"gun_with_user_info": [{"id": "T1", "gun_id": "369"},
                            {"id": "C1", "gun_id": "369", "number": "1"}],
     "item_with_user_info": [], "user_info": {"core": "100000"}}
run(d, {"gun_with_user_id": "T1", "combine": ["C1"]})
results.append(case("13 目标无 number 键 → 视为 1", num(d) == "2" and ids(d) == ["T1"],
                    "number=%s ids=%s" % (num(d), ids(d))))

# --- 14) number 非数字（脏数据） ------------------------------------------
d = mk(target_number="abc", extra=[{"id": "C1", "gun_id": "369", "number": "1"}])
try:
    run(d, {"gun_with_user_id": "T1", "combine": ["C1"]})
    results.append(case("14 number='abc' 脏数据", num(d) == "abc" and "C1" in ids(d),
                        "number=%s ids=%s" % (num(d), ids(d))))
except Exception as e:  # noqa: BLE001
    results.append(case("14 number='abc' 脏数据", False,
                        "抛 %s: %s（会 500）" % (type(e).__name__, e)))

# --- 15) 副本在队伍里：G-S4 修复后语义 = **跳过不吃** ----------------------
# （复核建议「team_id!=0 的副本跳过，客户端 CanShowInMaterialList 已按
#   isLocked/teamId 过滤，服务端补齐即对称」；旧断言「仍被移除」是修复前行为。）
d = mk(extra=[{"id": "C1", "gun_id": "369", "number": "1", "team_id": "3"}],
       core="0")
run(d, {"gun_with_user_id": "T1", "combine": ["C1"]})
teams = [g for g in d["gun_with_user_info"] if str(g.get("team_id")) == "3"]
results.append(case("15 在队副本被跳过（不被吃、队伍无损）",
                    len(teams) == 1 and num(d) == "1",
                    "剩余 team_id=3 的行=%s number=%s" % (ids(d), num(d))))

# --- 16) 副本带着装备被吃 → 装备行悬挂（gun_with_user_id 指向已删枪） -------
d = mk(extra=[{"id": "C1", "gun_id": "369", "number": "1", "equip1": "E1"}])
d["equip_with_user_info"] = {"E1": {"id": "E1", "gun_with_user_id": "C1",
                                    "equip_id": "90", "equip_level": "10"}}
run(d, {"gun_with_user_id": "T1", "combine": ["C1"]})
e1 = d["equip_with_user_info"]["E1"]
orphan = "C1" not in ids(d) and str(e1.get("gun_with_user_id")) == "C1"
results.append(case("16 带装备副本被吃 → 装备行悬挂", not orphan,
                    "装备 E1.gun_with_user_id=%s（C1 已删=%s）"
                    % (e1.get("gun_with_user_id"), "C1" not in ids(d))))

# --- 17) 副本 is_locked=1：G-S4 修复后 = **跳过不吃** ----------------------
d = mk(extra=[{"id": "C1", "gun_id": "369", "number": "1", "is_locked": "1"}],
       core="0")
run(d, {"gun_with_user_id": "T1", "combine": ["C1"]})
results.append(case("17 锁定副本（is_locked=1）被跳过（不吃）",
                    num(d) == "1" and "C1" in ids(d),
                    "number=%s ids=%s（服务端已校验 is_locked）"
                    % (num(d), ids(d))))

print("\nSUMMARY pass=%d/%d" % (sum(results), len(results)))
print("mutate calls:", len(CALLS))
print("notes:", CALLS[:3])
sys.exit(0 if all(results) else 1)
