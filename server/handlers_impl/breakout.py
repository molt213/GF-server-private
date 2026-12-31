"""蝴蝶星云 506 突围。只使用当前 L1 内的局、结算记录和 STC，不进入普通战斗。"""
import re
from collections import Counter

import state

from .common import _game_config_int, _grant_package, _item_num, _mi_int, _prize_package, _stc_zip_rows

ENTRIES = {11832: 3, 11833: 4, 11834: 5}
STORIES = range(11823, 11832)
_FIELD = "breakout_phase_with_user_info"
_PRIVATE = "_gf_breakout"
_MAIN = "breakout_item1_package"
_EXPAND = "breakout_item3_package"
_ORDER = "breakout_phase_order"
_SORT = "organize_package_order"
_STATS = ("enemy_die", "gun_die", "duration")


class _Invalid(Exception):
    pass


def _check(ok):
    if not ok:
        raise _Invalid


def _number(value):
    _check(type(value) in (int, str) and re.fullmatch(r"[0-9]{1,9}", str(value)))
    return int(value)


def _csv(value):
    _check(isinstance(value, str) and len(value) <= 4096)
    return [_number(x) for x in value.split(",")] if value else []


def _pairs(value, sep=":"):
    pairs = {}
    for raw in value.split(",") if value else ():
        parts = raw.split(sep)
        _check(len(parts) == 2)
        key, count = map(_number, parts)
        _check(key not in pairs)
        pairs[key] = count
    return pairs


def _team(raw):
    # FormationData.LoadData 0x382bbe4，首位单独解析，竖线后可空。
    _check(isinstance(raw, str) and len(raw) <= 128 and raw.count("|") == 1)
    leader, members = raw.split("|")
    _check("," not in leader and leader)
    captain = _pairs(leader, "-")
    rest = _pairs(members, "-")
    _check(len(rest) <= 5 and not captain.keys() & rest.keys())
    return captain | rest


def _stats(raw):
    _check(isinstance(raw, str) and len(raw) <= 128)
    parts = raw.split(";")
    _check(len(parts) == 3)
    result = []
    for name, token in zip(_STATS, parts):
        k, _, val = token.partition(":")
        _check(k == name)
        result.append(_number(val))
    return result


def _format_stats(values):
    return ";".join("%s:%d" % pair for pair in zip(_STATS, values))


def _project(run):
    def csv(ids):
        return ",".join(map(str, ids))

    phase = {
        "mission_id": run["mid"], _ORDER: run["order"], _SORT: run["sort"],
        "team": run["team"],
        "resource": "breakout_mre:%d;breakout_part:%d" % (run["mre"], run["part"]),
        "shopping_breakout_item": ",".join("%s:%d" % pair for pair in run["shop"].items()),
        _MAIN: csv(run["bag"]), _EXPAND: csv(run["expand"]), "tmp_package": csv(run["tmp"]),
        "last_battleinfo": _format_stats(run["last"]),
        "mission_battleinfo": _format_stats(run["total"]),
    }
    phase["user_id"] = run["owner"]
    return phase


def overlay(d, opened, owner):
    """Index/index 只投影 506 字段。关活动隐藏而不清档，兼容没有本地运行态的旧 L1。"""
    book = d.pop(_PRIVATE, None)
    if book is None:
        old = d.get(_FIELD)
        if isinstance(old, dict) and owner.get(_mi_int(old, "mission_id")) not in opened:
            d[_FIELD] = None
        return
    run = book.get("run")
    d[_FIELD] = (_project(run) if run and owner.get(run["mid"]) in opened
                 and run["owner"] == str(state.ui(d).get("id")) else None)


def _supply(run, phase):
    run["shop"] = {str(k): v for k, v in _pairs(phase[5]).items()}
    run["mre"] += phase[6]


def _prepare(run, req, phase):
    old = _team(run["team"])
    new = _team(req.get("team"))
    _check(next(iter(old)) == next(iter(new)) == phase[11])
    # 5241 c7 每份口粮；死亡后的零库存可补员，不允许凭空转移库存。
    costs = {r[0]: r[7] for r in _stc_zip_rows(5241) if r[0] > 0}
    allowed = _csv(phase[4])
    for gun, amount in new.items():
        _check(gun in costs and (gun in old or (amount > 0 and gun in allowed)))
        delta = amount - old.get(gun, 0)
        _check(delta >= 0 and (not delta or gun in allowed))
        run["mre"] -= delta * costs[gun]
    _check(run["mre"] >= 0 and all(g in new or n == 0 for g, n in old.items()))
    run["team"] = req["team"]


def _capacity(expand):
    return (_game_config_int("breakout_Backpack", 12)
            + len(expand) * _game_config_int("breakout_Expand_backpack", 3))


def _shop(run, req):
    # 0x27d9ef8 只发两份操作后的背包快照，不上传价格、件数或余额。
    bag, expand = _csv(req.get(_MAIN)), _csv(req.get(_EXPAND))
    _check(len(bag) <= _capacity(expand))
    before, after = Counter(run["bag"]), Counter(bag)
    bought, sold = after - before, before - after
    extensions = Counter(expand) - Counter(run["expand"])
    _check(not (Counter(run["expand"]) - Counter(expand)))
    _check(not extensions.keys() - {301} and 301 not in after)
    bought.update(extensions)
    _check(bought.total() <= 1 and not (bought and sold))
    items = {r[0]: r for r in _stc_zip_rows(5242)}
    for item in bought:
        _check(run["shop"].get(str(item), 0) > 0 and item in items)
        price = items[item][5]
        _check(0 < price <= run["part"])
        run["part"] -= price
        run["shop"][str(item)] -= 1
    for item, num in sold.items():
        _check(item in items and items[item][6] > 0)
        _check(sold.total() == 1 or items[item][4] == 2)
        run["part"] += items[item][6] * num
    run.update(bag=bag, expand=expand)


def _organize(run, req):
    order = _number(req.get(_SORT))
    bag = _csv(req.get(_MAIN))
    if order == run["sort"] - 1 and bag == run["bag"]:
        return  # 506 收到成功后本地 ++，丢包重发不再移动库存。
    _check(order == run["sort"] and len(bag) <= _capacity(run["expand"]))
    _check(Counter(bag) <= Counter(run["bag"] + run["tmp"]))
    if run["sort"] == run["order"]:
        _check(Counter(bag) == Counter(run["bag"]))
    else:
        run["sort"] += 1
    run.update(bag=bag, tmp=[])


def _loot(phase, tmp, kills):
    """APPROX：506 只上传物资结果，按本阶段敌人掉落池及击杀数限制，不能兑换局外物品。"""
    if not tmp:
        return
    pools = {r[0]: _csv(r[2]) for r in _stc_zip_rows(5239)}
    ids = set()
    groups = {x // 100 for x in _csv(phase[8])}
    for enemy in _stc_zip_rows(5240):
        if enemy[0] // 100 in groups:
            for group in _csv(enemy[15].strip()):
                ids.update(pools.get(group, ()))
    _check(len(tmp) <= kills and set(tmp) <= ids)


def _rewards(d, run, phase, final, bs):
    mid = run["mid"]
    response = {"item2_drop": [], "reward_prize": [], "open": {}, "mission_keys": {}}
    keys = d.get("mission_key_with_user_info") or {}
    # c9 是 5000 情报道具，不是同号的 5079 奖包。旧档已有钥匙或情报不再给一份。
    if phase[10]:
        key, count = phase[10].split(":")
        target = int(key) // 100
        _check(target in STORIES and bs._mission_row(target).get("open_mission_keys") == phase[10])
        kind, item = phase[9].split("-")
        iid, amount = map(int, item.split(":"))
        _check(kind == "2" and 9301 <= iid <= 9309 and amount == 1)
        if _mi_int(keys, key) < int(count):
            if not _item_num(d, iid):
                state.add_item(d, iid, amount)
                response["item2_drop"].append({"item_id": iid, "item_num": amount})
            response["mission_keys"][key] = int(count)
            bs._apply_event_progress(d, {key: count}, [target])
        row = bs._ensure_open(d, target)
        if bs._available(row):
            response["open"][str(target)] = "1,0,0"
    if final:
        row = bs._ensure_open(d, mid)
        if not _mi_int(row, "win_counter"):
            prize_id = int(bs._mission_event_prize_index().get(str(mid)) or 0)
            pkg = _prize_package(prize_id, require_full=True)
            _check(prize_id and pkg)
            _grant_package(d, pkg)
            response["reward_prize"].append({"prize_id": prize_id, "real_prize_info": pkg})
        for field in ("counter", "win_counter"):
            row[field] = str(_mi_int(row, field) + 1)
    return response


def _win(d, run, req, phases, bs):
    order = _number(req.get(_ORDER))
    proof = [req.get(k) for k in ("team", _MAIN, "tmp_package", "battle_info")]
    if order < run["order"] and proof == run["settled"].get(str(order)):
        # 重放只同步投影，避免客户端 AddItem/GetPackage 重入。
        return {_FIELD: _project(run), "item2_drop": [], "reward_prize": []}
    _check(order == run["order"] == run["sort"] and order in phases)
    phase = phases[order]
    old, new = _team(run["team"]), _team(req.get("team"))
    _check(list(old) == list(new) and all(n <= old[g] for g, n in new.items()) and any(new.values()))
    bag, tmp = _csv(req.get(_MAIN)), _csv(req.get("tmp_package"))
    used = Counter(run["bag"]) - Counter(bag)
    _check(Counter(bag) <= Counter(run["bag"]) and set(used) <= {101, 102, 103, 104})
    stats = _stats(req.get("battle_info"))
    _loot(phase, tmp, stats[0])
    run.update(last=stats, total=[a + b for a, b in zip(stats, run["total"])],
               bag=bag, tmp=tmp, team=req["team"], order=order + 1)
    final = order == len(phases)
    response = _rewards(d, run, phase, final, bs)
    if not final:
        _supply(run, phases[order + 1])
    else:
        run["shop"] = {}
    run["settled"][str(order)] = proof
    response[_FIELD] = _project(run)
    return response


def _dispatch(action, player, req, d, bs):
    _check(isinstance(req, dict) and player and player == str(state.ui(d).get("id")))
    if action in ("start", "abort"):
        _check("mission_id" in req)
    book = d.setdefault(_PRIVATE, {"run_no": 0})
    run = book.get("run")
    mid = _number(req.get("mission_id", (run or {}).get("mid")))
    _check(mid in ENTRIES and (not run or run["owner"] == player))
    if "run_id" in req:
        _check(_number(req["run_id"]) == book["run_no"])
    if action == "abort":
        _check(not run or mid == run["mid"])
        book.pop("run", None)
        return {}
    phases = {r[2]: r for r in _stc_zip_rows(5243) if r[1] == mid}
    _check(set(phases) == set(range(1, ENTRIES[mid] + 1)) and not bs._event_closed(mid))
    owned = next((r for r in d.get("mission_with_user_info") or []
                  if isinstance(r, dict) and _mi_int(r, "mission_id") == mid), None)
    _check(not bs._closed(owned) and (bs._available(owned) or mid in bs._event_progress(d)[1]))
    if action == "start":
        if run and run["order"] <= ENTRIES[run["mid"]]:
            _check(run["mid"] == mid)
        else:
            first = phases[1]
            # APPROX 初始队长一份，c11 固定人形；口粮和商店逐阶段按 5243 c6/c5。
            run = dict(owner=player, mid=mid, order=1, sort=1, team="%d-1|" % first[11],
                       mre=0, part=_game_config_int("breakout_start_part", 220),
                       bag=[], expand=[], tmp=[], last=[0, 0, 0], total=[0, 0, 0], settled={})
            _supply(run, first)
            book["run_no"] += 1
            book["run"] = run
            bs._ensure_open(d, mid)
    else:
        _check(run and mid == run["mid"])
        if action == "win":
            return _win(d, run, req, phases, bs)
        if _ORDER in req:
            _check(_number(req[_ORDER]) == run["order"])
        if action == "organize":
            _organize(run, req)
            return {}
        _check(run["order"] == run["sort"] and run["order"] in phases)
        if action == "team":
            _prepare(run, req, phases[run["order"]])
        elif action == "shop":
            _shop(run, req)
    return _project(run)


def handle(action, uid, req):
    from . import battle_settle as bs
    # state.mutate 在回调返回后才写入。无效请求抛出，连已暂扣的物资也不会落盘。
    try:
        return state.mutate(lambda d: _dispatch(action, str(uid), req, d, bs),
                            "Mission/Breakout " + action)
    except _Invalid:
        return {"__raw_text__": "error:202|突围关卡、阶段或物资状态不符。"}
