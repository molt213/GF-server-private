"""handlers.py 修复链干跑：合成 L1 + state.mutate 打桩，绝不落盘。"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).absolute().parent))
from test_isolation import require_isolated_root
from test_copy_runtime import enter_copy

enter_copy(require_isolated_root())
import state  # noqa: E402
import handlers  # noqa: E402

NOW = int(time.time())

d = {
    "user_info": {"mp": "100000", "part": "100000", "max_fix_slot": "5"},
    "explore_info": {"mp": "100000", "part": "100000"},
    "gun_with_user_info": [
        {"id": "184798526", "gun_id": "118", "gun_level": "90",
         "number": "5", "life": "100", "fix_end_time": "0"},
        {"id": "419284751", "gun_id": "369", "gun_level": "115",
         "number": "1", "life": "50", "fix_end_time": "0"},
    ],
    "item_with_user_info": [{"id": "1", "item_id": "4", "number": "10"}],
    "fix_act_info": [],
}


def fake_mutate(fn, note=""):
    return fn(d)


state.mutate = fake_mutate


def gun(gid):
    return next(g for g in d["gun_with_user_info"] if str(g["id"]) == gid)


# --- 1) 普通修复 9A-91（life=100 → 缺 450/550） --------------------------
handlers.gun_fix_guns("u", {"if_quick": 0, "fix_guns": {"184798526": 1}})
a = gun("184798526")
print("A:", {k: a[k] for k in ("life", "fix_end_time")})
print("mp=%s part=%s rows=%s" % (d["user_info"]["mp"],
                                 d["user_info"]["part"], d["fix_act_info"]))
assert d["user_info"]["mp"] == "99855" and d["user_info"]["part"] == "99949"
assert d["explore_info"]["mp"] == "99855" and d["explore_info"]["part"] == "99949"
assert a["life"] == "100"
assert abs(int(a["fix_end_time"]) - (NOW + 9567)) < 5
assert len(d["fix_act_info"]) == 1
row = d["fix_act_info"][0]
assert row == {"fix_slot": "1", "gun_with_user_id": "184798526",
               "start_time": str(NOW)} or (
    row["fix_slot"] == "1" and row["gun_with_user_id"] == "184798526"
    and abs(int(row["start_time"]) - NOW) < 3)

# --- 2) fix_slot=1 走 _complete_fix --------------------------------------
got = handlers._complete_fix(d, 1, pay=False)
print("complete ->", got, "life:", a["life"], "rows:", d["fix_act_info"])
assert got == "184798526" and a["life"] == str(handlers.FIX_LIFE_FULL)
assert d["fix_act_info"] == []

# --- 3) 到期结算摘行 ------------------------------------------------------
a["life"] = "100"
handlers.gun_fix_guns("u", {"if_quick": 0, "fix_guns": {"184798526": 1}})
a["fix_end_time"] = str(NOW - 10)
assert handlers.settle_fixes(d) == 1
print("settled: life=%s rows=%s" % (a["life"], d["fix_act_info"]))
assert a["life"] == str(handlers.FIX_LIFE_FULL) and d["fix_act_info"] == []

# --- 4) 并发两条：A 占槽 1；B quick（扣契约、不写行、仍扣人力/零件） ------
mp0 = int(d["user_info"]["mp"])
part0 = int(d["user_info"]["part"])
a["life"] = "100"
handlers.gun_fix_guns("u", {"if_quick": 0, "fix_guns": {"184798526": 1}})
handlers.gun_fix_guns("u", {"if_quick": 1, "fix_guns": {"419284751": 1}})
b = gun("419284751")
print("B quick:", b["life"], "rows:", d["fix_act_info"])
print("contract:", d["item_with_user_info"][0]["number"])
assert b["life"] == str(handlers.FIX_LIFE_FULL) and b["fix_end_time"] != "0"
assert len(d["fix_act_info"]) == 1, "quick 不该写行"
# B: gun 369 lv115 n1 life50 → 缺血比 26/76≈0.34 < 0.45 → 成本截 0
d_mp = mp0 - int(d["user_info"]["mp"])
d_part = part0 - int(d["user_info"]["part"])
print("delta mp=%d part=%d（A 开工 145/51 + B 截 0）" % (d_mp, d_part))
assert d_mp == 145 and d_part == 51
assert d["item_with_user_info"][0]["number"] == "9"
print("OK 全部断言通过")
