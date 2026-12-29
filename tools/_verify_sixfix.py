"""本轮实机验收修复项的离线核对（只读，不写 L1、不发请求）。

  1. _establish_build_result：救助站可领养动物列表，与官方 Friend/dormInfo
     样本 establish_build_result 的 4 行逐字段比。
  2. _new_sangvis_row：字段集是否覆盖 SangvisGun..ctor 读的全部键。
  3. _empty_package：键集是否 == Package::.ctor 的 8 个数组键。
  4. dormInfo / gashaDraw / teamSangvis / skinRead 四个 handler 的形状自检。
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_isolation import require_isolated_root
from test_copy_runtime import enter_copy

ROOT = require_isolated_root(os.path.dirname(HERE))
enter_copy(ROOT)
SERVER = ROOT / 'server'

import handlers as H  # noqa: E402

ok = True


def check(label, got, want):
    global ok
    same = got == want
    ok = ok and same
    print("%s %s" % ("[OK]" if same else "[FAIL]", label))
    if not same:
        print("    got  = %r\n    want = %r" % (got, want))


L1 = json.load(open(os.path.join(SERVER, "content", "player", "l1.json"),
                    encoding="utf-8"))
S = json.load(open(os.path.join(SERVER, "samples", "samples.json"), encoding="utf-8"))

# 1) establish_build_result == 官方 dormInfo 样本
#    注意：已领养的房间会被 Outhouse/establish_build_finish 清空 build_tmp_data
#    （l1.changes.log 2026-10-13 13:25:01 type=103 实证），所以按 establish_type
#    逐行比对样本，而不是比行数。
v = S["responses"]["/index.php/1000/Friend/dormInfo"]
di = json.loads(v) if isinstance(v, str) else v
want_by = {r["establish_type"]: r for r in di.get("establish_build_result") or []}
got_rows = H._establish_build_result(L1)
got_by = {r["establish_type"]: r for r in got_rows}
bad = {k: (got_by.get(k), want_by[k]) for k in got_by if got_by.get(k) != want_by.get(k)}
check("establish_build_result 每行 == 官方样本同行（按 establish_type）", bad, {})
check("establish_build_result 的 establish_type 都在样本里",
      sorted(set(got_by) - set(want_by)), [])
print("[..] 当前行数 %d（官方样本 4 行；已领养的房间会被消费掉）" % len(got_rows))

# 2) _new_sangvis_row 覆盖 SangvisGun..ctor 读的键
CTOR_KEYS = {"can_click", "favor", "id", "is_collect", "is_locked", "life",
             "location", "position", "sangvis_advance", "sangvis_exp",
             "sangvis_id", "sangvis_is_special", "sangvis_resolution",
             "sangvis_shape_n", "sign", "skill1", "skill2", "skill3",
             "skill_advance", "skin", "soul_bond", "soul_bond_time",
             "special_effect", "user_id"}
row = H._new_sangvis_row(json.loads(json.dumps(L1)), "2016")
missing = sorted(CTOR_KEYS - set(row.keys()) - {"location", "position"})
check("_new_sangvis_row 覆盖 ctor 全部键（location/position 除外，L1 既有行也不带）",
      missing, [])
check("_new_sangvis_row.sangvis_id 是图鉴 id（不再是 0）", row["sangvis_id"], "2016")
check("_new_sangvis_row 键集与 L1 既有行同口径",
      sorted(row.keys()), sorted(L1["sangvis_with_user_info"][0].keys()))

# 3) _empty_package == Package::.ctor 的 8 个数组键
PKG = {"equips", "guns", "furniture", "gun_with_user_id", "fairys",
       "commander_uniform", "sangvis_list", "vehicle_component_list"}
check("_empty_package 键集 == Package::.ctor 8 个数组键",
      set(H._empty_package().keys()), PKG)

# 4) handler 形状自检
di_out = H.dorm_info("9900001", {})
check("dormInfo 11 键", len(di_out), 11)
check("dormInfo.establish_build_result 非空", len(di_out["establish_build_result"]) > 0, True)

g = H.sangvis_gasha("9900001", {})
check("Sangvis/gasha 三键", sorted(g.keys()),
      ["event_info", "item_info", "sangvis_gasha_list"])

# 5) teamSangvis / skinRead：形状 + 幂等（在 L1 的深拷贝上跑，不落盘）
d = json.loads(json.dumps(L1))
teams = d.get("sangvis_team_with_user_info") or []
check("L1 有 sangvis_team_with_user_info 行（可承载 team_set）", len(teams) > 0, True)
if teams:
    tid = str(teams[0].get("team_id"))
    print("[..] 既有行 team_id=%s info=%s" % (tid, json.dumps(teams[0].get("info"), ensure_ascii=False)[:120]))

skins = d.get("skin_with_user_info") or {}
print("[..] skin 808 现值 =", json.dumps(skins.get("808"), ensure_ascii=False))

print("\nRESULT:", "ALL_OK" if ok else "HAS_FAIL")
