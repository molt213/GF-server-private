"""迷笼猜想和 22 重困境。沿用 Mission、战场快照、胜利事务与钥匙图。"""
import copy
import json
import random
import re
from contextvars import ContextVar
from hashlib import sha256
from pathlib import Path
from functools import wraps

import event_control
import state

from .common import _item_num, _mi_int, _stc_zip_rows

MAZE = range(11321, 11331)
ROGUE = range(11321, 11333)
CARDS = range(11659, 11668)
MISSIONS = frozenset(ROGUE) | frozenset(CARDS)
BOOK = "_gf_rogue_card"
RUN = "rogue_card"
ERROR = {"__raw_text__": "error:202|活动未开放、战局不匹配或操作无效。"}
_CAST = {"buildingSkillPerform", "myforceSkillPerform", "arbitrarySkillPerform"}
_RESET = {"weakReset": "mission_id", "missionGroupReset": "mission_group_id"}
_REPLAY = {"abortMission", "accountMission", "startTurn", "endEnemyTurn", "teamMove"}
_GROUP = {26: "c_-59", 34: "c_-69"}
_TABLES = {}


class _Invalid(Exception):
    pass


def _check(ok):
    if not ok:
        raise _Invalid


def _num(value):
    _check(type(value) in (int, str) and re.fullmatch(r"[1-9][0-9]{0,8}", str(value)))
    return int(value)


def _table(tid):
    # common 按表包 mtime 失效，索引不留用户或活动开关。
    rows = _stc_zip_rows(tid)
    old = _TABLES.get(tid)
    if old is None or old[0] is not rows:
        index = {r[0]: r for r in rows if r}
        _TABLES[tid] = rows, index
    return _TABLES[tid][1]


def _campaign(mid):
    return "c_-59" if mid in ROGUE else "c_-69"


def _final_ready(keys):
    return isinstance(keys, dict) and all(_mi_int(keys, k) >= 1
                                          for k in ("1132300", "1132600", "1132900"))


def _eligible(bs, d, mid):
    # 直接检查已持有的 5016 钥匙。旧 is_open、声明的胜场和客户端传来的键均不能越过门槛。
    owner, _, _, gates, _, _ = bs._event_graph()
    keys = d.get("mission_key_with_user_info") or {}
    if owner.get(mid) != _campaign(mid) or not isinstance(keys, dict):
        return False
    if mid == 11330 and not _final_ready(keys):
        return False
    if any(bs._closed(r) for r in d.get("mission_with_user_info") or []
           if isinstance(r, dict) and _mi_int(r, "mission_id") == mid):
        return False
    return all(any(_mi_int(keys, k) >= n for k, n in term) for term in gates.get(mid, ()))


def overlay(d, opened):
    d.pop(BOOK, None)
    if not _final_ready(d.get("mission_key_with_user_info")):
        for row in d.get("mission_with_user_info") or []:
            if isinstance(row, dict) and _mi_int(row, "mission_id") == 11330:
                row["is_open"] = "0"
    mid = _mi_int(d.get("mission_act_info"), "mission_id") if isinstance(d.get("mission_act_info"), dict) else 0
    if mid in MISSIONS and _campaign(mid) not in opened:
        d["mission_act_info"] = None


def _reserved(req):
    raw = req.get("active_mission_skills")
    keys = list(raw) if isinstance(raw, dict) else []
    keys.extend(req.get(k) for k in ("mission_skill_config_id", "skill_id"))
    return any(re.fullmatch(r"(59|69)\d{4}", str(k)) for k in keys)


# 原有活动调用链只传 uid、req。草稿只在这次同步结算栈内可见，不接受客户端注入。
_TRIAL = ContextVar("rogue_card_trial", default=None)


class _Draft:
    def __init__(self, player, mid):
        self.player = player
        self.mid = mid
        self.rewards = []
        self.enemy = 0
        self.won = False
        self.recorded = False


def draft(mid=None):
    trial = _TRIAL.get()
    if trial is not None and (mid is None or trial.mid == mid):
        return trial


def record_result(spot):
    """编制、实例和本场胜负都已确认。计分和整关判定需要看到本轮击破。"""
    from . import battle_settle as bs
    trial = draft()
    run = bs._BATTLE[RUN]
    run["failed"] = not trial.won
    if trial.won and trial.mid in MAZE:
        _advance(bs, run, spot)
    trial.recorded = True


def _finish(bs, fn, uid, req, d, mid, run_id):
    b = bs._BATTLE
    _check(str(state.ui(d).get("id")) == str(uid))
    _check(str(req.get("battle_started_ns", run_id)) == run_id)
    req = bs._melee_request(req, "team_id")
    _check(req is not None)
    spot, won = req["spot_id"], req["if_enemy_die"]
    roster = {g["id"]: g["life"] for g in req.get("guns", [])}
    mvp = req.get("mvp", 0)
    _check(not mvp or mvp in roster)
    stamp = req.get("current_time")
    # 506 没有必传局号。仅保存带业务时刻的摘要，不记录设备信息和录像。
    # 可选的局号、敌实例和模板需与战场核对，并能区分同秒、同点的合法连续战斗。
    reported = [str(req[k]) if k in req else None
                for k in ("battle_started_ns", "seed", "enemy_instance_id", "enemy_team_id")]
    body = [mid, spot, reported, str(stamp), mvp, sorted(roster.items()), "guns" in req]
    key = sha256(json.dumps(body).encode()).hexdigest()
    content = [won, req.get("boss_hp"), req.get("enemy_hp_percent"),
               [req.get(k) for k in bs._TARGET_KEYS]]
    digest = sha256(json.dumps(content).encode()).hexdigest()
    book = d.setdefault(BOOK, {})
    receipts = book.setdefault("receipts", {})
    last = receipts.get(_campaign(mid)) or {}
    if last.get("id") == run_id and last["key"] == key:
        _check(last["won"] == won and last["terminal"] == (not b.get("mission_id")))
        _check(last.get("digest") == digest)
        for field in ("enemy_instance_id", "enemy_team_id", "seed", "team_id"):
            _check(field not in req or str(req[field]) == str(last[field]))
        return copy.deepcopy(last["reply"])
    _check(b.get("started") and b.get("mission_id") == mid)
    _check(not stamp or key not in book.get("seen", ()))
    target = bs._battle_target(req)
    _check(target is not None)
    enemy, iid = target["team"], target["iid"]
    ordinary = target["type"] == 4
    kill_id = iid if ordinary else "ally:%d" % iid
    rows = bs._battle_spot_act() if ordinary else b.get("ally_instances") or []
    instance = "enemy_instance_id" if ordinary else "ally_instance_id"
    _check(kill_id not in (b.get("ach_killed_enemy_iids") or [])
           and sum(int(r.get(instance) or 0) == iid for r in rows) == 1)
    actors = bs._unit_at(req, "team_id")
    _check(len(actors) <= 1)
    team = actors[0][1] if actors else 0
    if roster:
        teams = {str(g["id"]): str(g.get("team_id")) for g in d.get("gun_with_user_info") or []}
        owners = {teams.get(str(gid)) for gid in roster}
        _check(len(owners) == 1 and owners <= (b.get("team_spots") or {}).keys())
        _check(not team or str(team) in owners)
        team = int(owners.pop())
    _check("team_id" not in req or _num(req["team_id"]) == team)
    if mid in MAZE:
        # 每层固定一只初始敌实例，移动不改变实例号。传送可以换层，不能替代前一层击破。
        order = [(r[0], r[4]) for r in sorted(bs._map_spots(mid)) if r[4]]
        kills = b[RUN]["kills"]
        _check(ordinary and 0 <= kills < len(order) and (iid, enemy) == order[kills])
    trial = _Draft(d, mid)
    trial.enemy, trial.won = iid, won
    receipts[_campaign(mid)] = dict(id=run_id, key=key, digest=digest, won=won, enemy_instance_id=iid,
                                     target_type=target["type"],
                                     enemy_team_id=enemy, seed=b["seed"], team_id=team,
                                     kills=_mi_int(b, "enemy_kills") + int(won))
    if stamp:
        book["seen"] = (book.get("seen", []) + [key])[-200:]
    return _settle(bs, fn, uid, req, trial)


def reward_ledger():
    from . import battle_settle as bs
    path = Path(bs.MISSION_REWARD_LEDGER_FILE)
    if not path.exists():
        return {}
    ledger = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(ledger, dict) or not all(isinstance(row, dict) for row in ledger.values()):
        raise ValueError("活动奖励账本无效")
    return ledger


def _mail_digest(mail):
    # 已读、加锁和领取状态可变。按本次投递的邮件号及固定内容核实，旧信不猜来源。
    fixed = {k: v for k, v in mail.items() if k not in ("if_read", "if_locked", "if_received", "id")}
    return sha256(json.dumps(fixed, sort_keys=True).encode()).hexdigest()


def issued_mail(d, mail):
    sent = (d.get(BOOK) or {}).get("mail", {})
    if sent and str(mail.get("type")) == "1" and str(mail.get("user_id")) == str(state.ui(d).get("id")):
        rid = str(mail.get("id"))
        for mid, rec in sent.items():
            if rec["id"] == rid and rec["digest"] == _mail_digest(mail):
                return mid


def _publish_rewards(bs, common, uid, rewards, player):
    # 邮件与台账不能覆盖恢复前已新增的其他行。邮件暂存文件的原子移走即投递凭据，
    # 即使替换后进程中断、玩家随后领信并删除，也不能再生成一封。
    ledger = reward_ledger()
    got = ledger.setdefault(uid, {})
    if any(mid not in got for mid in rewards):
        got.update({mid: 1 for mid in rewards})
        bs._save_mission_reward_ledger(ledger)
    pending = common._MAIL_PATH.with_suffix(".rogue")
    if not pending.exists():
        return
    with common._lock:
        path = common._MAIL_PATH
        mails = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
        if not isinstance(mails, list):
            raise ValueError("活动奖励邮箱无效")
        rows = json.loads(pending.read_bytes())[-len(rewards):]
        sent = player[BOOK]["mail"]
        used = {str(m.get("id")) for m in mails}
        changed = False
        for mid, row in zip(rewards, rows, strict=True):
            rec = sent[mid]
            if _mail_digest(row) != rec["digest"]:
                raise ValueError("活动首胜邮件不匹配")
            if rec["id"] in used:
                rec["id"] = str(max(int(k) for k in used if k.isdecimal()) + 1)
                changed = True
            used.add(rec["id"])
            mails.append(dict(row, id=rec["id"]))
        if changed:
            # 中断期间已有其他投递占号。先调整收据，再一次性投递。
            state.save(player, "Mission/rogue_card mail id")
        common._MAIL_TMP.write_text(json.dumps(mails, ensure_ascii=False), encoding="utf-8")
        common._MAIL_TMP.replace(pending)
        try:
            pending.replace(path)
        finally:
            common._cache.pop("mails", None)


def recover():
    """调用方持有玩家锁，启动导入时尚未接收请求。L1 原子替换是唯一提交点。"""
    from . import battle, battle_settle as bs, common
    path = battle._BATTLE_STATE_PATH
    stage = path.with_suffix(".rogue")
    if not stage.exists():
        return
    player = state.load()
    commit = (player.get(BOOK) or {}).get("commit") or {}
    raw = stage.read_bytes()
    if sha256(raw).hexdigest() != commit.get("board"):
        # 战局已准备，但对应的玩家档未提交。
        common._MAIL_PATH.with_suffix(".rogue").unlink(missing_ok=True)
        stage.unlink()
        return
    data = json.loads(raw)
    uid = str(state.ui(player).get("id"))
    if data.get("uid") != uid:
        raise ValueError("活动战局所属玩家不匹配")
    if commit["rewards"]:
        _publish_rewards(bs, common, uid, commit["rewards"], player)
    if path.exists() and sha256(path.read_bytes()).hexdigest() != commit["before"]:
        # 之后已另开一局。只补已承诺的奖励，不复活旧战场。
        stage.unlink()
        return
    stage.replace(path)
    battle._BATTLE.clear()
    battle._BATTLE.update(data)
    bs._LAST_MISSION_RESULT.clear()
    bs._LAST_MISSION_RESULT.update(data.get("last_result") or {})


def _settle(bs, fn, uid, req, trial):
    from . import battle, common
    b = bs._BATTLE
    before, cache = dict(b), dict(bs._LAST_MISSION_RESULT)
    b.update(copy.deepcopy(before))
    token = _TRIAL.set(trial)
    prepared = committed = False
    try:
        result = fn(uid, req)
        _check(isinstance(result, dict) and result)
        if "__raw_text__" in result:
            return result
        _check(not result.get("error") and result.get("result") is not False)
        terminal = not b.get("mission_id")
        if terminal:
            _check(result.get("mission_win_result") or result.get("mission_lose_result"))
        else:
            _check(b.get(RUN) and "spot_act_info" in result
                   and "mission_win_result" not in result and "mission_lose_result" not in result)
            _expose(result, b)
        book = trial.player.setdefault(BOOK, {})
        if trial.enemy:
            _check(trial.recorded)
            receipt = book["receipts"][_campaign(trial.mid)]
            receipt.update(reply=copy.deepcopy(dict(result)), terminal=terminal)
        path = battle._BATTLE_STATE_PATH
        stage = path.with_suffix(".rogue")
        raw = json.dumps(b, ensure_ascii=False, separators=(",", ":")).encode()
        book["commit"] = dict(board=sha256(raw).hexdigest(), rewards=[m for m, _ in trial.rewards],
                              before=sha256(path.read_bytes()).hexdigest() if path.exists() else "")
        prepared = True
        stage.write_bytes(raw)
        if trial.rewards:
            # 正式档只存邮件号与不可变部分的摘要，原始行只作本次替换的临时输入。
            sent = book.setdefault("mail", {})
            nid = max((int(rec["id"]) for rec in sent.values()), default=0)
            for mid, row in trial.rewards:
                nid = max(nid + 1, int(row["id"]))
                sent[mid] = dict(id=str(nid), digest=_mail_digest(row))
            common._MAIL_PATH.with_suffix(".rogue").write_text(
                json.dumps([row for _, row in trial.rewards], ensure_ascii=False), encoding="utf-8")
        state.save(trial.player, "Mission/rogue_card mid=%s" % trial.mid)
        committed = True
        recover()
        return result
    finally:
        _TRIAL.reset(token)
        if not committed:
            b.clear()
            b.update(before)
            bs._LAST_MISSION_RESULT.clear()
            bs._LAST_MISSION_RESULT.update(cache)
            if prepared:
                # save 的日志写在 L1 替换之后。根据真实提交标记决定清理或补完。
                recover()


def guard(route, fn):
    """只拦截这两组战局，保持 handler 注册和直接调用走同一个入口。"""
    action = route.split("/", 1)[1]
    if action in {"startBreakoutMission", "shoppingBreakout", "breakoutBattleWin",
                  "abortBreakout", "teamBreakout", "organizePackage"}:
        return fn
    if not fn.__module__.endswith((".battle", ".battle_settle")) and action not in (
            "drawEvent", "eventDraw", "quickFixGun"):
        return fn
    # 同一函数可绑定多条别名，各路由仅包一次。
    fn = getattr(fn, "_mission_impl", fn)

    @wraps(fn)
    def wrapped(uid, req):
        from . import battle_settle as bs
        data = req if isinstance(req, dict) else {}
        b = bs._BATTLE
        with state._lock:
            recover()
            active = b.get("mission_id")
            cached = (b.get("last_result") or {}).get("mission_id") if not active else 0
        group = 0
        if action in _RESET:
            # 506 每条重置只有一个目标。先验显式字段，不能回退当前局或截断浮点组号。
            field = _RESET[action]
            if (data.keys() & _RESET.values()) != {field}:
                return ERROR
            try:
                target = _num(data[field])
            except _Invalid:
                return ERROR
            mid, group = (target, 0) if action == "weakReset" else (0, target)
        elif (active in MISSIONS or cached in MISSIONS) and "mission_id" in data:
            try:
                mid = _num(data["mission_id"])
            except _Invalid:
                return ERROR
        else:
            mid = _mi_int(data, "mission_id")
        if action in ("eventDraw", "drawEvent"):
            from .quest import _event_draw_groups
            # 空数组也会读取当前部署图，复用路由本身的组号解析和回退。
            groups = _event_draw_groups(data)
            required = {_GROUP[k] for k in groups if k in _GROUP}
            if _mi_int(data, "draw_event_id") in range(671, 679):
                required.add("c_-59")
            if required and not required <= event_control.open_campaigns():
                return ERROR
            if not mid:
                return fn(uid, req)
        if (active not in MISSIONS and mid not in MISSIONS and group not in _GROUP
                and not (cached in MISSIONS and action in _REPLAY | {"battleFinish"})):
            if "Skill" in action and _reserved(data):
                return ERROR
            return fn(uid, req)
        with state._lock, event_control._lock:
            try:
                return _request(bs, action, fn, uid, data)
            except _Invalid:
                return ERROR

    wrapped._mission_impl = fn
    return wrapped


def _request(bs, action, fn, uid, req):
    b = bs._BATTLE
    active = b.get("mission_id") or 0
    mid = _mi_int(req, "mission_id") or active
    if "mission_id" in req and (mid in MISSIONS or active in MISSIONS):
        _check(_num(req["mission_id"]) == mid)
    opened = event_control.open_campaigns()
    if action in ("startMission", "combinationInfo", "intelligencePoint"):
        if mid in MISSIONS:
            _check("mission_id" in req and _campaign(mid) in opened)
            d = state.load()
            _check(str(state.ui(d).get("id")) == str(uid) and _eligible(bs, d, mid))
            _check(not req.get("daily_param"))
            if action == "startMission":
                spots = {row[0] for row in bs._map_spots(mid)}
                for field in ("spots", "vehicle_spots", "squad_spots", "sangvis_spots",
                              "mission_ally_spots", "ally_spots"):
                    rows = req.get(field) or []
                    _check(isinstance(rows, list))
                    for row in rows:
                        _check(isinstance(row, dict) and _num(row.get("spot_id")) in spots)
        if action == "startMission":
            restored = _switch(bs, uid, mid, req, opened)
            if restored is not None:
                return restored
        result = fn(uid, req)
        if mid in MISSIONS and b.get("mission_id") == mid and b.get(RUN) and not result.get("__raw_text__"):
            _expose(result, b)
        return result
    if action in ("eventDraw", "drawEvent"):
        _check(mid not in MISSIONS or _campaign(mid) in opened)
        return fn(uid, req)
    if action in _RESET:
        if action == "weakReset":
            _check(mid in MISSIONS)
            owner = _campaign(mid)
        else:
            owner = _GROUP.get(_num(req.get("mission_group_id")))
        _check(owner in opened)
        if not active:
            _check(str(state.ui(state.load()).get("id")) == str(uid))
            return {}  # 同一玩家无活动局时的重发不写入。
        _check(active in MISSIONS and _campaign(active) == owner)
    if not active:
        last = b.get("last_result") or {}
        mid = mid or last.get("mission_id")
        if action in _REPLAY | {"battleFinish"} and last.get("mission_id") in MISSIONS:
            _check(mid == last["mission_id"])
        if mid not in MISSIONS and not _reserved(req):
            return fn(uid, req)
        if action == "battleFinish":
            _check(mid == last.get("mission_id") and str(uid) == last.get("uid")
                   and _campaign(mid) in opened and last.get("run_id"))
            return _finish(bs, fn, uid, req, state.load(), mid, last["run_id"])
        _check(action in _REPLAY and mid == last.get("mission_id")
               and str(uid) == last.get("uid") and _campaign(mid) in opened)
        _check("battle_started_ns" not in req or str(req["battle_started_ns"]) == last.get("run_id"))
        if action not in ("accountMission", "abortMission"):
            return bs._replay_pending_result({}, uid, action)
        return fn(uid, {"mission_id": mid})
    _check(mid == active and mid in MISSIONS and _campaign(mid) in opened)
    run = b.get(RUN)
    _check(run and str(uid) == b["uid"] and run["mid"] == mid)
    _check(str(req.get("battle_started_ns", run["id"])) == run["id"])
    _check(str(req.get("seed", b["seed"])) == str(b["seed"]))
    d = state.load()
    _check(_valid(bs, d, mid))
    if action in _RESET:
        bs._finish_battle(mid)
        return {}
    if action in _CAST:
        return _perform(bs, d, req)
    _check(not _reserved(req) or "Skill" not in action)
    if action in ("accountMission", "battleFinish", "abortMission"):
        # 只用本局击破、回合、脚本事件。尤其 11665 不采信上报的 turn=5。
        req = {k: v for k, v in req.items() if k not in ("turn", "enemydie_num", "win_type_ids")}
    if action == "battleFinish":
        return _finish(bs, fn, uid, req, d, mid, run["id"])
    if action in ("startTurn", "accountMission", "abortMission"):
        return _settle(bs, fn, uid, req, _Draft(d, mid))
    result = fn(uid, req)
    if b.get(RUN) and action == "teamMove" and "__raw_text__" not in result:
        _expose(result, b)
    return result


def _valid(bs, d, mid, battle=None):
    b = bs._BATTLE if battle is None else battle
    run = b.get(RUN)
    receipt = (d.get(BOOK) or {}).get("receipts", {}).get(_campaign(mid))
    # 同局中断后若只还原了较早战场，不能以新时刻再次结算已消费的敌实例。
    return (run and run["mid"] == mid == b.get("mission_id")
            and (not receipt or receipt["id"] != run["id"]
                 or receipt["kills"] == _mi_int(b, "enemy_kills"))
            and run["id"] == str(b.get("battle_started_ns"))
            and b.get("uid") == str(state.ui(d).get("id"))
            and int((d.get(BOOK) or {}).get("settled", {}).get(str(mid), 0)) < int(run["id"])
            and _eligible(bs, d, mid))


def _switch(bs, uid, mid, req, opened):
    """关活动后仍能开普通图。跨活动时只挂起已关闭的局，重开首进恢复。"""
    b = bs._BATTLE
    old = b.get(RUN)
    if old:
        _check(b.get("uid") == str(uid))
        deployment = any(k in req for k in ("spots", "mission_ally_spots", "ally_spots",
                                            "sangvis_spots", "squad_spots", "vehicle_spots"))
        if old["mid"] == mid and ("battle_started_ns" in req or req.get("resume") or not deployment):
            _check(str(req.get("battle_started_ns", old["id"])) == old["id"])
            _check(_valid(bs, state.load(), mid))
            return _resume(bs)
    paused = None
    if mid in MISSIONS:
        d = state.load()
        paused = (d.get(BOOK) or {}).get("paused", {}).get(_campaign(mid))
        if paused and paused.get("mission_id") == mid:
            _check(paused["uid"] == str(uid) and _valid(bs, d, mid, paused))
            _check(str(req.get("battle_started_ns", paused[RUN]["id"])) == paused[RUN]["id"])
        else:
            paused = None
            _check("battle_started_ns" not in req and not req.get("resume"))
    if old:
        key = _campaign(old["mid"])
        if key not in opened:
            if not paused:
                from . import battle
                try:
                    battle._boss_index()
                except battle._HealthError as exc:
                    return {"__raw_text__": "error:202|%s。" % exc}
            def park(d):
                _check(str(state.ui(d).get("id")) == str(uid))
                d.setdefault(BOOK, {}).setdefault("paused", {})[key] = copy.deepcopy(b)
            state.mutate(park, "Mission/closed event pause")
    if paused:
        b.clear()
        b.update(paused)
        bs._LAST_MISSION_RESULT.clear()
        bs._persist_battle()
        state.mutate(lambda d: d[BOOK]["paused"].pop(_campaign(mid)), "Mission/reopen event")
        return _resume(bs)
    return None


def _resume(bs):
    b = bs._BATTLE
    mid = b["mission_id"]
    buildings = bs._mission_buildings(mid)
    result = {"mission_id": mid, "spot_id": b["spot_id"], "seed": b["seed"], "ap": b["ap"],
              "spot_act_info": bs._guard_wire_rows(bs._battle_spot_act()),
              "building_info": buildings, "spot_trans_buiding": json.dumps(buildings),
              "ally_instance_info": bs._ally_instance_rows(), "enemy_instance_info": bs._enemy_instance_map(mid),
              "squad_info": [], "vehicle_info": [], "night_spots": [], "night_enemy": [],
              "night_ally": [], "fairy_effect": [], "result": True, "error": "",
              "daily_info": bs._daily_info(None), "support_info": dict(b.get("support_result") or {})}
    _expose(result, b)
    return result


def _expose(result, b):
    # gf_* 是本地扩展，不能当作 506 已确认的回包字段。
    result["gf_rogue_card"] = copy.deepcopy(b[RUN])
    result["type5_score"] = b.get("type5_score", 0)


def _ids(text):
    return [int(x) for x in str(text).split(",") if x and x != "0"]


def _pairs(text):
    return {int(k): int(v) for k, v in (part.split(":") for part in text.split(",") if part)}


def _buildings(bs, mid):
    return {int(k): v["building_id"] for k, v in bs._mission_buildings(mid).items()}


def _deck(skills):
    # 5046.30 链接清零和补给，35 为掉落。绝不在 L1 钱包重置临时卡牌。
    deck = {}
    skill = 690000
    seen = set()
    while skill and skill not in seen:
        seen.add(skill)
        row = skills[skill]
        for item, delta in _pairs(row[35]).items():
            deck[str(item)] = max(0, deck.get(str(item), 0) + delta)
        skill = int(row[30] or 0)
    return deck


def begin(mid, d):
    from . import battle_settle as bs
    b = bs._BATTLE
    b.pop(RUN, None)
    if mid not in MISSIONS:
        return
    run = b[RUN] = {"mid": mid, "id": str(b["battle_started_ns"]), "seed": b["seed"],
                    "failed": False, "used": [], "effects": [], "cooldown": {}}
    buildings = _buildings(bs, mid)
    if mid in CARDS:
        run["cards"] = _deck(_table(5046)) if 690000 in buildings.values() else {}
        # 11665 自带 690701，5067 通过 690701 的 5046 行同时给予 690001。
        roles = {str(sid): bid for sid, bid in buildings.items()
                 if bid in (690001, 690502, 690503, 690701)}
        run["roles"] = roles
        deployed = [str(sid) for sid in b.get("team_spots", {}).values() if str(sid) in roles]
        run["role"] = int(next(iter(deployed or sorted(roles)), 0))
        run["events"] = {}
    elif mid in MAZE:
        # 按支线续接上一关已完成的选择。三钥匙合流只继承已有的强化，不能凭钥匙创造词条。
        history = (d.get(BOOK) or {}).get("clears", {})
        previous = (11323, 11326, 11329) if mid == 11330 else (
            () if mid in (11321, 11324, 11327) else (mid - 1,))
        inherited = [sid for m in previous for sid in history.get(str(m), ())]
        run.update(selected=list(dict.fromkeys(inherited)), stage=1, kills=0, score=0,
                   started=state.now(), elapsed=0, events={}, options=[], source=0, drones={})
        run["role"] = next((sid for sid, bid in buildings.items() if bid in (595001, 596001)), 0)
        _environment(bs, run)
        _offer(bs, run, buildings)


def _environment(bs, run):
    # 5016.85 每个 | 段是一层。5173 模式 6 是触发技能 → 5162 战场词条。
    groups = bs._mission_row(run["mid"])["environment_transform_config"].split("|")
    run["stages"] = len(groups)
    whitelist = {int(k) for k in groups[run["stage"] - 1].split(";") if k}
    selected = set(run["selected"])
    run["traits"] = [r[0] for r in _table(5162).values()
                     if r[0] in whitelist and r[4].startswith("Rouge_")
                     and (condition := _table(5173).get(r[0])) and condition[1] == 6
                     and any(int(x) in selected for x in condition[2].split("||"))]
    run["fight_skills"] = [int(_table(5162)[i][5]) for i in run["traits"]]


def _allowed(expr, buffs):
    # 只求值 5045 中本组实际出现的 4 型 buff 条件，不执行表内任意表达式。
    def match(key):
        row = _table(5045).get(int(key))
        if not row or row[1] != 4:
            return False
        cond = re.fullmatch(r"(\d+)\*(==0|>0)", row[3])
        return bool(cond and ((int(cond[1]) in buffs) == (cond[2] == ">0")))
    return all(part.isdigit() for term in expr.split("||") for part in term.split("&&")) and any(
        all(match(k) for k in term.split("&&")) for term in expr.split("||"))


def _offer(bs, run, buildings, spot=0):
    # APPROX：开局、实际歼敌及首次进入补给格各生成一批，使用服务器种子，读档不重抽。
    mid = run["mid"]
    base = 597004 if mid == 11330 else 597001 + (mid - 11321) // 3
    node = buildings.get(spot)
    if node not in (base, base + 4, 598001):
        node = base
        spot = next((sid for sid, bid in buildings.items() if bid == node), 0)
    buffs = _table(5067)
    row = buffs.get(node)
    pool = buffs.get(row[15]) if row and row[15] else row
    skills = _table(5046)
    flags = set(run["selected"])
    if mid == 11330:
        flags.add(buildings.get(run.get("role")))
    choices = [sid for sid in _ids(pool[28]) if sid in skills and sid not in flags
               and _allowed(skills[sid][24], flags)] if pool and spot else []
    rng = random.Random("%s:%s:%s:%s" % (run["seed"], run["kills"], spot, len(run["used"])))
    run["source"] = spot
    run["options"] = rng.sample(choices, min(len(choices), 4))


def move(mid, spot):
    from . import battle_settle as bs
    if mid not in MAZE:
        return
    run = bs._BATTLE[RUN]
    buildings = _buildings(bs, mid)
    node = buildings.get(spot)
    if node in (*range(597001, 597009), 598001) and str(spot) not in run["events"]:
        run["events"][str(spot)] = node
        _offer(bs, run, buildings, spot)


def _advance(bs, run, spot):
    for flag in run.pop("drone_effects", []):
        if flag in run["effects"]:
            run["effects"].remove(flag)
    run["kills"] += 1
    run["stage"] = max(run["stage"], min(run["stages"], run["kills"] + 1))
    run["events"][str(spot)] = "cleared"
    _environment(bs, run)
    _offer(bs, run, _buildings(bs, run["mid"]), spot)


def score(mid, slots):
    from . import battle_settle as bs
    # APPROX：仅用已核验击破和服务端经过秒数，槽 0/14 作基础量，20..23 为时间档。
    run = bs._BATTLE.get(RUN)
    if not run or run["mid"] != mid:
        return 0
    run["elapsed"] = max(run["elapsed"], state.now() - run["started"])
    tier = min(3, run["elapsed"] // 60)
    bonus = bs._es_slot(slots, (21, 22, 20, 23)[tier])
    run["score"] = (run["kills"] * bs._es_slot(slots, 0) +
                    len(run["traits"]) * bs._es_slot(slots, 14) +
                    (bonus if run["kills"] >= run["stages"] else 0))
    return run["score"]


def outcome(mid):
    from . import battle_settle as bs
    b = bs._BATTLE
    run = b.get(RUN)
    if not run or run["mid"] != mid or run["failed"] or not b.get("started"):
        return False
    if bs._mission_lose_check(mid)[0]:
        return False
    rule = bs._win_type_row(bs._mission_row(mid)["win_type"])
    typ, args = rule["type"], rule["arguments"]
    if typ == 1305:
        return bs._battle_enemy_kills() > 0 and not any(
            _mi_int(r, "enemy_team_id") for r in bs._battle_spot_act())
    if typ == 1303:
        # 不允许用假占点代替击破指定敌队。迷笼多层图必须按层完成。
        target, count = map(int, args.split(":"))
        return (b["killed_enemy_teams"].count(target) >= count and
                (mid not in MAZE or run["kills"] >= run["stages"]))
    return bs._win_type_check(rule, mid=mid) is True


def settle(d, mid, win):
    from . import battle_settle as bs
    if mid not in MISSIONS:
        return True
    if not _valid(bs, d, mid) or (win and not outcome(mid)):
        return False
    run = bs._BATTLE[RUN]
    book = d.setdefault(BOOK, {})
    book.setdefault("settled", {})[str(mid)] = run["id"]
    if win and mid in MAZE:
        # 无人机仅本局可用，不让下一张图重新激活已用过的无人机。
        book.setdefault("clears", {})[str(mid)] = [sid for sid in run["selected"]
                                                   if not 593000 < sid < 593400]
    return True


def _parse(req):
    raw = req.get("active_mission_skills")
    if raw is not None:
        _check(isinstance(raw, dict) and len(raw) == 1)
        key, targets = next(iter(raw.items()))
        skill = _num(key)
    else:
        skill = _num(req.get("mission_skill_config_id", req.get("skill_id")))
        targets = req.get("target_spot_id", req.get("spot_id", []))
        if type(targets) in (int, str):
            targets = [targets]
    _check(isinstance(targets, list) and len(targets) <= 1)
    for key in ("skill_id", "mission_skill_config_id"):
        if key in req:
            _check(_num(req[key]) == skill)
    for key in ("count", "num", "use_count"):
        if key in req:
            _check(_num(req[key]) == 1)
    sources = [_num(req[k]) for k in ("building_spot_id", "myforce_spot_id", "person_spot")
               if k in req and req[k] not in (0, "0")]
    if not sources and "trigger_person_spot" in req:
        sources.append(_num(req["trigger_person_spot"]))
    _check(len(set(sources)) == 1)
    return skill, sources[0], _num(targets[0]) if targets else 0


def _perform(bs, d, req):
    b = bs._BATTLE
    mid = b["mission_id"]
    _check(b.get("started"))
    skill, src, dest = _parse(req)
    buildings = _buildings(bs, mid)
    spots = {_mi_int(r, "spot_id") for r in bs._battle_spot_act()}
    _check(src in spots and (not dest or dest in spots))
    if req.get("trigger_person_spot") not in (0, "0", None):
        _check(_num(req["trigger_person_spot"]) in spots)
    if "target_spot_id" in req and "active_mission_skills" in req:
        _check(str(req["target_spot_id"]) == str(dest))
    run = copy.deepcopy(b[RUN])
    cfg = _table(5046).get(skill)
    _check(cfg and _mi_int(b, "turn") >= run["cooldown"].get(str(skill), 0))
    if mid in CARDS:
        _card(bs, run, buildings, skill, src, dest, cfg)
    else:
        _check(mid in MAZE)
        _maze(bs, d, run, buildings, skill, src, dest, cfg)
    b[RUN] = run
    bs._refresh_type5_score(mid)
    bs._save_battle_state()
    result = {"ap": b["ap"], "spot_act_info": bs._guard_wire_rows(bs._battle_spot_act()),
              "fairy_effect": []}
    _expose(result, b)
    return result


def _maze(bs, d, run, buildings, skill, src, dest, cfg):
    bid = buildings.get(src)
    if skill in run["options"]:
        _check(src == run["source"] and (not dest or dest == src))
        run["options"] = []
        if bid == 598001:
            run["drones"][str(src)] = skill
    elif skill in (597021, 597022, 597023):
        _check(bid in (595001, 595002, 596001, 596002, 596003, 596004))
        _check(skill in _ids(_table(5067)[bid][28]) and skill not in run["selected"])
        _check(not dest or dest == src)
        _check(all(_item_num(d, item) >= qty for item, qty in _pairs(cfg[34]).items()))
        _check(_allowed(cfg[24], set(run["selected"])))
    elif 595101 <= skill <= 596114:
        _check(bid in (595001, 595002, 596001, 596002, 596003, 596004))
        _check(skill in _ids(_table(5067)[bid][28]) and skill not in run["used"])
        _check(buildings.get(dest) == bid + 10 * run["stage"] and run["stage"] < run["stages"])
        _check(skill // 10 % 10 == run["stage"] - 1)
        run["role"] = src
        run["events"][str(dest)] = skill
        run["stage"] += 1
        run["used"].append(skill)
        _environment(bs, run)
        return
    elif skill in (599010, 599111, 599112):
        _check(bid == {599010: 599001, 599111: 599101, 599112: 599102}[skill])
        _check(dest and dest != src and str(src) not in run["events"])
        run["events"][str(src)] = dest
        run["used"].append(skill)
        return
    else:
        # 598001 对应的一次性无人机，先选支援，再使用其 5067.28 指定的动作。
        drone = run["drones"].get(str(src))
        _check(bid == 598001 and drone and skill in _ids(_table(5067)[drone][28]))
        _check(skill not in run["used"] and (not dest or dest == src))
        del run["drones"][str(src)]
        run["effects"].remove(drone)
        run.setdefault("drone_effects", []).extend(_pairs(cfg[28]))
    run["selected"].append(skill)
    run["used"].append(skill)
    run["effects"].extend(_pairs(cfg[28]))
    for child in _ids(cfg[30]):
        run["effects"].extend(_pairs(_table(5046)[child][28]))
    _environment(bs, run)


def _card(bs, run, buildings, skill, src, dest, cfg):
    bid = buildings.get(src)
    if skill == 690000:
        _check(bid == skill and not dest)
        return  # 初始化重放只读已有牌池
    if skill == 690001:
        _check(str(src) in run["roles"] and not dest and not run["used"])
        run["role"] = src
        return
    mid = run["mid"]
    enemies = {_mi_int(r, "spot_id") for r in bs._battle_spot_act() if _mi_int(r, "enemy_team_id")}
    turn = bs._battle_turn()
    events = run["events"]
    _check(skill not in run["used"] or skill in (690311, 690601, 690812, 690813))
    if skill in _ids(_table(5067)[690001][28]):
        _check(src == run["role"] and str(src) in run["roles"])
        if skill == 690012:
            _check(dest and dest != src and dest not in enemies)
            _check(not any(_mi_int(r, "spot_id") == dest and _mi_int(r, "team_id")
                           for r in bs._battle_spot_act()))
        elif skill == 690022:
            _check(dest in enemies)
        else:
            _check(not dest or dest == src)
        cost = _pairs(cfg[34])
        _check(cost and all(0 < qty <= run["cards"].get(str(k), 0) for k, qty in cost.items()))
        for k, qty in cost.items():
            run["cards"][str(k)] -= qty
    elif skill == 690311:
        _check(mid in (11661, 11662) and bid == 690301 and not dest and str(src) not in events)
        events[str(src)] = skill
    elif skill in (690512, 690513):
        _check(mid in (11663, 11664) and bid == skill - 10 and buildings.get(dest) == (690503 if bid == 690502 else 690502))
        _check(skill in _ids(_table(5067)[bid][28]))
    elif skill in (690504, 690804):
        _check(bid == skill and not dest)
    elif skill in (690514, 690814):
        _check(bid == skill - 10 and bid in run["used"] and dest in enemies)
    elif skill == 690601:
        _check(mid == 11664 and bid == 690601 and buildings.get(dest) == 690602 and str(dest) not in events)
        events[str(dest)] = skill
    elif skill in (690711, 690721, 690731):
        level = events.get("split", 0)
        _check(mid == 11665 and bid == 690701 and skill == 690711 + level * 10 and dest and dest != src)
        events["split"] = level + 1
    elif skill == 690812:
        _check(mid in (11666, 11667) and bid == 690802 and buildings.get(dest) == 690803)
        _check("link" not in events and str(dest) not in events)
        events["link"] = dest
    elif skill == 690813:
        _check(bid == 690803 and events.get("link") == src and not dest)
        events[str(src)] = skill
        del events["link"]
    else:
        raise _Invalid  # 禁止客户端自行发送清零、补牌、从属和被动技能
    run["used"].append(skill)
    run["cooldown"][str(skill)] = turn + 1
    run["effects"].extend(_pairs(cfg[28]))
    if cfg[21] != "0":
        run["effects"].append(int(cfg[21]))
    if cfg[32]:
        run["effects"].append(int(cfg[32]))
    if cfg[26]:
        run["effects"].extend(_pairs(cfg[26]))
