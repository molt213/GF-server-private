"""救助站（可领养动物）数据闭合核对 —— 只读，不写 L1、不发请求。

核对 handlers.py:449-477 的规则声明：
  1. parameter_1 与 parameter_2 是同下标平行表（下标 0 是占位 "0"）；
  2. `parameter_2[i]` 恒等于 `furniture(parameter_1[i][0]).bonus_id`（对 102~105
     四房全部对逐对核，声明是「36 对，0 处不符」）；
  3. parameter_1[i] = "<furniture_id>,<权重>,<build_coin>,<gem>"；
  4. L1 的 build_tmp_data == "<furniture_id>,<build_coin>,<gem>,<establish_type>,
     <pet_name>"，且与官方样本（Index/index 的 outhouse_establish_info 与
     Friend/dormInfo 的 establish_build_result）逐字一致；
  5. 挑中的 4 件家具在 furniture.json 里真实存在（客户端 PetInfo..ctor 查不到会
     报「设施产出家具id错误：」）。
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

L1 = json.load(open(os.path.join(SERVER, "content", "player", "l1.json"),
                    encoding="utf-8"))
FUR = {str(r["id"]): r for r in json.load(
    open(os.path.join(SERVER, "data", "stc", "furniture.json"), encoding="utf-8"))}
S = json.load(open(os.path.join(SERVER, "samples", "samples.json"), encoding="utf-8"))

ok = True


def check(label, got, want):
    global ok
    same = got == want
    ok = ok and same
    print("%s %s\n    got  = %r\n    want = %r" % ("[OK]" if same else "[FAIL]", label, got, want))


rooms = {str(r.get("establish_type")): r
         for r in L1.get("outhouse_establish_info") or []
         if str(r.get("room_id")) == "1"}

# 1+2+3) 逐对核 parameter_1[i] ↔ parameter_2[i]
bad_pairs, bad_len, total = [], [], 0
for et in ("102", "103", "104", "105"):
    row = rooms.get(et)
    p1 = [c.split(",") for c in str(row.get("parameter_1") or "").split("|") if c]
    p2 = str(row.get("parameter_2") or "").split(",")
    if len(p1) != len(p2):
        bad_len.append((et, len(p1), len(p2)))
    for i, a in enumerate(p1):
        if len(a) < 4 or i >= len(p2) or a[0] in ("", "0"):
            continue
        total += 1
        want = str((FUR.get(a[0]) or {}).get("bonus_id"))
        if want != p2[i]:
            bad_pairs.append((et, a[0], p2[i], want))
check("平行表长度一致（parameter_1 vs parameter_2）", bad_len, [])
check("parameter_2[i] == furniture(parameter_1[i][0]).bonus_id（%d 对）" % total,
      bad_pairs, [])

# 4) L1 的 build_tmp_data 与官方样本逐字一致
v = S["responses"]["/index.php/1000/Index/index"]
idx = json.loads(v) if isinstance(v, str) else v
samp_idx = {str(r.get("establish_type")): r.get("build_tmp_data")
            for r in idx.get("outhouse_establish_info") or []
            if str(r.get("room_id")) == "1" and r.get("build_tmp_data") not in (None, "", "null")}
for et in ("102", "103", "104", "105"):
    check("L1[%s].build_tmp_data == 官方 Index/index 样本" % et,
          rooms[et].get("build_tmp_data"), samp_idx.get(et))

v2 = S["responses"]["/index.php/1000/Friend/dormInfo"]
di = json.loads(v2) if isinstance(v2, str) else v2
samp_di = {str(r.get("establish_type")): r for r in di.get("establish_build_result") or []}
for et in ("102", "103", "104", "105"):
    btd = str(rooms[et].get("build_tmp_data"))
    parts = btd.split(",")
    r = samp_di.get(et) or {}
    check("dormInfo 样本 %s 行与 L1 build_tmp_data 拆解一致" % et,
          [r.get("furniture_id"), r.get("build_coin"), r.get("gem"),
           r.get("establish_type"), r.get("pet_name")], parts)

# 5) 挑中的家具真实存在 + 与 _rescue_build_tmp 的输出一致
for et, fid in sorted(H.RESCUE_PET_FURNITURE.items()):
    check("家具 %s 存在（房 %s）" % (fid, et), fid in FUR, True)
    check("_rescue_build_tmp(房 %s) == L1 现值" % et,
          H._rescue_build_tmp(rooms[et]), rooms[et].get("build_tmp_data"))

# 6) 幂等：对当前 L1 再跑一次 settle_rescue_pets 应补 0 行
check("settle_rescue_pets 幂等（当前状态应补 0 行）",
      H.settle_rescue_pets(json.loads(json.dumps(L1))), 0)

print("\nRESULT:", "ALL_OK" if ok else "HAS_FAIL")
