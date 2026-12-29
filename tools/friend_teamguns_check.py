"""Friend/teamGuns 与官方抓包逐行比对（只读门禁）。

用法（任意 CWD）:
    python tools/friend_teamguns_check.py

对照测试副本的 .tmp/teamguns_raw.json（须单独提供既有脱敏测试输入）
与当前 handlers.friend_team_guns 的回包。以下任一条件不满足即退出码 1：
  1. 纯铁血好友（抓包枪行 0、sangvis 行 >0）的下发枪行必须为 0；
     38 个「group1 无真实枪行」好友的下发 group1 枪行也必须为 0。
  2. 其余好友的真实枪行相对抓包缺失 0（多余也计失败，防止串好友）。
  3. sangvis 行（376）缺失 0、多余 0。
  4. 仍有补位行时，任何补位行的 gun_level 不得为 1（用户反馈的 1 级假人形）；
     当前期望补位只剩 group2 的 38 行。
脚本只读：不写 L1 / battle_state / friends.json / friend_state。
"""
import io
import json
import os
import sys
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_isolation import local_regular, require_isolated_root
from test_copy_runtime import enter_copy
from test_copy_inputs import HANDOFF
PASSES = []
FAILS = []


def check(name, cond, detail=""):
    if cond:
        PASSES.append(name)
        print("  PASS  %-58s %s" % (name, detail))
    else:
        FAILS.append("%s %s" % (name, detail))
        print("  FAIL  %-58s %s" % (name, detail))


def gun_key(r):
    return (str(r["user_id"]), int(r["group_id"]), int(r["gun_id"]),
            int(r["id"]), int(r["location"]))


def sang_key(r):
    return (str(r["user_id"]), int(r["group_id"]), int(r["sangvis_id"]),
            int(r["id"]), int(r["location"]), int(r["position"]))


def main():
    root = require_isolated_root()
    rel, requirement = HANDOFF['tools/friend_teamguns_check.py']
    RAW = root / rel
    if local_regular(root, RAW, missing=True) is None:
        print(f'输入缺失，未运行：{rel}（{requirement}）')
        return 1
    enter_copy(root)
    import handlers as H
    with io.open(RAW, encoding="utf-8") as f:
        raw = json.load(f)
    gw = raw["gun_with_friend"]
    raw_guns = gw["guns_with_friend_available"]
    raw_sang = gw["sangvis_with_friend_available"]

    resp = H.friend_team_guns("9900001", {})
    served_guns = resp["gun_with_friend"]["guns_with_friend_available"]
    served_sang = resp["gun_with_friend"]["sangvis_with_friend_available"]

    print("[Friend/teamGuns vs %s]" % RAW)
    check("raw capture has 567 gun rows", len(raw_guns) == 567,
          "rows=%d" % len(raw_guns))
    check("raw capture has 376 sangvis rows", len(raw_sang) == 376,
          "rows=%d" % len(raw_sang))

    # 1) 纯铁血好友：抓包枪行 0 且 sangvis 行 >0，下发枪行必须 0。
    raw_gun_by = Counter(str(r["user_id"]) for r in raw_guns)
    raw_sang_by = Counter(str(r["user_id"]) for r in raw_sang)
    served_gun_by = Counter(str(r["user_id"]) for r in served_guns)
    pure_sang = sorted(u for u in raw_sang_by if raw_gun_by[u] == 0)
    pure_bad = [(u, served_gun_by[u]) for u in pure_sang if served_gun_by[u]]
    check("pure-sangvis friends get 0 gun rows", not pure_bad,
          "friends=%d bad=%s" % (len(pure_sang), pure_bad[:6]))

    # 38 个 group1 无真实枪行好友（22 个零枪 + 16 个只有 group2 枪行）：
    # 客户端会拿 group1 sangvis 行把 Friend+0x68 建成 SangvisTeam，任何
    # group1 补位枪都会把它顶掉。
    all_uids = set(raw_gun_by) | set(raw_sang_by)
    g1_gun_uids = {str(r["user_id"]) for r in raw_guns
                   if int(r["group_id"]) == 1}
    no_g1_gun = sorted(all_uids - g1_gun_uids)
    served_g1_by = Counter(str(r["user_id"]) for r in served_guns
                           if int(r["group_id"]) == 1)
    no_g1_bad = [(u, served_g1_by[u]) for u in no_g1_gun if served_g1_by[u]]
    check("group1-sangvis friends get 0 group-1 gun rows", not no_g1_bad,
          "friends=%d bad=%s" % (len(no_g1_gun), no_g1_bad[:6]))

    # 2) 真实枪行逐行比对：缺失 0、多余 0（防止串好友/串组）。
    served_real = [r for r in served_guns if int(r["id"]) < 780000000]
    raw_gc = Counter(map(gun_key, raw_guns))
    served_gc = Counter(map(gun_key, served_real))
    missing = sum((raw_gc - served_gc).values())
    extra = sum((served_gc - raw_gc).values())
    check("real gun rows match raw (missing 0, extra 0)",
          missing == 0 and extra == 0,
          "raw=%d real=%d missing=%d extra=%d"
          % (len(raw_guns), len(served_real), missing, extra))
    raw_uid = Counter((gun_key(r)[0],) + gun_key(r) for r in raw_guns)
    served_uid = Counter((gun_key(r)[0],) + gun_key(r) for r in served_real)
    pure_set = set(pure_sang)
    nonpure_missing = [(k[0], n) for k, n in (raw_uid - served_uid).items()
                       if k[0] not in pure_set]
    check("every non-pure friend keeps all real gun rows",
          not nonpure_missing,
          "missing=%s" % nonpure_missing[:6])

    # 3) 铁血行逐行比对：376 条缺失 0、多余 0，且没有 7.8 亿段合成 id。
    raw_sc = Counter(map(sang_key, raw_sang))
    served_sc = Counter(map(sang_key, served_sang))
    sang_missing = sum((raw_sc - served_sc).values())
    sang_extra = sum((served_sc - raw_sc).values())
    check("sangvis rows match raw (missing 0, extra 0)",
          sang_missing == 0 and sang_extra == 0,
          "raw=%d served=%d missing=%d extra=%d"
          % (len(raw_sang), len(served_sang), sang_missing, sang_extra))
    sang_g1 = sum(1 for r in served_sang if int(r["group_id"]) == 1)
    sang_g2 = sum(1 for r in served_sang if int(r["group_id"]) == 2)
    check("sangvis group split is 191/185",
          sang_g1 == 191 and sang_g2 == 185,
          "g1=%d g2=%d" % (sang_g1, sang_g2))
    check("served sangvis ids are all real",
          all(int(r["id"]) < 780000000 for r in served_sang), "")

    # 4) 补位行：只剩 group2 的 38 行，且不得带 gun_level=1。
    fill = [r for r in served_guns if int(r["id"]) >= 780000000]
    fill_lv1 = [r for r in fill if int(r.get("gun_level") or 0) == 1]
    check("fill rows never carry gun_level 1", not fill_lv1,
          "fill=%d lv1=%d sample=%s"
          % (len(fill), len(fill_lv1),
             [(r["user_id"], r["id"]) for r in fill_lv1[:6]]))
    fill_g1 = [r for r in fill if int(r["group_id"]) == 1]
    check("no group-1 fill rows remain", not fill_g1,
          "fill_g1=%d sample=%s"
          % (len(fill_g1),
             [(r["user_id"], r["id"]) for r in fill_g1[:6]]))
    check("served gun total is 567 real + 38 group-2 fill",
          len(served_real) == 567 and len(fill) == 38
          and all(int(r["group_id"]) == 2 for r in fill),
          "real=%d fill=%d total=%d"
          % (len(served_real), len(fill), len(served_guns)))

    print("\n%d passed, %d failed" % (len(PASSES), len(FAILS)))
    if FAILS:
        for f in FAILS:
            print("  FAIL: %s" % f)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
