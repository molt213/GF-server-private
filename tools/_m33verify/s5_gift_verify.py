"""S5 独立复核：Dorm/giftToGun + Dorm/giftToSangvis 干跑。

沿用 tools/test_fixwiring.py 的打桩手法：state.mutate 换成内存桩，绝不落盘。
先验证打桩生效（l1.json 哈希不变 + handlers.state is state），再调业务函数。
只读运行，不改任何服务端文件。
"""
import hashlib
import json
import os
import sys

from pathlib import Path

sys.path.insert(0, str(Path(__file__).absolute().parents[1]))
from test_isolation import require_isolated_root
from test_copy_runtime import enter_copy

ROOT = require_isolated_root()
enter_copy(ROOT)

import state  # noqa: E402
import handlers  # noqa: E402

L1 = str(ROOT / 'server/content/player/l1.json')
STC5087 = str(ROOT / 'server/data/stc/5087.json')


def sha(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


# ---------------------------------------------------------------- 打桩生效
d = {
    "user_info": {"mp": "1000"},
    "gun_with_user_info": [
        # 誓约后（toplimit 2000000），未满
        {"id": "1001", "gun_id": "118", "favor": "999000",
         "favor_toplimit": "2000000", "max_favor": "1000000", "soul_bond": "1"},
        # 已封顶
        {"id": "1002", "gun_id": "369", "favor": "2000000",
         "favor_toplimit": "2000000", "max_favor": "2000000", "soul_bond": "1"},
        # 誓约前封顶口径
        {"id": "1003", "gun_id": "357", "favor": "1000000",
         "favor_toplimit": "1000000", "max_favor": "1000000", "soul_bond": "0"},
        # 溢出夹紧：995000 + 10000 应夹到 1000000
        {"id": "1004", "gun_id": "20010", "favor": "995000",
         "favor_toplimit": "1000000", "max_favor": "1000000"},
        # favor_toplimit 缺失/0
        {"id": "1005", "gun_id": "20011", "favor": "0"},
    ],
    "sangvis_with_user_info": [
        {"id": "4493", "sangvis_id": "1001", "favor": "990000",
         "favor_toplimit": "1000000", "max_favor": "1000000"},
        {"id": "5187300", "sangvis_id": "3001", "favor": "1000000",
         "favor_toplimit": "1000000", "max_favor": "1000000"},
        {"id": "777", "sangvis_id": "3007", "favor": "500"},
    ],
    "gift_with_user_info": [
        {"item_id": "100003", "number": "5"},
        {"item_id": "100001", "number": "2"},
        {"item_id": "100004", "number": "0"},
    ],
    "item_with_user_info": [{"id": "1", "item_id": "4", "number": "10"}],
}

CALLS = []


def fake_mutate(fn, note=""):
    CALLS.append(note)
    return fn(d)


state.mutate = fake_mutate
# G-S3/S5 修复后：誓约无戒指、送礼拒绝/留痕等会走 state.log_note，为守住本脚本
# 「只读真档」的原意把它一并打桩（真 l1.changes.log 不该被干跑写）。
NOTE_CALLS = []
state.log_note = lambda note: NOTE_CALLS.append(note)
assert state.mutate is fake_mutate, "打桩未生效"
assert handlers.state is state, "handlers.state 不是同一模块"

h_before = sha(L1)
mtime_before = os.path.getmtime(L1)

# 先跑一单，随后比对文件哈希，确认桩函数不会落盘
r0 = handlers.dorm_gift_to_gun("u", {"item_id": 100003, "gun_with_user_id": 1001,
                                     "num": 1, "new": 1})
h_after = sha(L1)
mtime_after = os.path.getmtime(L1)
print("STUB-CHECK l1.json sha 前后: %s -> %s  一致=%s"
      % (h_before[:12], h_after[:12], h_before == h_after))
print("STUB-CHECK l1.json mtime 前后: %s -> %s  一致=%s"
      % (mtime_before, mtime_after, mtime_before == mtime_after))
assert h_before == h_after and mtime_before == mtime_after, "打桩落盘了，危险！"
print("STUB-CHECK mutate 记录:", CALLS)
print("STUB-CHECK 响应键:", sorted(r0.keys()))
print("STUB-CHECK 首单后 gun1001 favor=%s gift100003 number=%s"
      % (d["gun_with_user_info"][0]["favor"],
         d["gift_with_user_info"][0]["number"]))
assert d["gun_with_user_info"][0]["favor"] == "1009000", d["gun_with_user_info"][0]
assert d["gift_with_user_info"][0]["number"] == "4", d["gift_with_user_info"][0]
print()

# ------------------------------------------------ 5087 favor 列独立交叉核对
tbl = json.load(open(STC5087, encoding="utf-8"))
rows = tbl["rows"]
print("5087 nrows=%s 实际行数=%d 列数=%s" % (tbl["nrows"], len(rows), tbl["ncols"]))
fav = {str(r[0]): r[4] for r in rows}
print("独立读表 favor 列（r[4]）:", {k: fav[k] for k in
      ("100001", "100002", "100003", "100004", "10000001", "200001") if k in fav})
mismatch = []
for iid in ("100001", "100002", "100003", "100004", "1", "200001",
            "100005", "100009", "400001"):
    got = handlers._gift_favor(iid)
    exp = fav.get(iid)
    ok = (got == exp)
    if not ok:
        mismatch.append((iid, got, exp))
    print("  _gift_favor(%s)=%s  独立读表=%s  %s" % (iid, got, exp, "OK" if ok else "MISMATCH"))
print("  未知道具 _gift_favor(999999)=%s (期望 0)" % handlers._gift_favor("999999"))
print("  表内不存在 id 10000001 -> _gift_favor=%s" % handlers._gift_favor("10000001"))
print("  交叉核对 mismatch:", mismatch)
print()

# ------------------------------------------------------------- 人形送礼用例
G = {g["id"]: g for g in d["gun_with_user_info"]}
F = {r["item_id"]: r for r in d["gift_with_user_info"]}


def fav_of(gid):
    return int(G[gid]["favor"]) if gid in G else "NO-SUCH-GUN"


def num_of(iid):
    return F[iid]["number"] if iid in F else "ABSENT"


def reset_stock():
    """每单前把礼物库存恢复基线，保证各用例相互独立。"""
    for r in d["gift_with_user_info"]:
        r["number"] = {"100003": "5", "100001": "2", "100004": "0"}[r["item_id"]]


def case(title, req):
    reset_stock()
    before_f = fav_of(str(req.get("gun_with_user_id")))
    before_n = num_of(str(req.get("item_id")))
    try:
        out = handlers.dorm_gift_to_gun("u", req)
        raised = None
    except Exception as e:            # 会被 gfserver._route 兜成 500
        out, raised = None, "%s: %s" % (type(e).__name__, e)
    after_f = fav_of(str(req.get("gun_with_user_id")))
    after_n = num_of(str(req.get("item_id")))
    delta = (after_f - before_f) if isinstance(before_f, int) and isinstance(after_f, int) else "n/a"
    print("CASE %-34s favor %s->%s (+%s)  num %s->%s  raised=%s  status=%s"
          % (title, before_f, after_f, delta, before_n, after_n,
             raised, (out or {}).get("status") if isinstance(out, dict) else "n/a"))
    return out, raised, delta


print("== Dorm/giftToGun ==")
case("G1 未满 100003 x1", {"item_id": 100003, "gun_with_user_id": 1001, "num": 1, "new": 1})
case("G1 100003 x3", {"item_id": 100003, "gun_with_user_id": 1001, "num": 3, "new": 1})
case("G2 已封顶 100003 x1", {"item_id": 100003, "gun_with_user_id": 1002, "num": 1, "new": 1})
case("G3 誓约前封顶 100003 x1", {"item_id": 100003, "gun_with_user_id": 1003, "num": 1, "new": 1})
case("G4 溢出夹紧 995000+10000", {"item_id": 100003, "gun_with_user_id": 1004, "num": 1, "new": 1})
case("G5 toplimit 缺失 favor 0+10000", {"item_id": 100003, "gun_with_user_id": 1005, "num": 1, "new": 1})
case("G1 100001(1000) x2", {"item_id": 100001, "gun_with_user_id": 1001, "num": 2, "new": 1})
case("G1 100004(30000) 库存0 x1", {"item_id": 100004, "gun_with_user_id": 1001, "num": 1, "new": 1})
case("G1 100004(30000) 库存0 x2", {"item_id": 100004, "gun_with_user_id": 1001, "num": 2, "new": 1})
case("未知道具 999999 x1", {"item_id": 999999, "gun_with_user_id": 1001, "num": 1, "new": 1})
case("不存在的枪 9999", {"item_id": 100003, "gun_with_user_id": 9999, "num": 1, "new": 1})
case("num=0", {"item_id": 100003, "gun_with_user_id": 1001, "num": 0, "new": 1})
case("num=-3", {"item_id": 100003, "gun_with_user_id": 1001, "num": -3, "new": 1})
case("num='1.5' 浮点串", {"item_id": 100003, "gun_with_user_id": 1001, "num": "1.5", "new": 1})
case("item_id='abc'", {"item_id": "abc", "gun_with_user_id": 1001, "num": 1, "new": 1})
case("item_id 缺失", {"gun_with_user_id": 1001, "num": 1, "new": 1})
case("num 缺失", {"item_id": 100003, "gun_with_user_id": 1001, "new": 1})
print()

# ----------------------------------------------------------- 铁血送礼用例
S = {s["id"]: s for s in d["sangvis_with_user_info"]}


def sfav(sid):
    return int(S[sid]["favor"]) if sid in S else "NO-SUCH-SV"


def svcase(title, req):
    reset_stock()
    before_f = sfav(str(req.get("sangvis_with_user_id")))
    before_n = num_of(str(req.get("item_id")))
    try:
        out = handlers.dorm_gift_to_sangvis("u", req)
        raised = None
    except Exception as e:
        out, raised = None, "%s: %s" % (type(e).__name__, e)
    after_f = sfav(str(req.get("sangvis_with_user_id")))
    after_n = num_of(str(req.get("item_id")))
    delta = (after_f - before_f) if isinstance(before_f, int) and isinstance(after_f, int) else "n/a"
    print("CASE %-34s favor %s->%s (+%s)  num %s->%s  raised=%s  status=%s"
          % (title, before_f, after_f, delta, before_n, after_n,
             raised, (out or {}).get("status") if isinstance(out, dict) else "n/a"))
    return out, raised


print("== Dorm/giftToSangvis ==")
svcase("S1 990000+10000=夹到 1000000", {"user_id": "u", "item_id": 100003,
                                        "sangvis_with_user_id": 4493, "num": 1})
svcase("S2 已封顶 x1", {"user_id": "u", "item_id": 100003,
                        "sangvis_with_user_id": 5187300, "num": 1})
svcase("S3 无 toplimit favor 500", {"user_id": "u", "item_id": 100003,
                                    "sangvis_with_user_id": 777, "num": 1})
svcase("S3 无 toplimit 100001(1000)", {"user_id": "u", "item_id": 100001,
                                       "sangvis_with_user_id": 777, "num": 1})
svcase("不存在的铁血 999", {"user_id": "u", "item_id": 100003,
                            "sangvis_with_user_id": 999, "num": 1})
svcase("未知道具 999999", {"user_id": "u", "item_id": 999999,
                           "sangvis_with_user_id": 4493, "num": 1})
svcase("item_id='abc'", {"user_id": "u", "item_id": "abc",
                         "sangvis_with_user_id": 4493, "num": 1})
print()

# --------------------------------------------------- 缺 gift_with_user_info 行
d.pop("gift_with_user_info")
fav_pre = G["1001"]["favor"]
r = handlers.dorm_gift_to_gun("u", {"item_id": 100003, "gun_with_user_id": 1001,
                                    "num": 1, "new": 1})
print("NO-GIFT-ROW 键被重建:", "gift_with_user_info" in d, d.get("gift_with_user_info"))
print("NO-GIFT-ROW 内存桩内 gun1001 favor: %s -> %s (delta=%d)"
      % (fav_pre, G["1001"]["favor"], int(G["1001"]["favor"]) - int(fav_pre)))
print("NO-GIFT-ROW 返回是否含 status:", "status" in r,
      "| 响应体来自 state.load()（真实 l1.json，非桩）:", len(r.get("gift_with_user_info") or []), "行")
print()

# --------------------------------- 相邻：Gun/contract 重复调用时 toplimit 翻倍
c = {"id": "2001", "gun_id": "118", "favor": "1000000",
     "favor_toplimit": "1000000", "max_favor": "1000000", "soul_bond": "0"}
d["gun_with_user_info"].append(c)
for i in (1, 2, 3):
    handlers.gun_contract("u", {"gun_with_user_id": 2001})
    print("CONTRACT x%d -> favor_toplimit=%s soul_bond=%s favor=%s"
          % (i, c["favor_toplimit"], c["soul_bond"], c["favor"]))
print()

h_final = sha(L1)
print("FINAL l1.json sha 一致=%s ; mutate 调用次数=%d" % (h_final == h_before, len(CALLS)))
print("FINAL 全部 mutate 记录:")
for c in CALLS:
    print("   ", c)
