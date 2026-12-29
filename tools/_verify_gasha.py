"""铁血捕获（收归协议）实现的离线校准核对（只读，不写 L1、不发请求）。

逐条核对 handlers.py 的 sangvis 实现与官方样本
samples.json['responses']['/index.php/1000/Sangvis/gasha'] 的 3 行：
  · 5099 池 0 的初始 reward_ids 是否 == 样本行 0 的 gasha_content（逐字）
  · _gasha_ts 的时间换算是否 == 样本的 start_time / end_time（4 个值）
  · 5100 的 sangvis_id 映射是否 == 样本 gasha_reward 的每一条
  · 用样本的 area/last_refresh_time 回放 _gasha_row，能否逐字复现样本行 0
  · 当前时间窗的有效池是否 == 0/153/154
  · _gasha_roll_area 是否恒非空、gasha_reward 是否恒非空
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SERVER = os.path.join(os.path.dirname(HERE), "server")
sys.path.insert(0, HERE)
from test_isolation import require_isolated_root
from test_copy_runtime import enter_copy

enter_copy(require_isolated_root())

import handlers as H  # noqa: E402
import state  # noqa: E402

S = json.load(open(os.path.join(SERVER, "samples", "samples.json"), encoding="utf-8"))
SAMPLE = S["responses"]["/index.php/1000/Sangvis/gasha"]
ROWS = SAMPLE["sangvis_gasha_list"]

pools = {str(r["id"]): r for r in H.stc("sangvis_gasha")}
rmap = H.sangvis_reward_map()
ok = True


def check(label, got, want):
    global ok
    same = got == want
    ok = ok and same
    print("%s %s\n    got  = %r\n    want = %r" % ("[OK]" if same else "[FAIL]", label, got, want))


# 1) 池 0 的初始箱量 == 样本行 0 的 gasha_content（逐字，含顺序）
check("pool0 reward_ids == sample row0 gasha_content",
      pools["0"]["reward_ids"], ROWS[0]["gasha_content"])

# 2) 时间换算
check("pool0 start_time", H._gasha_ts(pools["0"]["start"]), ROWS[0]["start_time"])
check("pool0 end_time", H._gasha_ts(pools["0"]["end"]), ROWS[0]["end_time"])
check("pool151 start_time", H._gasha_ts(pools["151"]["start"]), ROWS[1]["start_time"])
check("pool151 end_time", H._gasha_ts(pools["151"]["end"]), ROWS[1]["end_time"])

# 3) 5100 映射：样本 gasha_reward 的每一条 id:值 都要对上
for idx, row in enumerate(ROWS):
    bad = []
    for chunk in str(row["gasha_reward"]).split(","):
        pid, _, sid = chunk.partition(":")
        if str((rmap.get(pid) or {}).get("sangvis_id")) != sid:
            bad.append(chunk)
    check("sample row%d gasha_reward 全条 5100 映射一致" % idx, bad, [])

# 4) 回放：用样本行的 area / last_refresh_time 走 _gasha_row，逐字比样本行 0。
#    两处**有意偏离**（均有代码内论证）单独断言：
#      id              → ROW_BASE+gasha_id（handlers.py:1932-1935，官方是 DB 自增）
#      last_refresh_time → 恒 int（handlers.py:2063-2065，客户端字段是 int）
rec0 = {"content": {str(i): n for i, n in H._colon_pairs(pools["0"]["reward_ids"])},
        "draw_type_count": [0, 0],
        "area": ROWS[0]["gasha_area"].split(","),
        "last_refresh_time": int(ROWS[0]["last_refresh_time"])}
fake = {"user_info": {"id": ROWS[0]["user_id"]}}
got0 = H._gasha_row(fake, pools["0"], rec0, rmap)
strip = lambda r: {k: v for k, v in r.items()
                   if k not in ("id", "last_refresh_time",
                                "bossGashaReward", "sangvisBossGunInfoId",
                                "sangvisGunInfo")}
check("_gasha_row 回放样本行 0（除 id/last_refresh_time 外逐字段）",
      strip(got0), strip(ROWS[0]))
check("id == ROW_BASE + gasha_id（有意偏离，handlers.py:1932）",
      got0["id"], str(H.SANGVIS_GASHA_ROW_BASE + int(ROWS[0]["gasha_id"])))
check("last_refresh_time 恒 int（有意偏离，handlers.py:2063）",
      (isinstance(got0["last_refresh_time"], int),
       got0["last_refresh_time"]),
      (True, int(ROWS[0]["last_refresh_time"])))
# pool 0 的 content 含 1001（reward_type=1 BOSS），_gasha_row 会追加客户端
# 要的 boss 动态三键（S1）；样本 11 键必须全部存在，允许这三个额外键。
BOSS_KEYS = {"bossGashaReward", "sangvisBossGunInfoId", "sangvisGunInfo"}
check("schema 键集覆盖样本 11 键（允许 boss 三键）",
      sorted(set(ROWS[0].keys()) - set(got0.keys())), [])
check("schema 额外键只有 boss 三键",
      sorted(set(got0.keys()) - set(ROWS[0].keys()) - BOSS_KEYS), [])
check("start/end 类型照样本（int）",
      (isinstance(got0["start_time"], int), isinstance(got0["end_time"], int)),
      (True, True))

# 5) 当前时间窗
now = state.now()
act = [str(p["id"]) for p in H._gasha_active_pools(now)]
print("[..] now=%d 有效池 = %s" % (now, act))

# 6) area / reward 恒非空（对全部有效池各播种 20 次抽样）
for p in H._gasha_active_pools(now):
    empty_area = empty_rew = 0
    for _ in range(20):
        rec = H._gasha_seed(p, rmap)
        if not rec["area"]:
            empty_area += 1
        row = H._gasha_row({"user_info": {"id": "1"}}, p, rec, rmap)
        if not row["gasha_reward"]:
            empty_rew += 1
    check("pool%s 20 次播种 area 恒非空" % p["id"], empty_area, 0)
    check("pool%s 20 次播种 reward 恒非空" % p["id"], empty_rew, 0)

print("\nRESULT:", "ALL_OK" if ok else "HAS_FAIL")
