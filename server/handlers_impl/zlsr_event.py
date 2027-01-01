"""雪浪映花颜 (-57)。日程按当局结算推进，不能从历史胜场重建。"""
from functools import wraps

import event_control
import state
from . import battle
from .common import (_grant_package, _item_chunks, _item_num, _mi_int, _prize_all_row,
                     _prize_package, _stc_zip_rows, handler)

CAMPAIGN = "c_-57"
MISSIONS = range(11261, 11314)
TRAINING = range(11262, 11267)
SCHEDULE = range(11270, 11283)
SHOWS = (11267, 11268, 11269)
KEYS = "mission_key_with_user_info"
ITEMS = "item_with_user_info"
DAY = "1126200"
ROUND = (DAY, "1126700", "1126800", "1126900")
STATS = range(9021, 9026)
ERROR = {"__raw_text__": "error:202|活动未开启或进度不符。"}
# Campion-57 MissionAvgShow，每项归属固定。客户端发送本关已读列表，可能晚到。
_AVG = {
    11262: "C1-1 X1-2 Y2-1 C2-2 Y3-1 3-Point1 C4-1 Y4-2 A5-1 D5-2 C6-1 L7-1",
    11263: "A1-1 W1-2 X2-1 L2-2 L3-1 A4-1 L4-2 L5-1 W5-2 A6-1 6-Point1 A7-1",
    11264: "D1-1 L1-2 D2-1 Y2-2 D3-1 Y4-1 D4-2 D5-1 C5-2 D6-1 6-Point2 Y7-1",
    11265: "W1-1 A1-2 C2-1 W2-2 W3-1 A4-2 W5-1 X5-2 W6-1 D7-1",
    11266: "X1-1 D1-2 L2-1 X2-2 X3-1 3-Point2 X4-2 X5-1 L5-2 X6-1 W7-1",
}
# MissionPersonUI 的三段任务顺序与角色顺序不同。
_PERSON = ((11293, 11300, 11307, 9021), (11299, 11303, 11310, 9024),
           (11295, 11305, 11312, 9022), (11294, 11301, 11308, 9021),
           (11298, 11306, 11313, 9025), (11296, 11302, 11309, 9022),
           (11297, 11304, 11311, 9023))


def opened():
    return CAMPAIGN in event_control.open_campaigns()


def _int(value):
    if type(value) is int:
        return value
    if isinstance(value, str) and value.isascii() and value.isdecimal() and len(value) <= 9:
        return int(value)
    return None


def _ending(d):
    """3010/OPSPanelController.CheckAllMissionIdSpotShow，逗号 OR、& AND，取首个命中。"""
    a, b, c, v, i = (_item_num(d, k) for k in STATS)
    if min(a, b, i) >= 100:
        return 11285
    for mid, val in ((11290, c), (11291, v), (11292, i)):
        if val >= 100 and a == b == 0 and c + v + i == val:
            return mid
    if min(a, b) >= 100:
        return 11284
    if max(a, b) >= 50:
        for mid, val in ((11288, i), (11289, c), (11287, v)):
            if val >= 50:
                return mid
    return 11283 if min(a, b) >= 50 else 11286


def available(d, mid):
    keys = d.get(KEYS) or {}
    n = _mi_int(keys, DAY)
    free = n > 25 and _mi_int(keys, "1128301") > 0
    if mid == 11261:
        return free or (0 <= n < 26 and n % 2 == 0)
    if not _mi_int(keys, "1126100"):
        return False
    if mid in TRAINING:
        return free or (0 <= n < 26 and n % 2 == 0)
    if mid in SCHEDULE:
        need = {11275: "1126700", 11279: "1126800"}.get(mid)
        return (free or n == (mid - 11270) * 2 + 1) and (not need or _mi_int(keys, need) > 0)
    if mid in (11267, 11268):
        return free or n == (11 if mid == 11267 else 19)
    if mid == 11269:
        return n > 25
    if 11283 <= mid <= 11292:
        return (n > 25 and _mi_int(keys, "1126900") > 0
                and (mid == _ending(d) or (free and _mi_int(keys, str(mid * 100)) > 0)))
    for first, second, last, item in _PERSON:
        if mid == first:
            return n > 9 and _item_num(d, item) >= 50
        if mid == second:
            return n > 21 and _item_num(d, item) >= 100
        if mid == last:
            return all(_mi_int(keys, k) > 0 for k in ("1128301", str(first * 100), str(second * 100)))
    return False


def entry(fn, starting=False):
    @wraps(fn)
    def checked(uid, req):
        from . import battle_settle as bs
        mid = _mi_int(req, "mission_id") if isinstance(req, dict) else 0
        if mid not in MISSIONS:
            return fn(uid, req)
        with state._lock, event_control._lock:
            if not opened() or _int(req.get("mission_id")) != mid or req.get("daily_param"):
                return ERROR
            # 506 SpecialMissionInfoController 在开始回包直接读胜利对象。9 类剧情无地图。
            story = starting and bs._mission_special_type(mid) == 9
            if story and not battle._BATTLE.get("mission_id") and not battle._BATTLE.get("deploy_mission_id"):
                cached = bs._cached_mission_result(mid, uid)
                if cached and cached[0] == "win":
                    return {"mission_id": mid, "result": True, **bs.mission_account(uid, req)}
            # battleFinish 后原生可能先补取部署配置，再用 abortMission 取胜利对象。
            if not available(state.load(), mid) and (starting or not bs._cached_mission_result(mid, uid)):
                return ERROR
            result = fn(uid, req)
            if story and result.get("result"):
                result.update(bs.mission_account(uid, {"mission_id": mid}))
            return result
    return checked


def start(fn):
    return entry(fn, starting=True)


def action(fn, replay=False, deployment=False):
    """关闭时先于通用的补给、经验、出击记录、战斗缓存写入返回。"""
    @wraps(fn)
    def checked(uid, req):
        from . import battle_settle as bs
        b = battle._BATTLE
        active = b.get("mission_id")
        req_d = req if isinstance(req, dict) else {}
        mid = _mi_int(req_d, "mission_id") or active
        deploy = b.get("deploy_mission_id")
        if not mid:
            cached = (b.get("last_result") or {}).get("mission_id")
            mid = (cached if replay else None) or deploy or (cached if not deployment else None)
        if mid not in MISSIONS and active not in MISSIONS:
            return fn(uid, req)
        with state._lock, event_control._lock:
            active = b.get("mission_id")
            if not isinstance(req, dict):
                return ERROR
            if not opened() or ("mission_id" in req and _int(req["mission_id"]) != mid):
                return ERROR
            if active:
                stamp = b.get("battle_started_ns")
                if (active != mid or str(uid) != b.get("uid") or not stamp
                        or str(req.get("battle_started_ns", stamp)) != str(stamp)
                        or (state.load().get("gf_zlsr") or {}).get("last_run") == stamp):
                    return ERROR
                if mid in SHOWS:
                    req = {k: v for k, v in req.items() if k not in ("turn", "win_type_ids")}
            elif deployment and mid == deploy:
                if not available(state.load(), mid):
                    return ERROR
            elif not replay or not bs._cached_mission_result(mid, uid):
                return ERROR
            return fn(uid, req)
    return checked


def deployment(fn):
    return action(fn, deployment=True)


def replay(fn):
    return action(fn, replay=True)


def credit(d, mid):
    """和胜场、奖包同一 L1 事务。进程在清战局前中断也不再发第二次。"""
    b = battle._BATTLE
    stamp = b.get("battle_started_ns")
    if (not opened() or b.get("mission_id") != mid or not stamp
            or (d.get("gf_zlsr") or {}).get("last_run") == stamp or not available(d, mid)):
        return False
    d.setdefault("gf_zlsr", {})["last_run"] = stamp
    return True


def drop_count(saved, key):
    # 5016 c52 两段是替代结果，同一局只加一次。自由选择不再改变时间轴。
    return min(26, _mi_int(saved, DAY) + 1) if key == DAY else 1


def project(d, opened_campaigns):
    """仅作用于响应副本。关闭活动时隐藏进度，保留磁盘上的原值。"""
    d.pop("gf_zlsr", None)
    if CAMPAIGN in opened_campaigns:
        return
    if _mi_int(d.get("mission_act_info"), "mission_id") in MISSIONS:
        d["mission_act_info"] = None
    keys = d.get(KEYS)
    if isinstance(keys, dict):
        for key in [str(mid * 100) for mid in MISSIONS] + ["1128301", "1128302"]:
            keys.pop(key, None)
    items = d.get(ITEMS)
    if isinstance(items, list):
        items[:] = [r for r in items if not 9020 <= _mi_int(r, "item_id") <= 9025]
    got = d.get("event_score_prize_got")
    if isinstance(got, dict):
        d["event_score_prize_got"] = {k: v for k, v in got.items() if not k.startswith("-57:")}


def sync_rows(d, mid):
    """只下发本关影响的绝对值，补投和重放也不会二次累加。"""
    from . import battle_settle as bs
    keys = d.get(KEYS) or {}
    result = [{"key_id": int(k), "number": _mi_int(keys, k)}
              for k in bs._event_graph()[4][mid][0]]
    if mid in TRAINING:
        result.extend({"item_id": k, "number": _item_num(d, k)} for k in range(9020, 9026))
    return result


def draw():
    if not opened():
        return {}
    return {"mission_avg": (state.load().get("gf_zlsr") or {}).get("mission_avg", {})}


@handler("Mission/avg")
def mission_avg(uid, req):
    if not isinstance(req, dict):
        return ERROR
    mid, raw = _int(req.get("mission_id")), req.get("avg")
    if mid not in _AVG or not isinstance(raw, str) or not raw or len(raw) > 256:
        return ERROR
    codes = raw.split(",")
    if not set(codes) <= {"-57-" + s for s in _AVG[mid].split()}:
        return ERROR
    with state._lock, event_control._lock:
        if not opened():
            return ERROR
        d = state.load()
        records = d.setdefault("gf_zlsr", {}).setdefault("mission_avg", {})
        old = records.get(str(mid), {}).get("avg", "")
        merged = ",".join(dict.fromkeys((old.split(",") if old else []) + codes))
        if merged != old:
            records[str(mid)] = {"avg": merged}
            state.save(d, "Mission/avg mid=%d" % mid)
    return {}


@handler("Mission/weakResetCampaign")
def weak_reset(uid, req):
    from . import battle_settle as bs, event_routes
    if (not isinstance(req, dict) or type(req.get("campaign")) not in (str, int)
            or req["campaign"] not in (-57, "-57") or req.keys() & {"mission_id", "mission_group_id"}):
        return ERROR
    with state._lock, event_control._lock:
        if not opened():
            return ERROR
        d = state.load()
        keys = d.get(KEYS) or {}
        # 3010 OPSPanelController：父面板需序章，ShowRestBtn 认历史主结局胜场，排除 11269。
        if (not event_routes.reset_owner(d, uid, req, MISSIONS) or _mi_int(keys, "1126100") <= 0
                or not any(isinstance(r, dict) and 11283 <= _mi_int(r, "mission_id") <= 11292
                           and _mi_int(r, "win_counter") > 0 for r in d.get("mission_with_user_info") or [])):
            return ERROR
        changed = False
        for k in ROUND:
            if k in keys:
                changed |= keys[k] != "0"
                keys[k] = "0"
        items = {str(i): {"item_id": i, "number": 0} for i in STATS}
        for row in d.get(ITEMS) or []:
            iid = _mi_int(row, "item_id")
            if iid in STATS:
                changed |= row.get("number") != "0"
                row["number"] = "0"
            if iid > 0:
                items[str(iid)] = {"item_id": iid, "number": _mi_int(row, "number")}
        book = d.setdefault("gf_zlsr", {})
        if changed or not book.get("epoch") or "battle_started_ns" in req:
            book["epoch"] = book.get("epoch", 0) + 1
            battle._commit_reset(d, MISSIONS, MISSIONS.start, bs._LAST_MISSION_RESULT,
                                 "Mission/weakResetCampaign -57")
        return {"user_all_mission_key": {k: _mi_int(keys, k) for k in keys},
                "user_all_item": items}


def rank(d, req):
    if _int((req or {}).get("type")) == 1001 and opened():
        return {"zls_support_total": _item_num(d, 9020)}
    return {}


def _run():
    # 已在旧版开战的地图也可能通过战斗快照恢复。
    return battle._BATTLE.setdefault("zlsr", {"skills": {}, "rescues": []})


def begin(mid):
    battle._BATTLE.pop("zlsr", None)
    if mid in TRAINING:
        _run()


def mini_finish(fn):
    @wraps(fn)
    def checked(uid, req):
        # 三训练的唯一目标。Lua 未达 S 时也会发 BattleFinish。
        b = battle._BATTLE
        if b.get("mission_id") in (11262, 11263, 11264):
            sid = _int(req.get("spot_id"))
            flag = req.get("if_enemy_die")
            if (type(flag) not in (int, bool) or flag not in (0, 1)
                    or not any(r.get("spot_id") == sid and r.get("enemy_team_id") == 575001
                               for r in battle._battle_spot_act())):
                return ERROR
            _run()["low_finish"] = not flag
        return fn(uid, req)
    return checked


def low_finish(mid):
    return mid == battle._BATTLE.get("mission_id") and (battle._BATTLE.get("zlsr") or {}).get("low_finish")


def quit_training(mid):
    """已开战但未达成通关条件。退出按基础档消耗半天，不记首胜、邮件或通关经验。"""
    from . import battle_settle as bs
    d = state.load()
    if not credit(d, mid):
        return ERROR
    keys = d.setdefault(KEYS, {})
    keys[DAY] = str(drop_count(keys, DAY))
    ctx = bs._battle_ctx(mid, "training_exit")
    ctx["type5_score"] = final_score(mid, 0)
    grant(d, mid, ctx["type5_score"])
    payload = bs._mission_payload(mid, "win", ctx, rank=1)
    payload["gf_zlsr_after"] = sync_rows(d, mid)
    state.save(d, "Mission/abortMission training mid=%d" % mid)
    bs._remember_mission_result(mid, "win", payload)
    bs._finish_battle(mid)
    return payload


def perform(mid, uid, req):
    """506 RequestBuildControl 的主技能是首键。只认当前建筑 5015 c20 的主动技。"""
    from . import battle_settle as bs
    skills = req.get("active_mission_skills")
    sid = _int(req.get("building_spot_id"))
    site = battle._mission_buildings(mid).get(str(sid))
    if not battle._BATTLE.get("started") or not site or not isinstance(skills, dict) or not skills:
        return ERROR
    key = next(iter(skills))
    targets = skills[key]
    allowed = next((r[20] for r in _stc_zip_rows(5015) if r[0] == site["building_id"]), "")
    if (str(key) not in allowed.split(",") or not _int(key) or not isinstance(targets, list)
            or not all(type(t) is int and t >= 0 for t in targets)):
        return ERROR
    result = battle.mission_other_skill_perform(uid, req)
    if mid in (11265, 11266):
        # 每座设施只计一次。被动链、死亡技、附加选择和重发不能另计。
        _run()["skills"][str(sid)] = int(key)
        result["type5_score"] = bs._refresh_type5_score(mid)
        battle._save_battle_state()
    return result


def rescue(mid, spot):
    from . import battle_settle as bs
    if mid == 11265 and spot in battle._map_hostages(mid):
        saved = _run()["rescues"]
        if spot not in saved:
            saved.append(spot)
            bs._refresh_type5_score(mid)


def score(mid, slots):
    """5016 c80 规则 0。Lua 判 S 后消灭敌队，不上传 playerScore。
    设施和救援到得分事件的映射为单机近似，分值取本关表；不采信请求中的任意分数。
    """
    from . import battle_settle as bs
    b = battle._BATTLE
    if not opened() or b.get("mission_id") != mid:
        return 0
    run = b.get("zlsr") or {}
    hits = list(run.get("skills", {}).values())
    killed = b.get("killed_enemy_teams") or []
    if mid == 11265:
        weights = dict(bs._es_table(slots, 18))
        value = (hits.count(570501) * weights[570501]
                 + len(run.get("rescues", [])) * weights[570502]
                 + (weights[570505] if 570505 in killed else 0))
        return max(0, value + max(0, bs._battle_turn() - 1) * bs._es_slot(slots, 11))
    weights = dict(bs._es_table(slots, 15))
    if mid == 11266:
        return ((hits.count(570607) + hits.count(570608)) * weights[570612]
                + hits.count(570610) * weights[570613])
    return weights[575002 if 575001 in killed else 575003]


def final_score(mid, value):
    # 普通通关至少拿基础档。局内分数从实际事件计算，不凭空发高级包。
    from . import battle_settle as bs
    base = bs._mission_row(mid)["score_prize"].split("|")[1].split(":")[0]
    return max(int(base), value or 0)


def grant(d, mid, final_score):
    """3-0 只发本局最高档，普通 +10、S +25。下一局可以再次训练。"""
    from . import battle_settle as bs
    if not opened():
        return []
    raw = (bs._mission_row(mid) or {}).get("score_prize", "")
    tiers = [tuple(map(int, pair.split(":"))) for pair in raw.split("|", 1)[1].split(",")]
    pid = max((tier for tier in tiers if final_score >= tier[0]), default=(0, 0))[1]
    if not pid or not _prize_all_row(pid):
        return []
    got = d.setdefault("event_score_prize_got", {})
    key = "-57:%d:%d" % (mid, pid)
    stamp = battle._BATTLE.get("battle_started_ns") or 1
    if got.get(key) == stamp:
        return []
    pkg = _prize_package(pid)
    # 达到 MAX 后应援仍可获得，旧档超出上限的存量不倒扣。
    amounts = []
    for iid, count in _item_chunks(pkg["item_ids"]):
        if iid in STATS:
            count = min(count, max(0, 100 - _item_num(d, iid)))
        if count:
            amounts.append("%d-%d" % (iid, count))
    pkg["item_ids"] = ",".join(amounts)
    _grant_package(d, pkg)
    got[key] = stamp
    return [pkg]
