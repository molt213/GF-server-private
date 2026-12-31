"""506 密钥破译与 3060 里坎投票。业务状态和收据只写本机 L1。"""
import gzip
import json
import os
import random
import threading
import zipfile
from functools import lru_cache

import event_control
import state
from .common import (_bj_day_start, _grant_prize_assets, _item_num, _prize_for_grant,
                     handler, stc)
from .quest import _cn_epoch


# Bingo.get_ticket / get_credit 分别在 0x3c64d40 / 0x3c64e84 读 GameData.GetItem。
_CARD, _CREDIT = 11, 12
_NUMBERS = tuple(map(str, range(1, 37)))
# 0x3c67218..3c673bc：斜上 0、竖 1..6、斜下 7、横 13..8。
_LINES = (range(5, 31, 5), *(range(i, 36, 6) for i in range(6)),
          range(0, 36, 7), *(range(i, i + 6) for i in range(30, -1, -6)))
_VOTES = {1: 9039, 2: 9040}
_TARGETS = range(1, 18)
_inflight = set()
_flight_lock = threading.Lock()


class _Rejected(Exception):
    pass


def _reject(reason):
    return {"__raw_text__": "error:202|" + reason}


def _mutate(note, apply, flight=None):
    # 506 的空体抽号没有单号。只拦截重叠的同一操作，不用时间窗口吞掉下一次主动操作。
    if flight is not None:
        with _flight_lock:
            if flight in _inflight:
                return _reject("操作处理中。")
            _inflight.add(flight)
    try:
        # 所有入口都先拿 L1 锁，再读取控制器，避免开关重建和验单交错。
        with state._lock, event_control._lock:
            return state.mutate(apply, note)
    except _Rejected as exc:
        # 正常 return（包括 None）都会触发 state.save，只有抛出才会连同副本一起丢弃。
        return _reject(str(exc))
    finally:
        if flight is not None:
            with _flight_lock:
                _inflight.remove(flight)


@lru_cache(maxsize=1)
def _published_windows(path, mtime_ns, size):
    # 读最近一次重建时实际下发的窗口。不能每次请求拿 now 重算 30 天，否则永不过期。
    with zipfile.ZipFile(path) as package:
        data = gzip.decompress(event_control._xor_bytes(package.read("catchdata.dat")))
    windows, vote = {}, None
    for line in data.splitlines():
        if not line.lstrip().startswith(b"{"):
            continue
        obj = json.loads(line)
        for row in obj.get("bingo_info", ()):
            windows[row["id"], row["event_stage"]] = (
                _cn_epoch(row["starttime"]), _cn_epoch(row["endtime"]))
        for row in obj.get("game_config_info", ()):
            if row["parameter_name"] == "2022_bikini_time":
                start, enter, _ = map(int, row["parameter_value"].split(","))
                vote = start, enter
    return windows, vote


def _windows():
    path = event_control.STC_ZIP
    try:
        stat = os.stat(path)
        return _published_windows(path, stat.st_mtime_ns, stat.st_size)
    except (OSError, ValueError, KeyError, EOFError, zipfile.BadZipFile):
        return {}, None


def _active_bingo(now):
    with event_control._lock:
        mode = event_control.load_state()["bingo"]
        if mode not in ("default", "on"):
            return None
        try:
            rows = stc("bingo_info")
        except OSError:
            return None
        windows = _windows()[0] if mode == "on" else {}
        for row in rows:
            key = row["id"], row["event_stage"]
            if mode == "on":
                start, end = windows.get(key, (None, None))
            else:
                start, end = _cn_epoch(row["starttime"]), _cn_epoch(row["endtime"])
            if start and end and start <= now <= end and int(row["grid_num"]) == 6:
                # 开关、其他活动触发的 STC 重建都不换期。只认原始活动身份。
                return ":".join((*key, row["starttime"])), row
    return None


def _board(d, period):
    book = d.setdefault("_gf_bingo", {"periods": {}})
    periods = book["periods"]
    old = book.get("active")
    if old != period:
        if old is not None:
            periods[old]["balances"] = [_item_num(d, i) for i in (_CARD, _CREDIT)]
        if period not in periods:
            periods[period] = {"grid": random.sample(_NUMBERS, 36), "lit": [], "paid": []}
        if old is not None:
            for item, amount in zip((_CARD, _CREDIT), periods[period].pop("balances", (0, 0))):
                delta = amount - _item_num(d, item)
                if delta:
                    state.add_item(d, item, delta)
        book["active"] = period
    return periods[period]


def _lines(board):
    lit = set(board["lit"])
    return [i for i, line in enumerate(_LINES) if all(board["grid"][p] in lit for p in line)]


def _settle(d, board, config, lines):
    prizes = [int(p) for p in config["line_prize_config"].split(",")]
    if len(prizes) != len(_LINES):
        raise _Rejected("连线奖励配置不完整。")
    due = [prizes[i] for i in lines]
    for tier in config["final_prize_config"].split(","):
        prize, count = map(int, tier.split("_"))
        if len(lines) >= count:
            due.append(prize)
    for pid in due:
        if pid in board["paid"]:
            continue
        package = _prize_for_grant(pid)
        if not package:
            raise _Rejected("奖励配置缺失，未扣除道具。")
        _grant_prize_assets(d, package)
        board["paid"].append(pid)


def _draw(d, board, config, number):
    if number is None:
        item, cost = _CARD, int(config["cost_raffle_ticket"])
    else:
        if number in board["lit"]:
            raise _Rejected("该号码已点亮。")
        item, cost = _CREDIT, int(config["choose_number_from_credit"])
    if len(board["lit"]) >= 36 or cost <= 0 or _item_num(d, item) < cost:
        raise _Rejected("已全部破译或道具不足。")
    state.add_item(d, item, -cost)
    if number is None:
        number = random.choice(board["grid"])
    if number in board["lit"]:
        state.add_item(d, _CREDIT, int(config["repeat_number_for_credit"]))
        lines = _lines(board)
    else:
        board["lit"].append(number)
        lines = _lines(board)
        _settle(d, board, config, lines)
    # 新号回调重建整份 lines_index。重复号保留原有连线。
    return {"new_number": number, "lines_index": lines}


# 只分配已有结算事件能推进的任务。禁止拿库存、请求参数或历史成就代替当日增量。
_ACTIONS = {
    "rescue": "collect_gun", "eat": "eat_gun", "eat_equip": "eat_equip",
    "retire_gun": "retire_gun", "heart_collect": "love_collect",
    "borrow_friend_team": "borrow_friend_team", "special_develop_gun": "special_develop_gun",
    "special_develop_fairy_notexp": "special_develop_fairy", "gun_level_up_count": "gun_level_up_count",
    "combat_simulation": "simulated_warfare", "upgrade": "upgrade",
    "map_capture": "map_capture", "s_win": "s_win", "auto_battle": "auto_mission",
    "explore": "explore_start", "like": "upvote", "gift": "open_gift",
    "consume_build_coin": "consume_build_coin", "retire_gun_core": "get_core",
}
_MISSION_MODES = {0: "mission_common_win", 1: "mission_emergent_win", 3: "mission_night_win"}
_LIVE_TASKS = set(_ACTIONS.values()) | set(_MISSION_MODES.values())


def _daily_tasks(board, config, now):
    day = str(_bj_day_start(now))
    days = board.setdefault("days", {})
    if day not in days:
        selected, used = {}, set()
        # 三类各抽一组。同一非零互斥组只保留一个任务，跨重启不重抽。
        rows = [r for r in stc("bingo_task_info") if r["task_name"] in _LIVE_TASKS]
        random.shuffle(rows)
        for kind in ("general", "difficulty", "recharge"):
            size = int(config["pay_task_num" if kind == "recharge" else "normal_task_num"])
            for row in rows:
                group = int(row["is_mutex"])
                if row["type"] != kind or group in used:
                    continue
                selected[row["task_id"]] = {"count": 0, "paid": False}
                if group:
                    used.add(group)
                size -= 1
                if size == 0:
                    break
        days[day] = selected
    return days[day]


def _task_rows(tasks):
    for row in stc("bingo_task_info"):
        if row["task_id"] in tasks:
            yield row, tasks[row["task_id"]]


def bingo_tick(d, keys, n):
    """由 quest._career_tick 在原业务锁内调用。当天第一次有效动作也计数。"""
    if n <= 0 or not any(k in _ACTIONS or k == "mission" for k in keys):
        return
    now = state.now()
    active = _active_bingo(now)
    if not active:
        return
    names = {_ACTIONS[k] for k in keys if k in _ACTIONS}
    if "mission" in keys:
        from .battle_settle import _BATTLE, _mission_row
        row = _mission_row(_BATTLE.get("mission_id")) or {}
        if int(row.get("campaign", -1)) >= 0 and not int(row.get("duplicate_type") or 0):
            names.add(_MISSION_MODES.get(int(row.get("if_emergency", -1))))
    period, config = active
    tasks = _daily_tasks(_board(d, period), config, now)
    for row, record in _task_rows(tasks):
        if row["task_name"] in names and not record["paid"]:
            record["count"] = min(int(row["size"]), record["count"] + n)


def bingo_pending(d):
    now = state.now()
    active = _active_bingo(now)
    if not active:
        return 0
    board = d.get("_gf_bingo", {}).get("periods", {}).get(active[0], {})
    tasks = board.get("days", {}).get(str(_bj_day_start(now)), {})
    return sum(not rec["paid"] and rec["count"] >= int(row["size"])
               for row, rec in _task_rows(tasks)) if tasks else 0


def _task_view(row, record):
    # 506 metadata usage 13432 的十二键。is_mutex 只用于选题。
    view = {k: row[k] for k in ("type", "task_name", "title", "content")}
    for k in ("task_id", "size", "ticket_num", "function_control_id", "task_type_id", "goto_page_id"):
        view[k] = int(row[k])
    view.update(user_size=record["count"], status=int(record["paid"]))
    return view


def _bingo(action, number=None):
    def apply(d):
        now = state.now()
        active = _active_bingo(now)
        if not active:
            raise _Rejected("密钥破译未开放。")
        period, config = active
        board = _board(d, period)
        if action == "user_bingo_info":
            return {"grid": board["grid"], "user_grid": [v in board["lit"] for v in board["grid"]],
                    "pay_task_refresh_count": 0, "lines_index": _lines(board)}
        if action == "tasklists":
            tasks = _daily_tasks(board, config, now)
            result = []
            for row, rec in _task_rows(tasks):
                # 单机在查看列表时一次领取已完成项，卡和当日收据共用这次 L1 替换。
                if rec["count"] >= int(row["size"]) and not rec["paid"]:
                    state.add_item(d, _CARD, int(row["ticket_num"]))
                    rec["paid"] = True
                result.append(_task_view(row, rec))
            return result
        return _draw(d, board, config, number)

    return _mutate("Bingo/" + action, apply, "random" if action == "random_num" else None)


@handler("Bingo/user_bingo_info")
def user_bingo_info(uid, req):
    return _bingo("user_bingo_info") if req == {} else _reject("棋盘请求无效。")


@handler("Bingo/tasklists")
def bingo_tasklists(uid, req):
    return _bingo("tasklists") if req == {} else _reject("任务请求无效。")


@handler("Bingo/random_num")
def bingo_random_num(uid, req):
    return _bingo("random_num") if req == {} else _reject("抽号请求无效。")


@handler("Bingo/choose_num")
def bingo_choose_num(uid, req):
    # 0x27debac 的 number 与 Gun.number 共用字面量，0x27debe0 调 Write(string)。
    if not isinstance(req, dict) or set(req) != {"number"} or req["number"] not in _NUMBERS:
        return _reject("请指定未点亮的号码。")
    return _bingo("choose_num", req["number"])


def _vote_open():
    mode = event_control.load_state()["campaigns"].get("c_-52")
    if mode == "permanent":
        return True
    if mode == "limited":
        window = _windows()[1]
        return window is not None and window[0] <= state.now() < window[1]
    return False


@handler("Event/bikiniVoteResult")
def bikini_vote_result(uid, req):
    with state._lock, event_control._lock:
        if req != {} or not _vote_open():
            return _reject("里坎投票未开放或请求无效。")
        votes = state.load().get("_gf_bikini_vote", {})
        # OPSCampaion52.CheckVoteJson 按候选顺序、非人形 ID 逐项 .Int。
        own = {kind: {"target_%d" % i: votes.get(kind, {}).get(str(i), 0)
                      for i in _TARGETS} for kind in ("type1", "type2")}
        return {"bikini_vote_type1_total": own["type1"].copy(),
                "bikini_vote_type2_total": own["type2"].copy(), "bikini_vote_with_user": own}


@handler("Event/bikiniVote")
def bikini_vote(uid, req):
    if (not isinstance(req, dict) or set(req) != {"type", "target", "num"}
            or any(type(v) is not int for v in req.values())):
        return _reject("投票参数无效。")
    kind, target, num = req["type"], req["target"], req["num"]
    if kind not in _VOTES or target not in _TARGETS or not 0 < num <= 2147483647:
        return _reject("投票参数无效。")

    def apply(d):
        if not _vote_open():
            raise _Rejected("里坎投票未开放。")
        item = _VOTES[kind]
        if _item_num(d, item) < num:
            raise _Rejected("选票不足。")
        votes = d.setdefault("_gf_bikini_vote", {}).setdefault("type%d" % kind, {})
        total = votes.get(str(target), 0) + num
        if total > 2147483647:
            raise _Rejected("票数超出上限。")
        state.add_item(d, item, -num)
        votes[str(target)] = total
        return {}  # ResuestResult 只解 JSON，按本次请求自行更新本地计数。

    return _mutate("Event/bikiniVote", apply, (kind, target, num))
