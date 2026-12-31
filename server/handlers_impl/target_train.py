"""506 靶机。客户端读 5016/5116..5118、在本地保存编队及战报。"""
import json
import math

import state

from .common import _game_config_int, _mi_int, _stc_objs, _stc_zip_rows, handler


_KEY = "_target_train"
_COLLECT = "targettrain_collect_user_info"
_IDENTITY = ("enemy_team_id", "fight_type", "fight_coef", "fight_environment_group")


def _reject():
    return {"__raw_text__": "error:202|靶机训练数据无效，请重新选择。"}


def _one_int(req, name):
    if isinstance(req, dict) and set(req) == {name} and type(req[name]) is int:
        return req[name]
    return 0


def _player(uid):
    d = state.load()
    user = d.get("user_info") or {}
    book = d.get(_KEY, {})
    gate = next((r for r in _stc_objs("function_control_info")
                 if r.get("function_name") == "targetTrain"), None)
    if (not gate or _mi_int(gate, "turn_on") != 1
            or _mi_int(user, "lv") < _mi_int(gate, "need_level")
            or not uid or str(user.get("id")) != str(uid)
            or not isinstance(book, dict) or book.get("owner", str(uid)) != str(uid)):
        return None
    return d


def _stage(mid):
    # 5116: id, target_type, ..., difficult_level_limit, difficult_level,
    # recommend_level, target_id, battle_timelimit, hp_is_re, is_time_limit ...
    if type(mid) is not int or mid <= 0:
        return None
    row = next((r for r in _stc_zip_rows(5116) if len(r) == 28 and r[0] == mid), None)
    if not row or not 1 <= row[12] <= row[11] or mid % 100 != row[12]:
        return None
    # 当前表的 42 个特殊靶均已闭服，不能按免费常驻靶结算或发放活动奖励。
    if row[1] not in (1, 2, 4) or row[17] or any(row[20:27]):
        return None
    return row


def _enemy(team):
    return next((r for r in _stc_zip_rows(5035) if len(r) > 18 and r[0] == team), None)


def _target_career(d):
    """只认本账号已核验的演习标靶首胜，不从收藏、计数、任务码或最佳秒数推断。"""
    book = d.get(_KEY) or {}
    if not isinstance(book, dict) or book.get("owner") != str(state.ui(d).get("id")):
        return {}
    wins = book.get("qualified", {})
    if not isinstance(wins, dict):
        return {}
    return {"targettrain_paas_%d" % r[12]: 1 for r in _stc_zip_rows(5116)
            if len(r) == 28 and r[1] == 2 and 1 <= r[12] <= 5
            and str(wins.get(str(r[0]))) in r[14].split(",")}


@handler("Targettrain/battleLog")
def targettrain_battle_log(uid, req):
    # GoBattle -> TargetTrainTrack 发 5016 的父 ID，不含难度或敌队。
    base = _one_int(req, "mission_id")
    if not _stage(base * 100 + 1) or not any(
            r[0] == base and r[1] == 8 for r in _stc_zip_rows(5016)):
        return _reject()
    with state._lock:
        d = _player(uid)
        if d is None:
            return _reject()
        book = d.setdefault(_KEY, {"owner": str(uid)})
        if book.get("active") != base:
            book.update(active=base, opened=state.now())
            state.save(d, "Targettrain/battleLog")
        return []


def _valid_enemy(row, log, d):
    enemy = log.get("enemyID")
    if type(enemy) is not int:
        return False
    if row[1] == 4:
        # 收藏靶的 enemyID 是 5035 敌队号。演习靶写的是 5118 行号。
        key = (enemy, log.get("fightType"), log.get("fightTypeCoef"), log.get("environmentCoef"))
        rows = d.get(_COLLECT, [])
        return (isinstance(rows, list) and _collect_key(key)
                and any(_matches(r, key, state.ui(d)["id"]) for r in rows))
    if row[1] == 1:
        # 定制靶不赋值 RecordData.enemyID。四个设置都是 5117 一基序号。
        cfg = next((x for x in _stc_zip_rows(5117) if x[0] == row[12]), None)
        keys = ("DodgeLevel", "ArmorLevel", "ShieldLevel", "ForcefieldLevel")
        if (enemy != 0 or not cfg or type(log.get("ForcefieldPercent")) is not int
                or log["ForcefieldPercent"] not in (30, 50, 70, 100)
                or not all(type(log.get(k)) is int and 1 <= log[k] <= len(cfg[i].split(","))
                           for k, i in zip(keys, (1, 3, 5, 7)))):
            return False
        enemy = int(row[14])
    if str(enemy) not in row[14].split(","):
        return False
    return any(r[0] == enemy and _enemy(r[5]) for r in _stc_zip_rows(5118))


@handler("Targettrain/endBattle")
def targettrain_end_battle(uid, req):
    """常驻靶由 connection_3060.lua 在 SaveRecordToLocal 后补送原生结算字段。"""
    if not isinstance(req, dict):
        return _reject()
    mid, win, score = req.get("mission_id"), req.get("is_win"), req.get("score")
    row = _stage(mid)
    if (not row or type(win) is not int or win not in (0, 1)
            or type(score) not in (int, float) or not 0 <= score <= row[15]
            or (win and not score) or round(score, 2) != score
            or not isinstance(req.get("log_data"), str)):
        return _reject()
    try:
        log = json.loads(req["log_data"])
    except (ValueError, RecursionError):
        return _reject()
    if not isinstance(log, dict) or not isinstance(log.get("StatisticData"), list):
        return _reject()
    stamp, elapsed = log.get("Timestamp"), log.get("BattleTime")
    if (type(stamp) is not int or stamp <= 0 or type(elapsed) not in (int, float)
            or not 0 <= elapsed <= row[15] or not math.isclose(elapsed, score, abs_tol=0.0001)
            or type(log.get("RecordType")) is not int or log["RecordType"] != row[1]
            or type(log.get("DifficultLevel")) is not int or log["DifficultLevel"] != row[12]
            or type(log.get("IsDamageOn")) is not bool or type(log.get("IsLifeInfi")) is not bool):
        return _reject()
    with state._lock:
        d = _player(uid)
        if d is None or not _valid_enemy(row, log, d):
            return _reject()
        book = d.get(_KEY, {})
        if book.get("owner") != str(uid):
            return _reject()
        # 只留结算凭据。相同时间戳的重复包不能翻案，也不能消耗后续挑战。
        result = dict(mid=mid, stamp=stamp, win=win, score=score, enemy=log["enemyID"],
                      attack=log["IsDamageOn"], infinite=log["IsLifeInfi"])
        last = book.get("last", {})
        if result == last:
            return {}
        if (book.get("active") != mid // 100 or stamp <= last.get("stamp", 0)
                or not book["opened"] - 1 <= stamp <= state.now() + 1):
            return _reject()
        book.pop("active")
        book.pop("opened")
        book["last"] = result
        if win and not result["infinite"]:
            best = book.setdefault("best", {})
            best[str(mid)] = min(score, best.get(str(mid), score))
            if row[1] == 2 and result["attack"]:
                book.setdefault("qualified", {}).setdefault(str(mid), result["enemy"])
        state.save(d, "Targettrain/endBattle")
        return {}


@handler("Targettrain/career")
def targettrain_career(uid, req):
    # RequestBattleFinish 0x2156788..0x215734c 只检查类型和两个开关，未检查胜负。
    # 旧客户端的通知仍可完成，但任何单独的 career_code 都不能签发通关。
    level = _one_int(req, "career_code") - 10000
    with state._lock:
        if _player(uid) is None or not any(
                r[1] == 2 and r[12] == level for r in _stc_zip_rows(5116)):
            return _reject()
        return []


@handler("Targettrain/log")
def targettrain_log(uid, req):
    mid = _one_int(req, "mission_id")
    with state._lock:
        d = _player(uid)
        if d is None or not _stage(mid):
            return _reject()
        book = d.get(_KEY, {})
        # RequestGetPersonalRecordHandler 直接把 WWW.text 与 "S" 拼接。
        return {"__raw_text__": str(book.get("best", {}).get(str(mid), 0))}


def _collect_key(key):
    team, kind, coef, env = key
    if (type(team) is not int or team <= 0 or type(kind) is not int
            or not isinstance(coef, str) or not isinstance(env, str)
            or not _game_config_int("collect_target_switch")):
        return False
    row = _enemy(team)
    if not row or row[18] != 1:
        return False
    if kind != 0 and not any(r[0] == kind for r in _stc_zip_rows(5163)):
        return False
    if env:
        skills = {str(r[0]) for r in _stc_zip_rows(5162)}
        if any(x and x not in skills for x in env.split(";")):
            return False
    return True


def _matches(row, key, uid):
    return (isinstance(row, dict) and str(row.get("user_id")) == str(uid)
            and all(str(row.get(k)) == str(v) for k, v in zip(_IDENTITY, key)))


def _collect(uid, req, action):
    keys = set(_IDENTITY)
    if action == "add":
        keys.add("order_id")
    if not isinstance(req, dict) or set(req) != keys:
        return _reject()
    key = tuple(req[k] for k in _IDENTITY)
    if not _collect_key(key):
        return _reject()
    with state._lock:
        d = _player(uid)
        if d is None:
            return _reject()
        rows = d.setdefault(_COLLECT, [])
        if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
            return _reject()
        hit = next((r for r in rows if _matches(r, key, uid)), None)
        ack = {"__raw_text__": "1"}
        if action == "add":
            pos, limit = req["order_id"], _game_config_int("collect_target_num")
            if type(pos) is not int or not 1 <= pos <= limit:
                return _reject()
            if hit:
                return ack if str(hit.get("order_id")) == str(pos) else _reject()
            if len(rows) >= limit or any(str(r.get("order_id")) == str(pos) for r in rows):
                return _reject()
            new = {k: str(v) for k, v in req.items()}
            new["user_id"] = str(uid)
            new["is_lock"] = "0"
            rows.append(new)
        elif action == "del":
            if not hit:
                return ack
            if str(hit.get("is_lock")) != "0":
                return _reject()
            rows.remove(hit)
            d.get(_KEY, {}).get("locks", {}).pop(str(hit["order_id"]), None)
        else:
            if not hit or str(hit.get("is_lock")) not in ("0", "1"):
                return _reject()
            # 原生只有四键翻转，无期望状态或操作序号。同秒同一行的并发重试合并。
            book = d.setdefault(_KEY, {"owner": str(uid)})
            toggles = book.setdefault("locks", {})
            slot, now = str(hit["order_id"]), state.now()
            if toggles.get(slot) == now:
                return ack
            toggles[slot] = now
            hit["is_lock"] = "0" if str(hit["is_lock"]) == "1" else "1"
        state.save(d, "Targettrain/%sCollect" % action)
        return ack


@handler("Targettrain/addCollect")
def targettrain_add_collect(uid, req):
    return _collect(uid, req, "add")


@handler("Targettrain/lockCollect")
def targettrain_lock_collect(uid, req):
    return _collect(uid, req, "lock")


@handler("Targettrain/delCollect")
def targettrain_del_collect(uid, req):
    return _collect(uid, req, "del")
