"""联动与特色小游戏。临时状态随战局保存，胜场、钥匙和奖励走原整关事务。"""
from functools import wraps
import re

import event_control
import state

from . import battle, common
from .common import _mi_int, _stc_zip_rows

DJ = range(10094, 10099)
ISOMER = (10247, 10275)
NIGHT = (10337, 10362)
ASSEMBLY, RANGE, ROOF, STREET, GIFTS = 10497, 10498, 10545, 10613, 10996
ECHO = range(10628, 10632)
KITCHEN = (10788, 10790, 10792, 10797, 10844)
SAROS = (11236, 11240)
# 目录组与 5016.campaign 不完全相同（荣耀日后半为 -20）。
GROUP = {mid: "c_-%s" % group for group, missions in (
    (19, DJ), (31, ISOMER), (33, NIGHT), (38, (ASSEMBLY, RANGE)),
    (41, (ROOF,)), (43, (STREET, *ECHO)), (46, KITCHEN), (49, (GIFTS,)),
    (56, SAROS), (48, (10846,)), (52, (11115,)), (44, (10673,)),
    (51, (11047, 11054, 11055, 11056))) for mid in missions}
ERROR = {"__raw_text__": "error:202|小游戏未开放、战局不匹配或条件未满足。"}
REPLAY = ("accountMission", "abortMission", "startTurn")
BUILD = ("buildingSkillPerform", "buildingSkillPerformOnDeath")


def _number(value):
    text = str(value)
    return int(text) if text.isdecimal() and len(text) <= 9 else -1


def va11(raw):
    """va11config 的客人场次，调酒回看不再发币。"""
    match = re.fullmatch(r"item_change:([1-8])", raw.strip())
    if not match:
        return ERROR
    step = int(match[1])
    with state._lock, event_control._lock:
        if event_control.load_state()["campaigns"].get("c_-32") != "limited":
            return ERROR
        d = state.load()
        if not any(isinstance(r, dict) and _number(r.get("mission_id")) == 10276 + step
                   and _number(r.get("win_counter")) >= (2 if step == 8 else 1)
                   for r in d.get("mission_with_user_info") or []):
            return ERROR
        claimed = d.setdefault("va11_reward_steps", [])
        if step not in claimed and str(step) not in claimed:
            state.add_item(d, 8002, 100)
            claimed.append(step)
            state.save(d, "Index/tips VA-11 调酒 step=%d" % step)
    return {"__raw_text__": "1"}


def mission_handler(name):
    """复用原注册器。只在战场入口检查本组关卡，含不带 mission_id 的回合与技能。"""
    register = common.handler(name)
    if not name.startswith("Mission/"):
        return register
    action = name.split("/")[1]
    opening = action in ("startMission", "combinationInfo")

    def decorate(fn):
        @wraps(fn)
        def checked(uid, req):
            from . import battle_settle as bs
            current = battle._BATTLE
            active = _mi_int(current, "mission_id")
            # 必须覆盖通用 handler 的 int() 可接受形式，避免空格或浮点数走到旧结算。
            raw = req.get("mission_id") if isinstance(req, dict) else None
            try:
                requested = int(raw or 0)
            except (TypeError, ValueError, OverflowError):
                requested = 0
            deploy = _mi_int(current, "deploy_mission_id") if not active else 0
            if opening and not requested and active in GROUP:
                return ERROR
            mid = requested if opening else active or requested or deploy
            if not mid and not opening and action in (*REPLAY, "battleFinish"):
                mid = _mi_int(current.get("last_result") or bs._LAST_MISSION_RESULT, "mission_id")
            if mid not in GROUP:
                if not opening and requested in GROUP:
                    return ERROR
                if action in BUILD and _reserved(req):
                    return ERROR
                return fn(uid, req)
            # 与客户端重复提交和管理器关闭串行化，拒单在任何写盘、清场前返回。
            with state._lock, event_control._lock:
                if (bs._event_graph()[0].get(mid) != GROUP[mid] or bs._event_closed(mid)
                        or not isinstance(req, dict)):
                    return ERROR
                if "mission_id" in req and _number(raw) != mid:
                    return ERROR
                if opening or (deploy == mid and action in ("allyMysideSet", "reinforceAllyTeam")):
                    return fn(uid, req)
                if current.get("mission_id") != mid:
                    if (action not in REPLAY or current.get("mission_id")
                            or not bs._cached_mission_result(mid, uid)):
                        return ERROR
                elif current.get("uid") != str(uid) or "mini" not in current:
                    return ERROR
                elif ("battle_started_ns" in req
                      and str(req["battle_started_ns"]) != str(current["battle_started_ns"])):
                    return ERROR
                return fn(uid, req)

        @wraps(checked)
        def guarded(uid, req):
            try:
                return checked(uid, req)
            except battle._HealthError as exc:
                return {"__raw_text__": "error:202|%s。" % exc}
        return register(guarded)
    return decorate


def _control(req):
    """506 主技能取对象首键。兼容既有活动入口的单技能格式，坏数组不降级。"""
    if not isinstance(req, dict):
        return -1, -1
    sid = _number(req.get("building_spot_id", req.get("spot_id") or req.get("source_spot_id")))
    if "active_mission_skills" not in req:
        return sid, _number(req.get("skill_id") or req.get("mission_skill_id"))
    skills = req["active_mission_skills"]
    if not isinstance(skills, dict) or not skills:
        return sid, -1
    key = next(iter(skills))
    if not isinstance(skills[key], list) or not all(type(n) is int and n >= 0 for n in skills[key]):
        return sid, -1
    return sid, _number(key)


def _reserved(req):
    """专属控制台不能跨图借用。礼物和沙罗技能在其它图复用，只按本图点位识别。"""
    sid, skill = _control(req)
    if skill in _SELECT or skill in _RECIPES or 381401 <= skill <= 381422:
        return True
    buildings = battle._map_buildings_all()
    return any(str(sid) in buildings.get(str(mid), {}) for mid in (ASSEMBLY, RANGE, STREET, GIFTS, *SAROS))


def combination(mid, comb):
    # 初始回合已满足 58000502。厨房的 win_spot 也不能合成普通指挥部条件。
    if mid in (RANGE, *ISOMER, *KITCHEN):
        comb.update(useWinType=False, win_type="")


def begin(mid):
    current = battle._BATTLE
    current.pop("mini", None)
    if mid not in GROUP:
        return
    # Echo 无点，控制台选人前无梯队。只由成功的 startMission 创建本局。
    current.update(started=True, mini={})
    if mid in (ROOF, *SAROS, *KITCHEN, *ISOMER, *DJ):
        # 公共挂载会把所有友军点刷成蓝色。5061 的中立/敌对实例保留 5002 原归属。
        owners = {s[0]: s[1] for s in battle._map_spots(mid)}
        for ally in current["ally_instances"]:
            cfg = battle._ally_team_cfg(ally["ally_team_id"]) or {}
            if cfg.get("initial_type") != 1 and ally["spot_id"] in owners:
                _row(ally["spot_id"])["belong"] = owners[ally["spot_id"]]


def waiting():
    # 一回合的射击场和天台在选择难度前还没有可结算的对局。
    current = battle._BATTLE
    mid = current.get("mission_id")
    return mid == ROOF or (mid == RANGE and not current.get("mini", {}).get("choice"))


def _row(sid):
    return next((r for r in battle._battle_spot_act() if r["spot_id"] == sid), None)


def night_ally(mid):
    if mid not in NIGHT:
        return []
    return [dict(ally_instance_id=a["ally_instance_id"], ally_team_id=a["ally_team_id"],
                 from_spot_id=a["spot_id"], to_spot_id=a["spot_id"])
            for a in battle._BATTLE["ally_instances"]]


def _spawn_enemy(sid, enemy, health=None):
    row = _row(sid)
    if row.get("enemy_team_id") == enemy and row.get("enemy_instance_id") == sid:
        return
    if health is None:
        health = battle._initial_health(enemy)
    row.update(enemy_team_id=enemy, enemy_instance_id=sid, **health,
               enemy_ai=0, enemy_ai_para="", belong=2)
    battle._battle_belong()[sid] = 2


def _spawn_ally(sid, team, *, index=None):
    current = battle._BATTLE
    if any(a.get("ally_instance_id") == sid and a.get("ally_team_id") == team
           for a in current["ally_instances"]):
        return
    allies, instances = battle._build_ally_state([dict(spot_id=sid, ally_team_id=team)], index=index)
    current["mission_ally_spots"].extend(allies)
    current["ally_instances"].extend(instances)
    battle._attach_ally_spot_rows(current["spot_act_info"])
    battle._battle_belong()[sid] = 1


# 5045 381400001..5，5046 381429..38 → 381423..27 → 381468。首箱给三件。
_RECIPES = {
    381434: (range(381423, 381426), 381404),
    381435: (range(381402, 381406), 381401),
    381436: (range(381406, 381411), 381403),
    381437: (range(381411, 381417), 381405),
    381438: (range(381417, 381423), 381402),
}
# 5046 c30/c32、5061、5035、5073。APPROX：派生点位沿 5002 相邻的成对轨道。
_SELECT = {
    381501: (91843, 381501, 91844, 381503),
    381502: (91843, 381502, 91844, 381504),
    6430019: (62464, 6430001, 62467, 6431101),
    6430020: (62465, 6430002, 62466, 6431201),
}


def _assemble(run, skill):
    if 381401 <= skill <= 381422:
        parts = set(run.get("parts", ()))
        parts.update(range(381423, 381426) if skill == 381401 else [skill])
        run["parts"] = sorted(parts)
        return True
    needed, team = _RECIPES[skill]
    if not set(needed) <= set(run.get("parts", ())) or not _row(91825):
        return False
    _spawn_ally(91825, team)
    run.update(choice=skill, parts=sorted(set(run["parts"]) - set(needed)), buff=381468)
    return True


def _gift(sid, building):
    mark = 9490102 if building == 490401 else 9490401
    battle._BATTLE["mini"].setdefault("gifts", {})[str(sid)] = mark


def moved(mid, sid):
    if mid == GIFTS:
        building = battle._mission_buildings(mid).get(str(sid))
        if building and building["building_id"] == 490402:
            _gift(sid, 490402)


def perform(uid, req):
    """只按本图 5015 的点位白名单执行。"""
    current = battle._BATTLE
    mid, run = current["mission_id"], current["mini"]
    sid, skill = _control(req)
    building = battle._mission_buildings(mid).get(str(sid))
    if not building or skill <= 0:
        return ERROR
    bid = building["building_id"]
    if "building_id" in req and _number(req["building_id"]) != bid:
        return ERROR
    allowed = next((r[20] for r in _stc_zip_rows(5015) if r[0] == bid), "")
    if bid == 490402 and mid == GIFTS:
        allowed = "9490401"  # 被动列 c21
    if str(skill) not in allowed.split(","):
        return ERROR
    if "choice" in run:
        if run["choice"] != skill:
            return ERROR
    elif mid == ASSEMBLY:
        if not _assemble(run, skill):
            return ERROR
    elif mid in (RANGE, STREET):
        if skill not in _SELECT:
            return ERROR
        ally_sid, team, enemy_sid, enemy = _SELECT[skill]
        if not _row(ally_sid) or not _row(enemy_sid):
            return ERROR
        index = battle._boss_index()
        health = battle._initial_health(enemy, index)
        _spawn_ally(ally_sid, team, index=index)
        _spawn_enemy(enemy_sid, enemy, health)
        run.update(choice=skill, enemy=enemy)
    elif mid == GIFTS:
        _gift(sid, bid)
    elif mid in SAROS:
        run.setdefault("buildings", {})[str(sid)] = skill
    else:
        return ERROR
    current["enemy_turn_cache"] = None
    battle._persist_battle()
    resp = battle.mission_other_skill_perform(uid, req)
    resp.update(ally_instance_info=battle._ally_instance_rows(),
                enemy_instance_info=battle._enemy_instance_map(mid))
    return resp


def ally_info(rows):
    current = battle._BATTLE
    run = current.get("mini")
    if run is not None:
        for a in rows.values():
            if run.get("buff") and a["ally_instance_id"] == 91825:
                a["mission_buff"] = [run["buff"]]
    return rows


def _remove_ally(ally):
    current = battle._BATTLE
    iid = ally["ally_instance_id"]
    for field in ("ally_instances", "mission_ally_spots"):
        current[field][:] = [a for a in current[field] if a["ally_instance_id"] != iid]
    ids = _row(ally["spot_id"])["ally_instance_ids"]
    if iid in ids:
        ids.remove(iid)


def switch_side(mid):
    """5061 的 3:11468-2 / 12504-2。APPROX：在首次阵营行动把机车战移到交点。"""
    if mid not in ISOMER:
        return
    current = battle._BATTLE
    run = current["mini"]
    if "enemy" in run:
        return
    friend, boss, sid = (2260, 2261, 11468) if mid == 10247 else (318202, 318201, 12504)
    target = next((a for a in current["ally_instances"] if a["ally_team_id"] == boss), None)
    cfg = battle._ally_team_cfg(boss)
    if target and cfg and _row(sid) and cfg["enemy_team_id"]:
        # 同一角色换阵营，延续独立的 B / P，不重新生成满血。
        enemy = int(target.get("ally_enemy") or cfg["enemy_team_id"])
        p = battle._percent(target, "ally_enemy_hp_percent")
        health = dict(boss_hp=int(target.get("ally_boss_hp") or 0), enemy_hp_percent=p, hp_percent=p)
        _remove_ally(target)
        run.update(friendly=friend, enemy=enemy)
        for unit in current["ally_instances"] + current["mission_ally_spots"]:
            if unit["ally_team_id"] == friend:
                unit["current_type"] = 1
        _spawn_enemy(sid, enemy, health)
        current["enemy_turn_cache"] = None
        battle._persist_battle()


def ally_move(mid):
    """荣耀日击破 Fail 后触发友军换边，送至相邻的音游敌队。失败可原点重试。"""
    from . import battle_settle as bs
    current = battle._BATTLE
    run = current["mini"]
    moves = []
    if mid in ISOMER:
        switch_side(mid)
    elif run.get("friendly") == mid and not run.get("contact"):
        ally = next((a for a in current["ally_instances"] if a["ally_team_id"] == mid), None)
        target = next((r for r in battle._battle_spot_act()
                       if r["enemy_team_id"] == 1231501 + mid - 10094), None)
        if ally and target:
            iid, frm, to = ally["ally_instance_id"], ally["spot_id"], target["spot_id"]
            if to in battle._map_spot_routes(mid).get(frm, ()):
                bs._move_ally_spot_row(iid, frm, to)
                for a in current["mission_ally_spots"] + current["ally_instances"]:
                    if a["ally_instance_id"] == iid:
                        a["spot_id"] = to
                moves.append(dict(ally_instance_id=iid, from_spot_id=frm, to_spot_id=to,
                                  hp_percent=battle._percent(ally, "hp_percent"),
                                  **battle._spot_hostage_fields(mid, to)))
                run["contact"] = to
                battle._persist_battle()
    return dict(bs._mission_move_state_resp(), ally_move=moves, all_ally_team_moved=True,
                target_moved_step="{}", enemy_instance_info=battle._enemy_instance_map(mid))


def _opponent(mid, sid):
    """只有本图静态敌对盟军才可按 5061.enemy_team_id 交战。屏幕上不叠放两支敌队。"""
    if mid not in (*KITCHEN, ROOF, *SAROS):
        return None
    for a in battle._BATTLE["ally_instances"]:
        if a["spot_id"] != sid:
            continue
        team = a["ally_team_id"]
        if _mi_int(battle._map_spot_extra(mid, sid), "ally_team_id") != team:
            continue
        cfg = battle._ally_team_cfg(team)
        if cfg and cfg["initial_type"] == 2 and cfg["enemy_team_id"]:
            return a, cfg["enemy_team_id"]
    return None


def combat(mid, req, target):
    """battleFinish 只接受本局存活目标。布尔 false 和字符串 0 都不能走清敌分支。"""
    current = battle._BATTLE
    run = current["mini"]
    sid = _number(req.get("spot_id"))
    row = _row(sid)
    flag = req.get("if_enemy_die")
    if not row or type(flag) is not bool or mid in ECHO:
        return None
    won = flag
    opponent = _opponent(mid, sid)
    enemy = target["team"]
    if target["type"] != 4 and (not opponent or opponent[0] is not target["row"]):
        return None
    if not enemy:
        return None
    if mid == ASSEMBLY and (run.get("buff") != 381468 or enemy != 381401):
        return None
    if mid in (RANGE, STREET, *ISOMER) and run.get("enemy") != enemy:
        return None
    if mid == STREET:
        cid = 6431101 if enemy == 6431101 else 6431102
        if req.get("win_type_ids") not in (None, [], [cid], [str(cid)]):
            return None
        current["req_win_type_ids"] = [cid] if won else []
    if mid in DJ:
        if enemy == 1231501 + mid - 10094 and run.get("contact") != sid:
            return None
        if enemy == 1231506 and won:
            run["friendly"] = mid
    if target["type"] != 4 and won:
        run["challenge"] = enemy
    if not won and mid not in (*DJ, GIFTS, *SAROS):
        run["failed"] = True
    return won


def won(mid):
    """不读客户端累计击杀、回合或胜利声明。Echo 只由已开局的 accountMission 确认。"""
    current = battle._BATTLE
    run = current.get("mini")
    if run is None or current.get("mission_id") != mid or run.get("failed"):
        return False
    kills = current.get("killed_enemy_teams", ())
    if mid in ECHO:
        return False
    if mid in (RANGE, STREET, *ISOMER):
        return run.get("enemy") in kills
    if mid == ASSEMBLY:
        return run.get("buff") == 381468 and 381401 in kills
    if mid in KITCHEN or mid == ROOF:
        return run.get("challenge") in kills
    if mid in SAROS and run.get("challenge") not in kills:
        return False
    # 沙罗、一币不能只清小游戏那一队。逐个核对原点实例，避免同模板、多实例或移动漏判。
    required = {s[0] for s in battle._map_spots(mid) if s[4]}
    return (bool(required) and required <= set(current["ach_killed_enemy_iids"])
            and not any(r["enemy_team_id"] for r in battle._battle_spot_act()))
