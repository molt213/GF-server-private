#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""verify_gasha_draw.py — 采购抽奖（Dorm/gasha_draw）修复只读验收器。

用法（在测试副本根目录运行）：
    python -X utf8 -I tools/verify_gasha_draw.py [--data 静态数据目录]

导入前复制处理器及采购静态表到独立服务根。只使用合成档，不接触原玩家目录。
检查两层抽取、分解、计费和兑换券。缺输入或任一断言失败均返回非零。
"""
import argparse
import ast
import copy
import hashlib
import inspect
import json
import os
import random
import shutil
import sys
import tempfile
import textwrap
import traceback
from pathlib import Path
from unittest.mock import patch

TOOLS_DIR = Path(__file__).absolute().parent
sys.path.insert(0, str(TOOLS_DIR))
from test_isolation import IsolationError, require_isolated_root
from test_copy_runtime import enter_copy

GF_DIR = TOOLS_DIR.parent                      # .../gfserver
SERVER_DIR = GF_DIR / "server"
L1_FILE = SERVER_DIR / "content" / "player" / "l1.json"
SKIN_OK_FILE = SERVER_DIR / "data" / "gasha_skin_ok.json"

H = None          # handlers 模块（main 中赋值）
STATE = None      # state 模块（main 中赋值）
_NOTES = []       # state.log_note 打桩后的记录
_MEM = {"d": None}

GASHA_PRICE_KEYS = {
    "id", "item_id", "item_type", "pool", "exchange_cost", "is_exchange",
    "blackcard_exchange_cost", "is_blackcard_exchange",
}
SUCCESS_KEYS = {
    "furniture", "cosmetic", "cosmetic_item", "decompose",
    "decompose_list", "gift_id", "num", "exchange_tickets",
    "purchase_coin",
}
FAILURE_KEYS = SUCCESS_KEYS - {"purchase_coin"}


class CheckFailure(Exception):
    pass


def check(cond, msg):
    if not cond:
        raise CheckFailure(msg)


# ---------------------------------------------------------------- 只读基础设施
def sha256(path):
    path = Path(path)
    if not path.exists():
        return "<missing>"
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def load_handlers(root=None, data=None):
    """先隔离再导入。battle 启动清理及黑卡预览会通过不同入口读取 L1。"""
    guarded = require_isolated_root(GF_DIR)
    enter_copy(guarded)
    if root is None or data is None:
        raise CheckFailure("load_handlers 需要隔离工作目录和静态数据目录")
    global H, STATE, SKIN_OK_FILE
    for key in ("GF_GASHA_LOWSTAR", "GF_CLIENT_NOW", "GF_BP_NOW"):
        os.environ.pop(key, None)
    server = root / "server"
    (server / "handlers_impl").mkdir(parents=True)
    (server / "data/stc").mkdir(parents=True)
    (server / "data/cdn").mkdir()
    for name in ("handlers.py", "state.py", "daily_data.py", "event_control.py",
                 "event_stc_store.py", "mall_admin_store.py", "fixcost.py",
                 "procurement_themes.py", "achievement_system.py"):
        shutil.copyfile(SERVER_DIR / name, server / name)
    for src in (SERVER_DIR / "handlers_impl").glob("*.py"):
        shutil.copyfile(src, server / "handlers_impl" / src.name)
    for name in ("gasha_skin_ok.json", "stc/skin.json", "stc/furniture.json",
                 "stc/furniture_classes.json", "stc/5087.json", "stc/5005.json",
                 "stc/game_config_info.json", "cdn/stc_package.zip",
                 "cdn/stc_version.json"):
        shutil.copyfile(data / name, server / "data" / name)
    SKIN_OK_FILE = server / "data/gasha_skin_ok.json"
    check(not any(name in sys.modules for name in ("handlers", "handlers_impl", "state", "achievement_system")),
          "请从独立进程运行，禁止复用已加载的处理器")
    sys.path.insert(0, str(server))
    import state as state_mod

    state_mod.L1_FILE = root / "synthetic.json"

    def reject_save(*args, **kwargs):
        raise CheckFailure("采购验收不应写入文件")

    state_mod.save = reject_save

    def _mutate(fn, note=""):
        payload = copy.deepcopy(state_mod.load())
        return fn(payload)

    state_mod.mutate = _mutate
    state_mod.log_note = lambda note="": _NOTES.append(str(note))
    import handlers as handlers_mod
    from handlers_impl import common

    common.L1_FILE = str(state_mod.L1_FILE)

    handlers_mod._save_battle_state = lambda: None
    handlers_mod._clear_battle_l1 = lambda mid: None
    handlers_mod._finish_battle = lambda mid: None
    STATE = state_mod
    H = handlers_mod
    return handlers_mod


# ---------------------------------------------------------------- 内存档
def _load_mem():
    return _MEM["d"]


def _mutate_mem(fn, note=""):
    payload = copy.deepcopy(_MEM["d"])
    result = fn(payload)
    _MEM["d"] = payload
    return result


def with_memory(d, fn):
    """把 state.load / state.mutate 换成仅内存实现，结束后 finally 还原。"""
    old_load, old_mutate = STATE.load, STATE.mutate
    _MEM["d"] = copy.deepcopy(d)
    STATE.load = _load_mem
    STATE.mutate = _mutate_mem
    try:
        return fn(_MEM)
    finally:
        STATE.load, STATE.mutate = old_load, old_mutate
        _MEM["d"] = None


# 一级按默认 200 基点的边界取样。二级候选必须严格属于计划品类。
SKIN = (199, 2)
FURNITURE = (200, 1)


def with_choices(plan, fake, fn):
    """每抽严格一组 randrange → choices，异常退出也恢复两个随机源。"""
    index = 0
    pending = False

    def category(stop):
        nonlocal pending
        check(not pending and index < len(plan), "一级抽取次数或顺序异常")
        check(stop == 10000, "品类抽取范围应为 10000 基点")
        pending = True
        return plan[index][0]

    def prize(seq, weights=None, k=1):
        nonlocal index, pending
        check(pending, "未先抽品类或重复抽奖品")
        kind = plan[index][1]
        check(seq and all(int(row["item_type"]) == kind for row in seq),
              "第 %d 抽候选品类应为 %d" % (index + 1, kind))
        check(k == 1 and len(weights) == len(seq), "二级抽取数量或权重不符")
        picked = fake(seq, weights=weights, k=k)
        check(len(picked) == 1 and picked[0] in seq, "二级奖品不在候选池")
        index += 1
        pending = False
        return picked

    with patch.object(random, "randrange", category), patch.object(random, "choices", prize):
        result = fn()
        check(not pending and index == len(plan), "抽取计划未用完")
        return result


# ---------------------------------------------------------------- 小工具
def new_player(coins=1000, tickets=0, furniture=None, skins=None,
               gifts=None, seq=100):
    items = [{"id": "9000001", "item_id": "41", "number": str(coins),
              "last_recover_time": "0"},
             {"id": "9000002", "item_id": "42", "number": str(tickets),
              "last_recover_time": "0"}]
    return {
        "user_info": {"id": "u-verify"},
        "item_with_user_info": items,
        "furniture_with_user_info": list(furniture or []),
        "skin_with_user_info": dict(skins or {}),
        "gift_with_user_info": list(gifts or []),
        "furniture_id_seq": seq,
        "quest_progress": {},
    }


def item_num(d, iid):
    for it in d.get("item_with_user_info") or []:
        if str(it.get("item_id")) == str(iid):
            return int(it.get("number") or 0)
    return 0


def pool_years_and_prizes():
    pools, prizes = H._gasha_pools()
    newest = max(int(p["id"]) for p in pools)
    return newest, prizes


def native_skins_by_year():
    """按 _gasha_pools 的口径独立重算每个年份自身的皮肤 id 集合。"""
    classes = H.stc("furniture_classes")
    class_year = {}
    for c in classes:
        if int(c.get("is_showed") or 0) != 1:
            continue
        y = int(c.get("years") or 0)
        if y:
            class_year[int(c["id"])] = y
    out = {}
    for s in H.stc("skin"):
        if int(s.get("is_hidden") or 0) == 1:
            continue
        y = class_year.get(int(s.get("class_id") or 0))
        if y:
            out.setdefault(y, set()).add(int(s["id"]))
    return out


def native_skin_prize():
    newest, prizes = pool_years_and_prizes()
    native = native_skins_by_year().get(newest, set())
    for p in prizes:
        if (str(p["pool"]) == str(newest) and int(p["item_type"]) == 2
                and int(p["item_id"]) in native):
            return newest, prizes, native, p
    raise CheckFailure("最新池 %s 没有年份自身皮肤奖品行" % newest)


def return_dict_keys(fn):
    """函数源码里所有 `return {…}` 的直接字典键集合。"""
    src = textwrap.dedent(inspect.getsource(fn))
    tree = ast.parse(src)
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Return) and isinstance(node.value, ast.Dict):
            out.append({
                k.value for k in node.value.keys
                if isinstance(k, ast.Constant) and isinstance(k.value, str)
            })
    return out


# ---------------------------------------------------------------- 断言项
def test_ten_draw():
    newest = pool_years_and_prizes()[0]
    calls = {"n": 0}

    def fake(seq, weights=None, k=1):
        calls["n"] += 1
        return [seq[0]]

    out = {}

    def run(mem):
        res = H.dorm_gasha_draw("u-verify", {"gasha_id": str(newest),
                                    "draw_type": 10})
        out["res"], out["d"] = res, mem["d"]

    with_memory(new_player(coins=1000, tickets=0),
                lambda mem: with_choices([FURNITURE] * 11, fake, lambda: run(mem)))
    res, d = out["res"], out["d"]
    check(len(res["furniture"]) == 11,
          "十连 furtiture 行数=%d" % len(res["furniture"]))
    check(res["num"] == 11, "十连 num=%r" % (res["num"],))
    check(set(res.keys()) == SUCCESS_KEYS,
          "十连响应键=%r" % (sorted(res.keys()),))
    check(item_num(d, 41) == 900, "十连后采购币=%d" % item_num(d, 41))
    check(item_num(d, 42) == 11, "十连后兑换券=%d" % item_num(d, 42))
    check(res["exchange_tickets"] == 11,
          "十连 exchange_tickets=%r" % (res["exchange_tickets"],))
    check(res.get("purchase_coin") == 900,
          "十连 purchase_coin=%r" % (res.get("purchase_coin"),))
    ids = [r["dorm_with_user_id"] for r in res["furniture"]]
    check(len(set(ids)) == 11,
          "十连 dorm_with_user_id 重复: %r" % (ids,))
    check(calls["n"] == 11, "十连抽取次数=%d" % calls["n"])
    note = _NOTES[-1] if _NOTES else ""
    check("抽 11" in note and "新皮肤" in note and "重复皮肤" in note,
          "log_note 未记录抽数/新皮肤/重复皮肤: %r" % (note,))
    return "11 行 / 扣 100 / 券 +11 / 9 键 / num=11"


def test_single_draw():
    newest = pool_years_and_prizes()[0]
    calls = {"n": 0}

    def fake(seq, weights=None, k=1):
        calls["n"] += 1
        return [seq[0]]

    out = {}

    def run(mem):
        res = H.dorm_gasha_draw("u-verify", {"gasha_id": str(newest),
                                    "draw_type": 1})
        out["res"], out["d"] = res, mem["d"]

    with_memory(new_player(coins=1000, tickets=0),
                lambda mem: with_choices([FURNITURE], fake, lambda: run(mem)))
    res, d = out["res"], out["d"]
    check(len(res["furniture"]) == 1,
          "单抽 furtiture 行数=%d" % len(res["furniture"]))
    check(res["num"] == 1, "单抽 num=%r" % (res["num"],))
    check(set(res.keys()) == SUCCESS_KEYS,
          "单抽响应键=%r" % (sorted(res.keys()),))
    check(item_num(d, 41) == 990, "单抽后采购币=%d" % item_num(d, 41))
    check(item_num(d, 42) == 1, "单抽后兑换券=%d" % item_num(d, 42))
    check(res["exchange_tickets"] == 1,
          "单抽 exchange_tickets=%r" % (res["exchange_tickets"],))
    check(calls["n"] == 1, "单抽抽取次数=%d" % calls["n"])
    return "1 行 / 扣 10 / 券 +1 / num=1"


def furniture_weights():
    """按独立静态表校验家具权重，不调用抽奖所用的稀有度函数。"""
    ranks = {int(c["id"]): int(c["rank"]) for c in H.stc("furniture_classes")}
    return {int(f["id"]): max(1, 6 - ranks[int(f["classes"])]) for f in H.stc("furniture")}


def capture_candidates(year):
    """固定阈值两侧各单抽一次，分别取得两种候选和真实权重。"""
    candidates, observed = [], []

    def capture(seq, weights=None, k=1):
        candidates.extend(seq)
        observed.extend(weights)
        return [seq[0]]

    def draw():
        return H.dorm_gasha_draw("u-verify", {"gasha_id": str(year), "draw_type": 1})

    for choice in (FURNITURE, SKIN):
        with_memory(new_player(), lambda mem: with_choices([choice], capture, draw))
    return candidates, observed


def test_candidate():
    newest, prizes = pool_years_and_prizes()
    native = native_skins_by_year().get(newest, set())
    check(native, "最新池 %s 无年份自身皮肤" % newest)
    with open(SKIN_OK_FILE, encoding="utf-8") as f:
        ok_skins = {int(x) for x in json.load(f)}
    expected_furniture = furniture_weights()
    cand, weights = capture_candidates(newest)
    skin_rows = [p for p in cand if int(p["item_type"]) == 2]
    check(len(skin_rows) >= 1, "最新池 %s 抽奖候选无皮肤行" % newest)
    check(any(int(p["item_id"]) in native for p in skin_rows),
          "候选皮肤不含任何本池年份自身皮肤")
    bad_native = [p["item_id"] for p in skin_rows
                  if int(p["item_id"]) not in native]
    check(not bad_native, "候选混入非本池年份皮肤: %r" % (bad_native[:5],))
    extra_hits = [p["item_id"] for p in skin_rows
                  if int(p["item_id"]) in ok_skins
                  and int(p["item_id"]) not in native]
    check(not extra_hits,
          "候选混入 gasha_skin_ok 非本池皮肤: %r" % (extra_hits[:5],))
    check(sorted(int(p["item_id"]) for p in skin_rows) == sorted(native),
          "最新池原生皮肤缺失或重复")
    check(all(str(p["pool"]) == str(newest) for p in cand),
          "候选混入非本池行（含黑卡）")
    check(all(int(p["item_type"]) in (1, 2) for p in cand),
          "候选出现非法 item_type")
    check(len(weights) == len(cand),
          "权重长度=%d 候选=%d" % (len(weights), len(cand)))
    check(all(w > 0 for w in weights), "出现 <=0 权重: %r" % (weights,))
    check((H.GASHA_SKIN_WEIGHT_OK, H.GASHA_SKIN_WEIGHT_RISK) == (0.02, 0.005),
          "可展示名单内外权重分档异常: ok=%r risk=%r"
          % (H.GASHA_SKIN_WEIGHT_OK, H.GASHA_SKIN_WEIGHT_RISK))
    for p, w in zip(cand, weights):
        if int(p["item_type"]) == 2:
            want = 0.02 if int(p["item_id"]) in ok_skins else 0.005
            check(w == want, "皮肤 %s 权重=%r（应 %r）"
                  % (p["item_id"], w, want))
        else:
            want = expected_furniture[int(p["item_id"])]
            check(w == want, "家具 %s 权重=%r（应 %r）"
                  % (p["item_id"], w, want))
    black = [p for p in prizes if str(p["pool"]) == "1"]
    check(black, "数据里找不到黑卡行（异常）")
    check(not any(str(p["pool"]) == "1" for p in cand), "候选混入黑卡行")
    all_skins = [p for p in prizes
                 if str(p["pool"]) == str(newest)
                 and int(p["item_type"]) == 2]
    check(len(all_skins) > len(skin_rows),
          "reward_list 的额外兑换皮肤被误删（全部=%d 候选=%d）"
          % (len(all_skins), len(skin_rows)))
    fur_all = [p for p in prizes
               if str(p["pool"]) == str(newest) and int(p["item_type"]) == 1]
    check(len(fur_all) == 596, "最新池家具行=%d（应 596）" % len(fur_all))
    return ("最新池 %s 候选 %d 行（原生皮肤 %d 只）；排除 extra 皮肤 %d 只；"
            "家具 %d 行；皮肤权重按可展示名单分档且 <= %.3f"
            % (newest, len(cand), len(skin_rows),
               len(ok_skins - native), len(fur_all),
               H.GASHA_SKIN_WEIGHT_OK))


def check_gift_delivery(player, sid, count=1):
    """固定对照 5087/5048：一件一赠，购得时不解锁，重复赠送才补黑卡。"""
    gun, poster = {11701: (243, 311701), 8502: (390, 38502), 2105: (1, 32105)}[sid]
    check(not player["skin_with_user_info"], "装扮在赠送前已解锁")
    check(player["gift_with_user_info"] == [{"item_id": str(sid), "number": str(count)}],
          "每个装扮奖品应增加一件真实礼物")
    check(item_num(player, 43) == 0 and item_num(player, sid) == 0,
          "装扮误发黑卡或普通道具")
    original = list(player["furniture_with_user_info"])
    before = player["furniture_id_seq"]
    fixture = dict(player, gun_with_user_info=[
        {"id": "9", "gun_id": str(gun), "favor": "500000", "skin": "0"}])

    def deliver(mem):
        ids = set()
        for i in range(count):
            result = H.dispatch("Dorm/skinToGun", "u-verify", {
                "item_id": sid, "gun_with_user_id": 9, "num": 1})
            saved = mem["d"]
            check(saved["gift_with_user_info"] == [
                {"item_id": str(sid), "number": str(count - i - 1)}], "赠送未逐件扣礼")
            check(saved["skin_with_user_info"] == {
                str(sid): {"skin_id": str(sid), "user_id": "u-verify", "is_read": "0"}},
                "赠送后皮肤、所属用户或未读标志错误")
            check(item_num(saved, 43) == i, "首次误发黑卡或重复补偿错误")
            gain = 50000 if i < 10 else 0
            check(result.get("skin_add_favor") == result.get("add_favor") == gain
                  and int(saved["gun_with_user_info"][0]["favor"]) ==
                  min(1000000, 500000 + 50000 * (i + 1)), "好感增量与落账不符")
            key = result.get("dorm_with_user_id")
            check(type(key) is int and key > before and key not in ids
                  and saved["furniture_id_seq"] == key, "海报实例号无效或重复")
            ids.add(key)
            rows = saved["furniture_with_user_info"]
            check(rows[:len(original)] == original and len(rows) == len(original) + i + 1
                  and rows[-1]["id"] == str(key) and rows[-1]["furniture_id"] == str(poster)
                  and result.get("furniture_id") == poster, "海报返回与家具落账不符")
    with_memory(fixture, deliver)


def test_skin_new():
    newest, prizes, native, skin_p = native_skin_prize()
    sid = int(skin_p["item_id"])
    pid = skin_p["id"]

    def fake(seq, weights=None, k=1):
        hit = [p for p in seq
               if int(p["item_type"]) == 2 and int(p["item_id"]) == sid]
        check(hit, "候选池中找不到皮肤奖品行 %s" % sid)
        return [hit[0]]

    out = {}

    def run(mem):
        res = H.dorm_gasha_draw("u-verify", {"gasha_id": str(newest),
                                    "draw_type": 1})
        out["res"], out["d"] = res, mem["d"]

    with_memory(new_player(coins=1000, tickets=0),
                lambda mem: with_choices([SKIN], fake, lambda: run(mem)))
    res, d = out["res"], out["d"]
    check(set(res.keys()) == SUCCESS_KEYS,
          "未拥有皮肤响应键=%r" % (sorted(res.keys()),))
    check(len(res["furniture"]) == 1,
          "未拥有皮肤 furtiture 行数=%d" % len(res["furniture"]))
    row = res["furniture"][0]
    check(row["id"] == pid,
          "furniture 行 id=%r（应为奖品 id %r）" % (row["id"], pid))
    check(row["num"] == 1 and row["decompose"] == 0
          and row["decompose_list"] == [], "皮肤奖品行字段=%r" % (row,))
    check("dorm_with_user_id" in row, "皮肤奖品行缺 dorm_with_user_id")
    check(res["cosmetic"] == [],
          "cosmetic 必须为空（客户端把 cosmetic 逐项 GameData::AddItem 当 item id，"
          "皮肤 id 会 ArgumentOutOfRangeException）: %r" % (res["cosmetic"],))
    check_gift_delivery(d, sid)
    check(not (d.get("furniture_with_user_info") or []),
          "皮肤被误写进 furniture_with_user_info")
    check(d.get("furniture_id_seq") == row["dorm_with_user_id"],
          "furniture_id_seq=%r 未随皮肤占号持久化"
          % (d.get("furniture_id_seq"),))
    check(res["decompose"] == [] and res["cosmetic_item"] == []
          and res["decompose_list"] == [] and res["gift_id"] == 0,
          "未拥有皮肤的分解键应全空: %r"
          % ([res["decompose"], res["cosmetic_item"],
              res["decompose_list"], res["gift_id"]],))
    check(item_num(d, 41) == 990 and item_num(d, 42) == 1,
          "扣费/券异常: 采购币=%d 券=%d"
          % (item_num(d, 41), item_num(d, 42)))
    note = _NOTES[-1] if _NOTES else ""
    check("1 新皮肤" in note and "0 重复皮肤" in note,
          "log_note 未记录新得皮肤数: %r" % (note,))
    return "装扮 %s 奖品 id=%s，先入一件礼物，送后解锁并发海报" % (sid, pid)


def check_duplicate_draw(res, player, prize_ids, coins, gifts):
    """按抽取计划核对回包、实例号与实存赠礼，保留同一物品的重复行。"""
    size = len(prize_ids)
    check(set(res) == SUCCESS_KEYS and res["gift_id"] == 0, "重复皮肤回包键或额外赠礼异常")
    check(all(type(res[k]) is int for k in ("num", "purchase_coin", "exchange_tickets", "gift_id")),
          "抽数、金额、券和赠礼编号必须是整数")
    check((res["num"], res["purchase_coin"], res["exchange_tickets"]) == (size, coins, size),
          "抽数、回包采购币或兑换券不符")
    rows = res["furniture"]
    check(all(type(r[k]) is int for r in rows for k in ("id", "num", "decompose")),
          "奖品编号、数量和分解标记必须是整数")
    check([r["id"] for r in rows] == prize_ids, "奖品行数或次序不符")
    check(all(r["num"] == 1 and r["decompose_list"] == [] for r in rows),
          "行数量或附加分解异常")
    ids = [r["dorm_with_user_id"] for r in rows]
    check(len(set(ids)) == size and all(type(i) is int and i > 100 for i in ids),
          "实例号复用或无效")
    check(player["furniture_id_seq"] == max(ids), "实例号序列没有随抽取持久化")
    actual = sorted((r["item_id"], r["number"]) for r in player["gift_with_user_info"])
    check(actual == sorted(gifts.items()), "赠礼记录重复、缺行或数量异常: %r" % actual)


def test_skin_dup():
    newest, prizes, native, skin_p = native_skin_prize()
    sid = int(skin_p["item_id"])
    pid = skin_p["id"]

    def fake(seq, weights=None, k=1):
        hit = [p for p in seq
               if int(p["item_type"]) == 2 and int(p["item_id"]) == sid]
        check(hit, "候选池中找不到皮肤奖品行 %s" % sid)
        return [hit[0]]

    wins = []
    # None：gift_with_user_info 无该 gift → 新建 number="1"
    # "2" ：已有该 gift number="2" → +1 成 "3"
    for old_num in (None, "2"):
        old_skins = {str(sid): {"skin_id": str(sid), "user_id": "u-verify",
                                "is_read": "1"}}
        gifts = [] if old_num is None else [
            {"item_id": str(sid), "number": old_num}]
        out = {}

        def run(mem):
            res = H.dorm_gasha_draw("u-verify", {"gasha_id": str(newest),
                                        "draw_type": 1})
            out["res"], out["d"] = res, mem["d"]

        with_memory(new_player(coins=1000, tickets=0, skins=old_skins,
                               gifts=gifts),
                    lambda mem: with_choices([SKIN], fake, lambda: run(mem)))
        res, d = out["res"], out["d"]
        check(res["decompose"] == res["cosmetic_item"] == res["decompose_list"] == [],
              "重复皮肤不能再向头像回调发送皮肤 ID")
        check(res["cosmetic"] == [],
              "重复皮肤不应进 cosmetic: %r" % (res["cosmetic"],))
        check(len(res["furniture"]) == 1,
              "重复皮肤 furtiture 行数=%d" % len(res["furniture"]))
        row = res["furniture"][0]
        check(row["id"] == pid and row["decompose"] == 1
              and row["decompose_list"] == [],
              "重复皮肤奖品行=%r" % (row,))
        check("dorm_with_user_id" in row,
              "重复皮肤奖品行缺 dorm_with_user_id")
        sk = d.get("skin_with_user_info") or {}
        check(sk == old_skins,
              "重复皮肤改动了 skin_with_user_info: %r" % (sk,))
        check(not (d.get("furniture_with_user_info") or []),
              "重复皮肤误写 furniture_with_user_info")
        grows = [r for r in (d.get("gift_with_user_info") or [])
                 if str(r.get("item_id")) == str(sid)]
        want_num = "1" if old_num is None else str(int(old_num) + 1)
        check_duplicate_draw(res, d, [pid], 990, {str(sid): want_num})
        check(len(grows) == 1 and grows[0].get("number") == want_num,
              "gift_with_user_info 补偿=%r（应 number=%s）"
              % (grows, want_num))
        check(item_num(d, 41) == 990 and item_num(d, 42) == 1,
              "扣费/券异常: 采购币=%d 券=%d"
              % (item_num(d, 41), item_num(d, 42)))
        note = _NOTES[-1] if _NOTES else ""
        check("0 新皮肤" in note and "1 重复皮肤" in note,
              "log_note 未记录重复皮肤数: %r" % (note,))
        wins.append(grows[0].get("number"))
    return "重复皮肤 %s：decompose 正确、gift +1（number=%s）、皮肤库不变" % (
        sid, "/".join(wins))


def test_ten_with_skin():
    newest, prizes, native, skin_p = native_skin_prize()
    sid = int(skin_p["item_id"])
    pid = skin_p["id"]
    calls = {"i": 0}

    def fake(seq, weights=None, k=1):
        idx = calls["i"]
        calls["i"] += 1
        if idx == 3:
            hit = [p for p in seq
                   if int(p["item_type"]) == 2
                   and int(p["item_id"]) == sid]
            check(hit, "候选池中找不到皮肤奖品行 %s" % sid)
            return [hit[0]]
        fur = [p for p in seq if int(p["item_type"]) == 1]
        check(fur, "候选池中没有家具行")
        return [fur[0]]

    categories = [FURNITURE] * 3 + [SKIN] + [FURNITURE] * 7
    out = {}

    def run(mem):
        res = H.dorm_gasha_draw("u-verify", {"gasha_id": str(newest),
                                    "draw_type": 10})
        out["res"], out["d"] = res, mem["d"]

    with_memory(new_player(coins=1000, tickets=0),
                lambda mem: with_choices(categories, fake, lambda: run(mem)))
    res, d = out["res"], out["d"]
    check(calls["i"] == 11, "十连抽取次数=%d" % calls["i"])
    check(len(res["furniture"]) == 11,
          "十连含皮肤 furtiture 行数=%d" % len(res["furniture"]))
    check(res["num"] == 11, "十连含皮肤 num=%r" % (res["num"],))
    check(set(res.keys()) == SUCCESS_KEYS,
          "十连含皮肤响应键=%r" % (sorted(res.keys()),))
    check(item_num(d, 41) == 900,
          "十连含皮肤采购币=%d" % item_num(d, 41))
    check(item_num(d, 42) == 11,
          "十连含皮肤兑换券=%d" % item_num(d, 42))
    check(res["exchange_tickets"] == 11,
          "十连含皮肤 exchange_tickets=%r" % (res["exchange_tickets"],))
    check(res["cosmetic"] == [],
          "十连含皮肤 cosmetic 必须为空（客户端按 item id AddItem）: %r"
          % (res["cosmetic"],))
    check_gift_delivery(d, sid)
    skin_rows = [r for r in res["furniture"] if r["id"] == pid]
    check(len(skin_rows) == 1 and skin_rows[0]["decompose"] == 0,
          "十连皮肤奖品行=%r" % (skin_rows,))
    check(len(d.get("furniture_with_user_info") or []) == 1,
          "十连家具实例数=%d（应 1）"
          % len(d.get("furniture_with_user_info") or []))
    ids = [r["dorm_with_user_id"] for r in res["furniture"]]
    check(len(set(ids)) == 11,
          "十连含皮肤 dorm_with_user_id 重复: %r" % (ids,))
    return "11 行（含皮肤奖品行 id=%s）、券 +11、扣 100" % pid


def test_reward_rows():
    newest, prizes = pool_years_and_prizes()
    bad = [(p.get("id"), sorted(p.keys())) for p in prizes
           if set(p.keys()) != GASHA_PRICE_KEYS]
    check(not bad,
          "reward_list 行键集不符 GashaPrize 8 键: %r" % (bad[:5],))
    und = [(p.get("id"),
            sorted(k for k in p.keys() if str(k).startswith("_")))
           for p in prizes
           if any(str(k).startswith("_") for k in p.keys())]
    check(not und, "reward_list 出现下划线私有键: %r" % (und[:5],))
    out = {}

    def run(mem):
        out["res"] = H.dorm_gasha(0, {})
        out["d"] = mem["d"]

    with_memory(new_player(), lambda mem: run(mem))
    rows = out["res"].get("reward_list") or []
    check(rows, "Dorm/gasha reward_list 为空")
    bad2 = [(p.get("id"), sorted(p.keys())) for p in rows
            if set(p.keys()) != GASHA_PRICE_KEYS]
    check(not bad2,
          "Dorm/gasha reward_list 行键集不符 8 键: %r" % (bad2[:5],))
    und2 = [(p.get("id"),
             sorted(k for k in p.keys() if str(k).startswith("_")))
            for p in rows
            if any(str(k).startswith("_") for k in p.keys())]
    check(not und2,
          "Dorm/gasha reward_list 出现下划线私有键: %r" % (und2[:5],))
    return "reward_list %d 行均恰为 GashaPrize 8 键、无下划线私有键" % len(rows)


def test_static():
    src = inspect.getsource(H.dorm_gasha_draw)
    check("tickets = draw + (1 if draw == 10 else 0)" in src,
          "dorm_gasha_draw 缺固定赠送券公式 tickets = draw + "
          "(1 if draw == 10 else 0)")
    keysets = return_dict_keys(H.dorm_gasha_draw)
    check(SUCCESS_KEYS in keysets,
          "成功分支响应键集不符: %r" % (keysets,))
    check(FAILURE_KEYS in keysets,
          "失败分支响应键集不符: %r" % (keysets,))
    for word in ("movie", "play_video", "animation"):
        check(word not in src, "源码出现伪过场键 %s" % word)
    check(H.ITEM_EXCHANGE_COIN == 42,
          "ITEM_EXCHANGE_COIN=%r" % (H.ITEM_EXCHANGE_COIN,))
    check("cosmetic.append" not in src,
          "dorm_gasha_draw 仍向 cosmetic 塞 id（客户端逐项 AddItem）")
    check('"cosmetic": []' in src,
          "成功分支 cosmetic 应为空数组（皮肤演出走 furniture 奖品行）")
    return ("源码含 tickets = draw + (1 if draw == 10 else 0)；"
            "成功 9 键 / 失败 8 键不变；cosmetic 恒空")


def test_insufficient():
    newest = pool_years_and_prizes()[0]
    out = {}

    def run(mem):
        res = H.dorm_gasha_draw("u-verify", {"gasha_id": str(newest),
                                    "draw_type": 10})
        out["res"], out["d"] = res, mem["d"]

    with_memory(new_player(coins=5, tickets=0), lambda mem: run(mem))
    res, d = out["res"], out["d"]
    check(set(res.keys()) == FAILURE_KEYS,
          "币不足响应键=%r" % (sorted(res.keys()),))
    check(res["num"] == 0 and res["exchange_tickets"] == 0
          and res["furniture"] == [] and res["cosmetic"] == []
          and res["decompose"] == [] and res["decompose_list"] == [],
          "币不足响应=%r" % (res,))
    check(item_num(d, 41) == 5 and item_num(d, 42) == 0,
          "币不足仍扣费: 采购币=%d 券=%d"
          % (item_num(d, 41), item_num(d, 42)))
    return "币不足回原 8 键、不扣费不入券"


def test_all_pools_share():
    """旧混池权重占比仍受 1% 约束。当前先抽品类，实际默认阈值另验。"""
    check(H.outfit_rate_bp() == 200, "无配置时默认装扮概率应为 200 基点")
    with open(SKIN_OK_FILE, encoding="utf-8") as f:
        ok_skins = {int(x) for x in json.load(f)}
    pools, prizes = H._gasha_pools()
    years = sorted(int(p["id"]) for p in pools)
    native = native_skins_by_year()
    expected_furniture = furniture_weights()
    top = ("", 0.0)
    for y in years:
        cand, weights = capture_candidates(y)
        check(len(weights) == len(cand), "池 %s 权重长度不符" % y)
        skin_rows = [(p, w) for p, w in zip(cand, weights)
                     if int(p["item_type"]) == 2]
        nok = native.get(y, set())
        check(skin_rows, "池 %s 候选无皮肤" % y)
        check(sorted(int(p["item_id"]) for p, _ in skin_rows) == sorted(nok),
              "池 %s 原生皮肤缺失或重复" % y)
        preview = sorted((p["id"], p["item_id"]) for p in prizes
                         if str(p["pool"]) == str(y) and p["item_type"] == 1)
        check(sorted((p["id"], p["item_id"]) for p in cand if p["item_type"] == 1) == preview,
              "池 %s 家具候选与预览不一致" % y)
        bad = [p["item_id"] for p, _ in skin_rows
               if int(p["item_id"]) not in nok]
        check(not bad, "池 %s 混入非本池年份皮肤: %r" % (y, bad[:5]))
        check(all(str(p["pool"]) == str(y) for p in cand),
              "池 %s 候选混入非本池行" % y)
        check(all(w > 0 for _, w in skin_rows),
              "池 %s 出现 <=0 皮肤权重" % y)
        for p, w in skin_rows:
            want = 0.02 if int(p["item_id"]) in ok_skins else 0.005
            check(w == want, "池 %s 皮肤 %s 权重=%r（应 %r）"
                  % (y, p["item_id"], w, want))
        okw = [w for p, w in skin_rows if int(p["item_id"]) in ok_skins]
        rkw = [w for p, w in skin_rows if int(p["item_id"]) not in ok_skins]
        if okw and rkw:
            check(min(okw) > max(rkw),
                  "池 %s 名单外皮肤未按可展示名单降权" % y)
        fur_w = [(p, w) for p, w in zip(cand, weights)
                 if int(p["item_type"]) == 1]
        for p, w in fur_w:
            want = expected_furniture[int(p["item_id"])]
            check(w == want, "池 %s 家具 %s 权重=%r（应 %r）"
                  % (y, p["item_id"], w, want))
        total_w = sum(weights)
        skin_w = sum(w for _, w in skin_rows)
        share = skin_w / total_w
        check(share <= 0.01,
              "池 %s 旧混池皮肤权重占比 %.4f%% 超过 1%% (skin_w=%.5f total=%.5f)"
              % (y, share * 100, skin_w, total_w))
        if share > top[1]:
            top = (str(y), share)
    return ("%d 个池 199/200 分界正确，旧混池权重占比均 <=1%%（最高 %s=%.2f%%）；名单内皮肤权重 %.3f、"
            "名单外 %.3f（降权 1/4，均 >0）"
            % (len(years), top[0], top[1] * 100,
               H.GASHA_SKIN_WEIGHT_OK, H.GASHA_SKIN_WEIGHT_RISK))


def test_facade_cache():
    """review 复核：handlers facade 上的 _POOL_NATIVE_SKINS 不能是空表。"""
    pools, prizes = H._gasha_pools()
    native = native_skins_by_year()
    check(H._POOL_NATIVE_SKINS,
          "handlers._POOL_NATIVE_SKINS 为空（facade 陈旧引用）")
    for y, sids in native.items():
        got = set(H._POOL_NATIVE_SKINS.get(y, set()))
        check(got == set(sids),
              "facade _POOL_NATIVE_SKINS[%s]=%r（应 %r）"
              % (y, sorted(got)[:6], sorted(sids)[:6]))
    newest = max(int(p["id"]) for p in pools)
    check(newest in H._POOL_NATIVE_SKINS,
          "facade _POOL_NATIVE_SKINS 缺最新池 %s" % newest)
    return ("handlers._POOL_NATIVE_SKINS 与 %d 个年份自身皮肤集合一致（最新池 %s）"
            % (len(native), newest))


def test_lowstar_rearm():
    """review 复核：重置 handlerse._GASHA_LOWSTAR_LOGGED 后低星日志能重打。"""
    old_flag = H._GASHA_LOWSTAR_LOGGED
    try:
        for i in (1, 2):
            H._GASHA_LOWSTAR_LOGGED = False
            _NOTES.clear()
            H._gasha_pools()
            note = next((n for n in _NOTES if "低星补充" in n), "")
            check(bool(note) and "year=" in note and "rank=" in note,
                  "第 %d 次重置 _GASHA_LOWSTAR_LOGGED 后未重打低星日志: %r"
                  % (i, list(_NOTES)))
    finally:
        H._GASHA_LOWSTAR_LOGGED = old_flag
    return "连续两次重置 _GASHA_LOWSTAR_LOGGED 均重新打低星日志"


def client_decompose_counts(decompose):
    """按 RequestDrawRewardHandle 反汇编模拟客户端 decompose 汇总。

    内层 gift 循环的上界是 len(decompose)（0x349921c-0x34993e8 的
    get_Count(x21)，x21=decompose），不是 decompose_list 的长度；
    元素越界在真实客户端就是 LitJson.JsonData.get_Item(Int32) 抛异常。"""
    d = len(decompose)
    counts = {}
    for i in range(d):
        row = decompose[i]
        check("cosmetic_item" in row and "decompose_list" in row,
              "decompose[%d] 缺键: %r" % (i, row))
        lst = row["decompose_list"]
        for j in range(d):
            check(j < len(lst),
                  "decompose[%d].decompose_list 长度 %d < 客户端上界 %d"
                  % (i, len(lst), d))
            e = lst[j]
            gid = int(e["gift_id"])
            num = int(e["num"])
            counts[gid] = counts.get(gid, 0) + num
    return counts


def client_gift_counts(res, skin_prizes):
    """按头像分解和奖品行两条客户端路径累计，不读服务端库存。"""
    counts = client_decompose_counts(res["decompose"])
    by_id = {p["id"]: int(p["item_id"]) for p in skin_prizes}
    for row in res["furniture"]:
        if row["id"] in by_id:
            check(row["num"] == 1 and row["decompose"] == 1
                  and row["decompose_list"] == [], "重复标记或数量异常")
            sid = by_id[row["id"]]
            counts[sid] = counts.get(sid, 0) + 1
    return counts


def test_multi_dup_decompose():
    """多只重复皮肤只走奖品行，客户端与服务端赠礼一致。"""
    newest = pool_years_and_prizes()[0]
    native = native_skins_by_year().get(newest, set())
    pools, prizes = H._gasha_pools()
    skin_prizes = [p for p in prizes
                   if str(p["pool"]) == str(newest)
                   and int(p["item_type"]) == 2
                   and int(p["item_id"]) in native]
    check(len(skin_prizes) >= 2, "最新池不足 2 只原生皮肤")
    a, b = skin_prizes[0], skin_prizes[1]
    sid_a, sid_b = int(a["item_id"]), int(b["item_id"])
    check(sid_a != sid_b, "取到同一只皮肤")
    # 先验证模拟器能识别旧故障形态（D 行、每行只 1 条 gift → j=1 越界）。
    bad_shape = [{"cosmetic_item": sid_a,
                  "decompose_list": [{"gift_id": sid_a, "num": 1}]}
                 for _ in range(2)]
    try:
        client_decompose_counts(bad_shape)
    except CheckFailure:
        pass
    else:
        raise CheckFailure("客户端模拟未识别旧 1 条/行形态的越界")
    old_skins = {
        str(sid_a): {"skin_id": str(sid_a), "user_id": "u-verify",
                     "is_read": "1"},
        str(sid_b): {"skin_id": str(sid_b), "user_id": "u-verify",
                     "is_read": "1"},
    }
    gifts = [{"item_id": str(sid_a), "number": "5"}]
    plan = [a, b, a]                    # A×2 + B×1 共 3 次重复
    calls = {"i": 0}

    def fake(seq, weights=None, k=1):
        i = calls["i"]
        calls["i"] += 1
        if i < len(plan):
            want = int(plan[i]["id"])
            hit = [x for x in seq if int(x["id"]) == want]
            check(hit, "候选池缺奖品行 %r" % (want,))
            return [hit[0]]
        fur = [x for x in seq if int(x["item_type"]) == 1]
        check(fur, "候选池没有家具行")
        return [fur[0]]

    categories = [SKIN] * 3 + [FURNITURE] * 8
    out = {}

    def run(mem):
        res = H.dorm_gasha_draw("u-verify", {"gasha_id": str(newest),
                                    "draw_type": 10})
        out["res"], out["d"] = res, mem["d"]

    with_memory(new_player(coins=1000, tickets=0, skins=old_skins,
                           gifts=gifts),
                lambda mem: with_choices(categories, fake, lambda: run(mem)))
    res, d = out["res"], out["d"]
    check(calls["i"] == 11, "十连抽取次数=%d" % calls["i"])
    check(len(res["furniture"]) == 11,
          "十连 furtiture 行数=%d" % len(res["furniture"]))
    check(res["cosmetic"] == [],
          "cosmetic 必须为空: %r" % (res["cosmetic"],))
    # GetReward 按奖品行各发一次礼物，不能再通过头像回调重复发放。
    check(res["decompose"] == res["cosmetic_item"] == res["decompose_list"] == [],
          "重复皮肤不应触发头像回调")
    first_fur = next(p for p in prizes if str(p["pool"]) == str(newest)
                     and p["item_type"] == 1)
    order = [a["id"], b["id"], a["id"]] + [first_fur["id"]] * 8
    check_duplicate_draw(res, d, order, 900, {str(sid_a): "7", str(sid_b): "1"})
    check([r["decompose"] for r in res["furniture"][3:]] == [0] + [1] * 7,
          "混合抽取的家具只应首次入库")
    check([int(r["furniture_id"]) for r in d["furniture_with_user_info"]] ==
          [int(first_fur["item_id"])], "混合抽取的家具入库不符")
    counts = client_gift_counts(res, skin_prizes)
    check(counts == {sid_a: 2, sid_b: 1},
          "客户端模拟礼物计数=%r（应 %r）"
          % (counts, {sid_a: 2, sid_b: 1}))
    check((d.get("skin_with_user_info") or {}) == old_skins,
          "重复皮肤改动了 skin_with_user_info")
    check(item_num(d, 41) == 900 and item_num(d, 42) == 11,
          "扣费/券异常: 采购币=%d 券=%d"
          % (item_num(d, 41), item_num(d, 42)))
    return ("3 次重复皮肤（A×2 / B×1），无头像回调，"
            "客户端与服务端赠礼一致")


def test_eleven_dup_decompose():
    """十连全重复，每只只发一件礼物。"""
    newest = pool_years_and_prizes()[0]
    native = native_skins_by_year().get(newest, set())
    pools, prizes = H._gasha_pools()
    skin_p = next(p for p in prizes
                  if str(p["pool"]) == str(newest)
                  and int(p["item_type"]) == 2
                  and int(p["item_id"]) in native)
    sid = int(skin_p["item_id"])
    old_skins = {str(sid): {"skin_id": str(sid), "user_id": "u-verify",
                            "is_read": "1"}}
    calls = {"i": 0}

    def fake(seq, weights=None, k=1):
        calls["i"] += 1
        hit = [x for x in seq
               if int(x["id"]) == int(skin_p["id"])]
        check(hit, "候选池缺皮肤奖品行 %r" % (skin_p["id"],))
        return [hit[0]]

    out = {}

    def run(mem):
        res = H.dorm_gasha_draw("u-verify", {"gasha_id": str(newest),
                                    "draw_type": 10})
        out["res"], out["d"] = res, mem["d"]

    with_memory(new_player(coins=1000, tickets=0, skins=old_skins),
                lambda mem: with_choices([SKIN] * 11, fake, lambda: run(mem)))
    res, d = out["res"], out["d"]
    check(calls["i"] == 11, "十连抽取次数=%d" % calls["i"])
    check(len(res["furniture"]) == 11,
          "furtiture 行数=%d" % len(res["furniture"]))
    check(res["decompose"] == res["cosmetic_item"] == res["decompose_list"] == [],
          "重复皮肤不应触发头像回调")
    check(all(r["id"] == skin_p["id"] and r["decompose"] == 1 and r["decompose_list"] == []
              for r in res["furniture"]), "11 行皮肤奖品应各分解一次")
    check_duplicate_draw(res, d, [skin_p["id"]] * 11, 900, {str(sid): "11"})
    check(not d["furniture_with_user_info"], "全重复皮肤不应实际发放家具")
    counts = client_gift_counts(res, [skin_p])
    check(counts == {sid: 11}, "客户端十一份重复礼物计数异常: %r" % counts)
    check(res["cosmetic"] == [],
          "cosmetic 必须为空: %r" % (res["cosmetic"],))
    check((d.get("skin_with_user_info") or {}) == old_skins,
          "重复皮肤改动了 skin_with_user_info")
    check(item_num(d, 41) == 900 and item_num(d, 42) == 11,
          "扣费/券异常: 采购币=%d 券=%d"
          % (item_num(d, 41), item_num(d, 42)))
    return "11 次重复同一皮肤，奖品逐行分解，gift×11"


def test_eleven_new_outfits():
    newest, _, _, prize = native_skin_prize()
    sid, pid = prize["item_id"], prize["id"]

    def select(seq, weights=None, k=1):
        return [row for row in seq if row["id"] == pid]

    def run(mem):
        res = H.dorm_gasha_draw("u-verify", {"gasha_id": newest, "draw_type": 10})
        d = mem["d"]
        check_duplicate_draw(res, d, [pid] * 11, 900, {str(sid): "11"})
        check([r["decompose"] for r in res["furniture"]] == [0] + [1] * 10,
              "同批首次与后续重复奖品标记异常")
        check(res["cosmetic"] == res["cosmetic_item"] == res["decompose"] ==
              res["decompose_list"] == [] and not d["furniture_with_user_info"],
              "出现额外奖励或家具")
        check(item_num(d, 41) == 900 and item_num(d, 42) == 11, "实际支付与券余额错误")
        check_gift_delivery(d, sid, 11)

    with_memory(new_player(), lambda mem: with_choices([SKIN] * 11, select, lambda: run(mem)))
    return "首抽十一份同款，送后解锁一次、补黑卡十张、海报十一张"


def test_exchange_outfits():
    # 独立旧版核定货架 8502：2020 年行 1483，最新池额外挂 262，黑卡 3974 / 758。
    for route, request in (("gasha_exchange", {"gasha_id": 2020, "id": 1483}),
                           ("gasha_exchange", {"gasha_id": 2025, "prize_id": 262}),
                           ("black_exchange", {"id": 3974}), ("black_exchange", {"id": 758})):
        player = new_player(tickets=200)
        player["item_with_user_info"].append({"item_id": "54", "number": "60"})

        def run(mem):
            reply = H.dispatch("Dorm/" + route, "u-verify", request)
            d = mem["d"]
            black = route == "black_exchange"
            want = {"dorm_with_user_id": 0}
            if not black:
                want.update(exchange_skin=8502, exchange_tickets=100)
            check(reply == want, "装扮兑换回包错误")
            check((item_num(d, 54), item_num(d, 42)) == ((30, 200) if black else (60, 100)),
                  "装扮兑换收费错误")
            check(not d["furniture_with_user_info"], "装扮兑换提前发家具")
            for key, req in (("black_exchange", {"id": 3974}), ("black_exchange", {"id": 758}),
                             ("gasha_exchange", {"id": 1483}), ("gasha_exchange", {"id": 262})):
                rejected = H.dispatch("Dorm/" + key, "u-verify", req)
                check((rejected.get("status") == 0 if key == "black_exchange" else
                       rejected == {"exchange_skin": 0, "dorm_with_user_id": 0,
                                    "exchange_tickets": item_num(d, 42)}) and mem["d"] is d,
                      "同款待送时重新扣款、发货或发生隐式提交")
            check_gift_delivery(d, 8502)

        with_memory(player, run)
    return "黑卡双行号、年度券和额外券各入礼一次，交叉重试均拒绝"


def test_ambiguous_outfit():
    def run(mem):
        original = mem["d"]
        for request in ({"gasha_id": 2020, "item_id": 8502}, {"item_id": 8502},
                        {"gasha_id": 2025, "id": 1483}, {"id": 1483, "prize_id": 262},
                        {"id": True}, {"id": 1483, "num": 2}):
            reply = H.dorm_gasha_exchange("u-verify", request)
            check(reply == {"dorm_with_user_id": 0, "exchange_skin": 0, "exchange_tickets": 200}
                  and mem["d"] is original, "同号歧义、跨池行号或无效输入仍提交")
    with_memory(new_player(tickets=200), run)
    return "同池家具与装扮同号、跨池冲突及无效参数均零提交"


def test_blackcard_catalog():
    """独立核对 506 货架的旧顺序、各来源首尾行及两种低星配置。"""
    from handlers_impl import social

    def run(mem):
        local = social._blackcard_stock()
        check([p["id"] for p in local] == list(range(1, 1194)), "黑卡编号缺行或重复")
        for rows, kind, fingerprint in (
                (local[:317], 1, "7713fff168920441049703983cb90391ed545430b1ff8adbc1ae1a6357dbc4d4"),
                (local[317:], 2, "b0c3503f98f6128f6d664058bdcfd2de87069e7ffa61b2b9cef8a310323bf7fc")):
            ids = [p["item_id"] for p in rows]
            raw = json.dumps(ids, separators=(",", ":")).encode()
            check(hashlib.sha256(raw).hexdigest() == fingerprint, "家具或装扮顺序变更")
            check(all(p["item_type"] == kind and p["pool"] == "1" and
                      p["is_blackcard_exchange"] == 1 and not p["is_exchange"] and
                      (kind == 1 or p["blackcard_exchange_cost"] == 3) for p in rows),
                  "黑卡商品价格、类型或渠道错误")
        check([local[i - 1]["item_id"] for i in (318, 763, 764, 979, 980, 1100, 1101, 1193)]
              == [2, 8612, 2105, 588, 8801, 526, 11107, 508], "新旧装扮分界异常")
        for enabled in (True, False):
            with patch.object(H, "GASHA_LOWSTAR_ENABLED", enabled):
                rows = H._gasha_pools()[1]
                check(len({p["id"] for p in rows}) == len(rows), "奖品总行号冲突")
                check([p for p in rows if p["pool"] == "1"] ==
                      [dict(p, id=p["id"] + 3216) for p in local], "低星配置改变黑卡行号")
        original = mem["d"]
        for req in ({"item_id": 302}, {"id": 764, "item_id": 508}, {"id": 1194},
                    {"id": 4410}, {"id": 4409, "gasha_id": 2025}):
            reply = H.dorm_black_exchange("u-verify", req)
            check(reply.get("status") == 0 and mem["d"] is original, "歧义或错号有提交")
        skins = social._skin_rows()
        for bad in (skins[:-1], skins + skins[:1], list(reversed(skins)),
                    [dict(s, skin_source=2) if s["id"] == 2105 else s for s in skins]):
            with patch.object(social, "_skin_rows", return_value=bad):
                check(not social._blackcard_stock(), "异常表仍展示黑卡商品")
                reply = H.dorm_black_exchange("u-verify", {"id": 764})
                check(reply.get("status") == 0 and mem["d"] is original, "异常表仍成交")
        reply = H.dorm_black_exchange("u-verify", {"id": 3980})
        check(reply == {"dorm_with_user_id": 0} and item_num(mem["d"], 54) == 30,
              "首个追加装扮未按原价入礼")
        check(social._blackcard_stock() == local[:763] + local[764:], "待赠挤占后续编号")
        check_gift_delivery(mem["d"], 2105)

    player = new_player()
    player["item_with_user_info"].append({"item_id": "54", "number": "60"})
    with_memory(player, run)
    return "317 件家具、876 款人形、双编号、跨配置与异常表"


TESTS = (
    ("1 十连 11 份（扣 100 / 券 +11 / 9 键 / num=11）", test_ten_draw),
    ("2 单抽 1 份（扣 10 / 券 +1 / num=1）", test_single_draw),
    ("3 最新池候选含年份自身皮肤、不含 extra 历史皮肤与黑卡",
     test_candidate),
    ("4a 强制命中未拥有皮肤", test_skin_new),
    ("4b 强制命中已拥有皮肤（重复分解）", test_skin_dup),
    ("5 十连中同时抽到皮肤", test_ten_with_skin),
    ("6 reward_list 行仅 GashaPrize 8 键（无下划线内部标记）",
     test_reward_rows),
    ("7 源码保留兑换券公式与响应键集", test_static),
    ("8 币不足失败分支仍为原 8 键（不扣费）", test_insufficient),
    ("9 全池一级阈值 200 基点、旧混池权重占比 <=1%、名单外降权、年份候选",
     test_all_pools_share),
    ("10 handlerse._POOL_NATIVE_SKINS 非空且与年份自身皮肤一致",
     test_facade_cache),
    ("11 重置 _GASHA_LOWSTAR_LOGGED 后低星日志重臂", test_lowstar_rearm),
    ("12 多只重复皮肤按奖品行分解，无头像回调",
     test_multi_dup_decompose),
    ("13 11 次重复同一皮肤，赠礼 11 件",
     test_eleven_dup_decompose),
    ("14 首次同批十一件装扮逐件赠送", test_eleven_new_outfits),
    ("15 装扮兑换收费、重发与实际赠送", test_exchange_outfits),
    ("16 同号兑换与非法输入拒单", test_ambiguous_outfit),
    ("17 黑卡全量货架与稳定行号", test_blackcard_catalog),
)


def run_checks(root, data):
    fixture = root / "synthetic.json"
    fixture.write_text('{"skin_with_user_info": {}}', encoding="utf-8")
    before = sha256(fixture)
    try:
        load_handlers(root, data)
    except Exception:
        traceback.print_exc()
        print("[FAIL] 0 准备静态表或导入隔离处理器失败")
        return 1
    pass_n = fail_n = 0
    for label, fn in TESTS:
        try:
            detail = fn()
            pass_n += 1
            print("[PASS] %s — %s" % (label, detail))
        except Exception as e:
            fail_n += 1
            print("[FAIL] %s — %s" % (label, e))
    after = sha256(fixture)
    unchanged = before == after
    print("SYNTHETIC_L1_UNCHANGED=%s" % unchanged)
    print("SHA256_BEFORE synthetic.json %s" % before)
    print("SHA256_AFTER  synthetic.json %s" % after)
    if not unchanged:
        fail_n += 1
        print("[FAIL] 合成档哈希在测试前后不一致")
    print("TOTAL=%d PASS=%d FAIL=%d" % (pass_n + fail_n, pass_n, fail_n))
    return 1 if fail_n else 0


def main(argv=None):
    try:
        root = require_isolated_root(GF_DIR)
    except IsolationError as exc:
        print(f'[FAIL] 0 {exc}')
        return 1
    enter_copy(root)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=SERVER_DIR / "data",
                        help="含 stc/、cdn/stc_package.zip 和 gasha_skin_ok.json 的静态数据目录")
    args = parser.parse_args(argv)
    with tempfile.TemporaryDirectory(prefix="gf_gasha_") as folder:
        return run_checks(Path(folder), args.data)


if __name__ == "__main__":
    sys.exit(main())
