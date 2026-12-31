"""焙炒爱意。技能只记本局，剧情钥匙仍由整关胜利事务落盘。"""
from . import battle
from .common import _mi_int, _stc_zip_rows

WORKSHOP, PARTY = 11085, 11086
MISSIONS = (WORKSHOP, PARTY)
GATED = range(WORKSHOP, 11098)
# 5046 #500041..46 的 5045 条件。材料编号 1/10 对应 500010/500011。
_RECIPES = {
    frozenset((10, 12, 13, 16, 18)): 1,
    frozenset((10, 12, 15, 17, 19)): 2,
    frozenset((10, 12, 14, 17, 18)): 3,
    frozenset((10, 13, 16, 17, 19)): 4,
    frozenset((10, 11, 14, 15, 16)): 5,
    frozenset((10, 12, 16, 17, 18)): 6,
}


def workshop_drop(row, step, condition):
    """仅展开 11085 的特殊段。5106 第一段四个条件，第五个只记银牌。"""
    if row.get("drop_mission_key") != "0,1108501:1,1108500:1":
        return []
    first, last = step(1108501) or {}, step(1108502) or {}
    if (first.get("win_step") != "1108501,1108502,1108503,1108504"
            or first.get("next_id") != "1108502" or last.get("win_step") != "3"
            or last.get("next_id") != "win0" or row.get("medal_type_silver") != "1108505"):
        return []
    for i in range(1, 6):
        cfg = condition(1108500 + i) or {}
        if cfg.get("type") != 1407 or cfg.get("arguments") != "%d:1" % (500000 + i):
            return []
    return [{"1108500": 1}]


def _make(data, skill):
    picked = set(data.get("picked", ()))
    if 500020 <= skill <= 500029:
        if len(picked) < 5:
            picked.add(skill - 500010)
    elif 500030 <= skill <= 500039:
        picked.discard(skill - 500020)
    elif 500000 <= skill <= 500007:
        recipe = _RECIPES.get(frozenset(picked))
        if recipe and skill in (500000, 500000 + recipe):
            data["made"] = sorted(set(data.get("made", ())) | {recipe})
        picked.clear()
    data["picked"] = sorted(picked)


def _give(data, skill):
    if 500401 <= skill <= 500405:
        data["gift"] = skill
    elif 500410 <= skill <= 500430:
        # 5046 c24 → 5045 成功条件；500421..430 为送错，不能按同一建筑领奖。
        gift = data.pop("gift", None)
        required = next((r[24] for r in _stc_zip_rows(5046) if r[0] == skill), "")
        if gift and skill <= 500420 and required == "%d01" % gift:
            ending = 1108611 if skill == 500410 else 1108600 + skill - 500410
            data["endings"] = sorted(set(data.get("endings", ())) | {ending})


def perform(uid, req):
    """506 RequestBuildControl 0x27e31bc..388c，主技能为对象首键，值是选点数组。"""
    result = battle.mission_other_skill_perform(uid, req)
    current = battle._BATTLE
    mid = current.get("mission_id")
    if mid not in MISSIONS or not current.get("started"):
        return result
    if current.get("uid") != str(uid) or str(req.get("mission_id", mid)) != str(mid):
        return {"__raw_text__": "error:202|当前战局不匹配。"}
    skills = req.get("active_mission_skills")
    if not isinstance(skills, dict) or not skills:
        return result
    key = next(iter(skills))
    if (not isinstance(skills[key], list) or not str(key).isdecimal() or len(str(key)) != 6
            or not all(type(x) is int and x >= 0 for x in skills[key])):
        return result
    spot = str(req.get("building_spot_id"))
    building = battle._mission_buildings(mid).get(spot)
    if not building:
        return result
    allowed = next((r[20] for r in _stc_zip_rows(5015)
                    if r[0] == building["building_id"]), "")
    if str(key) not in allowed.split(","):
        return result
    data = current.setdefault("roast", {})
    if mid == WORKSHOP:
        _make(data, int(key))
    else:
        _give(data, int(key))
    battle._save_battle_state()
    return result


def reported(values):
    """通用结算会跳过坏值、截断浮点数，分支选择必须整组有效。"""
    if isinstance(values, list) and all(type(x) in (int, str) and str(x).isdecimal()
                                        and len(str(x)) <= 7 for x in values):
        return [int(x) for x in values]
    return None


def silver(current):
    return (5 in (current.get("roast") or {}).get("made", ())
            or 1108505 in (current.get("req_win_type_ids") or ()))


def outcome(mid, current):
    """只认本局的实报或同局已核对的技能。APPROX：无完整战场脚本时按技能还原。"""
    if current.get("mission_id") != mid or not current.get("started"):
        return ()
    data = current.get("roast") or {}
    if current.get("req_win_type_ids") is None:
        return ()
    ids = set(current["req_win_type_ids"])
    if mid == WORKSHOP:
        required = set(range(1108501, 1108505))
        if ids - required - {3, 1108505, 13501}:
            return ()
        if data:
            complete = {1, 2, 3, 4} <= set(data.get("made", ()))
        else:
            complete = required <= ids and 3 in ids
        if complete and not any(_mi_int(r, "enemy_team_id") for r in battle._battle_spot_act()):
            return tuple(sorted(required | {3} | ({1108505} if silver(current) else set())))
        return ()
    received = ids - {3}
    endings = set(data.get("endings", ()))
    if data and (not endings or (received and received != endings)):
        return ()
    choices = endings or received
    if len(choices) == 1 and 1108601 <= min(choices) <= 1108611:
        return tuple(choices)
    return ()


def select(options, reported, condition):
    if not reported or len(reported) != 1:
        return options
    cid = reported[0]
    if not 1108601 <= cid <= 1108611:
        return options
    cfg = condition(cid) or {}
    suffix = 0 if cid == 1108611 else cid - 1108600
    key = str(1108600 + suffix)
    if (cfg.get("type") == 1407 and cfg.get("arguments") == "%d:1" % (500410 + suffix)
            and {key: 1} in options):
        return [{key: 1}]
    return options
