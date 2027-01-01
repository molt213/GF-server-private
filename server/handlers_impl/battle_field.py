"""战术地图的运行时建筑、点位特效和传送。只缓存静态表，实例随战局保存。"""
import hashlib
import json
import re
from copy import deepcopy
from functools import lru_cache

import state

from . import battle
from .common import _fi_int, _game_config_str, _item_num, _stc_zip_rows


_ERROR = {"__raw_text__": "error:202|建筑、队伍或目标状态已变化。"}
_PERSON = {"team_id": 1, "sangvis_team_id": 8, "vehicle_with_user_id": 10,
           "squad_instance_id": 7, "ally_instance_id": 3}
_TRIGGER = {99901: "team_id", 99903: "sangvis_team_id", 99905: "vehicle_with_user_id",
            99907: "squad_instance_id", 99902: "ally_instance_id",
            99904: "ally_instance_id", 99906: "ally_instance_id"}


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


@lru_cache(maxsize=None)
def _table(number):
    rows = _stc_zip_rows(number)
    if number == 5002:
        index = {}
        for row in rows:
            index.setdefault(row[1], {})[row[0]] = row
        return index
    return {row[0]: row for row in rows}


def _ids(value):
    return [int(x) for x in str(value).split(",") if x.isdecimal()]


def _pairs(value):
    for part in str(value).split(","):
        key, _, count = part.partition(":")
        if key.isdecimal() and count.isdecimal() and int(count):
            yield int(key), int(count)


def _turn():
    return max(1, _fi_int(battle._BATTLE.get("turn")))


def _active(row, cfg):
    if not cfg:
        return False
    limits = dict(zip(_ids(cfg[5]), _ids(cfg[6])))
    for kind, used in ((1, _turn() - row["start_turn"]), (2, row["battle_count"]), (3, row["move_count"])):
        limit = limits.get(kind)
        if limit and limit < 99 and used >= limit:
            return False
    return True


def _new_state(mid):
    points = _table(5002).get(mid, {})
    buildings = battle._map_buildings_all().get(str(mid)) or {}
    data = dict(mid=mid, buildings=deepcopy(buildings), marks={}, buffs={}, next_id=0,
                deaths={}, attacks={}, resources={})
    if not battle._building_info_enabled(mid):
        data["buildings"] = {}
        return data
    configs = _table(5015)
    for site, row in points.items():
        cfg = configs.get(row[18])
        if not cfg:
            continue
        owner = row[9] if row[9] in (1, 2, 3) else cfg[3]
        data["buildings"].setdefault(str(site), dict(building_id=cfg[0], spot=site,
                                                    belong=owner, defender=cfg[1]))
    # 先全部建实例，后初始化固有技能。子技能可按标记寻址另一栋建筑。
    children = []
    for building in data["buildings"].values():
        site = building["spot"]
        cfg = configs.get(building["building_id"])
        if cfg and building["defender"] > 0:
            for skill_id in _ids(cfg[21]):
                skill = _table(5046).get(skill_id)
                if skill:
                    _apply_marks(data, site, site, skill)
                    children.extend((site, child) for child in _ids(skill[30]))
    for site, child in children:
        _cast(data, site, site, child, initial=True)
    return data


def current(mid):
    board = battle._BATTLE
    data = board.get("field_state")
    if not data or data["mid"] != mid:
        data = _new_state(mid)
        if board.get("mission_id") == mid and mid:
            board["field_state"] = data
    return data


def _effects(data, site):
    configs = _table(5031)
    return {iid: row for iid, row in data["marks"].get(str(site), {}).items()
            if _active(row, configs.get(row["special_spot_config_id"]))}


def _marks(data, site):
    return [x["special_spot_config_id"] for x in _effects(data, site).values()]


def _next(data):
    data["next_id"] += 1
    return str(data["next_id"])


def _apply_marks(data, source, target, skill):
    if not skill[26] and not skill[27]:
        return
    point = _table(5002).get(data["mid"], {}).get(target)
    if not point:
        return
    marks = _effects(data, target)
    data["marks"][str(target)] = marks
    for cfg_id, count in _pairs(skill[27]):
        matches = [i for i, row in marks.items() if row["special_spot_config_id"] == cfg_id]
        matches.sort(key=lambda i: marks[i]["source_value"] != source)
        for iid in matches[:count]:
            del marks[iid]
    configs = _table(5031)
    for cfg_id, count in _pairs(skill[26]):
        cfg = configs.get(cfg_id)
        if not cfg or cfg_id in _ids(point[19]):
            continue
        # 只有出生演出、没有持续或死亡效果的子技能不驻留在格上。
        if cfg[25] and not any(cfg[k] for k in (7, 8, 9, 26, 27, 33)) and cfg[21:23] == ["0,0,0", "0,0,0"]:
            continue
        conflict = [i for i, row in marks.items() if row["special_spot_config_id"] != cfg_id
                    and cfg[17] > 0 and configs[row["special_spot_config_id"]][17] == cfg[17]]
        if any(configs[marks[i]["special_spot_config_id"]][4] > cfg[4] for i in conflict):
            continue
        for iid in conflict:
            del marks[iid]
        # 同一来源同一技能再次赋予同组效果时刷新，不叠出永久的第二把锁。
        if cfg[17]:
            for iid, row in list(marks.items()):
                if (row["source_value"] == source and row["mission_skill_config_id"] == skill[0]
                        and row["special_spot_config_id"] == cfg_id):
                    del marks[iid]
        for _ in range(count):
            marks[_next(data)] = dict(source_type=99910, source_value=source,
                                      special_spot_config_id=cfg_id,
                                      building_id=data["buildings"][str(source)]["building_id"],
                                      squad_teaminstance_id=0, start_turn=_turn(), battle_count=0,
                                      move_count=0, mission_skill_config_id=skill[0])


def _allowed(point, person):
    if not point or not point[24]:
        return True
    mode, _, groups = point[24].partition("|")
    types = _ids(groups.partition(";")[0])
    return not types or (person in types) == (mode == "1")


def closed_spots(mid, person, *, transfer=False):
    data = current(mid)
    denied = {sid for sid, row in _table(5002).get(mid, {}).items() if not _allowed(row, person)}
    cfgs, buffs = _table(5031), _table(5030)
    for site in data["marks"]:
        for mark in _marks(data, site):
            cfg = buffs.get(cfgs[mark][33])
            if not cfg:
                continue
            if (cfg[7] == 1 or (cfg[7] == 2 and data["buildings"].get(site, {}).get("defender", 0) > 0)
                    or (transfer and cfg[5] == 1)):
                denied.add(int(site))
                break
    return denied


def npc_side(unit, cfg=None):
    for key in ("current_type", "type", "belong"):
        if key in unit:
            return _fi_int(unit[key])
    if cfg is None:
        cfg = battle._ally_team_cfg(unit.get("ally_team_id"))
    return cfg["initial_type"] if cfg else 1


def _row(site):
    return next((r for r in battle._battle_spot_act() if _fi_int(r.get("spot_id")) == site), {})


def _actor(row):
    for key in battle._BATTLE_PERSON_FIELDS:
        if _fi_int(row.get(key)):
            return key, _fi_int(row[key])
    for key in ("ally_instance_id", "squad_instance_id"):
        if row.get(key + "s"):
            return key, _fi_int(row[key + "s"][0])
    return "", 0


def _buffs(data, key, ident):
    pool = data["buffs"].get(key, {}).get(str(ident), {})
    configs = _table(5067)
    return {k: v for k, v in pool.items() if _active(v, configs.get(v["buff_id"]))}


def hidden_spots(rows, suffix):
    ids = set(_ids(suffix))
    if not ids:
        return set()
    data = current(battle._BATTLE["mission_id"])
    return {site for site, row in rows.items()
            if any(v["buff_id"] in ids for v in _buffs(data, *_actor(row)).values())}


def _condition(data, site, expr):
    """5045 的数字叶子、括号、交集、并集。缺少被检查的对象时不满足条件。"""
    if not expr or expr == "1":
        return True
    expr = re.sub(r"(?<![|])[|](?![|])", "||", expr)

    def test(key):
        cfg = _table(5045).get(key)
        if not cfg:
            return False
        if cfg[1] == 1:
            return True
        if cfg[1] == 3:
            values = _marks(data, site)
            rule = cfg[2]
        elif cfg[1] in (4, 6):
            actor, ident = _actor(_row(site))
            if not ident:
                return False
            if cfg[1] == 4:
                values = [r["buff_id"] for r in _buffs(data, actor, ident).values()]
                rule = cfg[3]
            else:
                values = [a["ally_team_id"] for a in battle._BATTLE.get("ally_instances") or []
                          if a["spot_id"] == site and a.get("hp_percent", 1) > 0]
                if not values:
                    return False
                rule = cfg[4]
        else:
            return False
        match = re.fullmatch(r"(\d+)\*(==|>|<|>=|<=|!=)(\d+)", rule)
        if not match:
            return False
        a, op, z = values.count(int(match[1])), match[2], int(match[3])
        return {"==": a == z, ">": a > z, "<": a < z, ">=": a >= z, "<=": a <= z, "!=": a != z}[op]

    def group(text):
        if not re.fullmatch(r"\d+(?:(?:&&|\|\|)\d+)*", text):
            return False
        return any(all(test(int(x)) for x in term.split("&&")) for term in text.split("||"))

    while "(" in expr:
        child = re.search(r"\(([^()]*)\)", expr)
        if not child:
            return False
        expr = expr[:child.start()] + ("1" if group(child[1]) else "0") + expr[child.end():]
    return group(expr)


def _range(points, site, distance):
    if distance >= 99:
        return set(points)
    seen = edge = {site}
    for _ in range(distance):
        edge = {n for k in edge if k in points for n in _ids(points[k][15] or points[k][4])} - seen
        if not edge:
            break
        seen = seen | edge
    return seen


def _targets(data, site, skill):
    points = _table(5002).get(data["mid"], {})
    return {n for n in _range(points, site, skill[16])
            if n in points and _condition(data, n, skill[25])}


def _cast(data, source, trigger, skill_id, *, initial=False, selected=(), chain=(), transfers=None):
    skill = _table(5046).get(skill_id)
    if not skill or skill_id in chain or not _condition(data, trigger, skill[24]):
        return False
    targets = _targets(data, source, skill)
    if selected:
        if not set(selected) <= targets:
            return False
        targets = set(selected)
    if skill[19] == 2 and transfers is not None:
        key, ident = _actor(_row(trigger))
        if not ident:
            return False
        person = _PERSON[key]
        free = targets - {trigger} - closed_spots(data["mid"], person, transfer=True)
        targets = {dst for dst in free if _vacant(dst)}
        if len(targets) != 1 or transfers:
            return False
        transfers.append(dict(from_spot_id=trigger, to_spot_id=next(iter(targets)),
                              target_type=person, target_id=ident))
    if not targets:
        return False
    for target in sorted(targets):
        _apply_marks(data, source, target, skill)
        if not initial:
            _give_buffs(data, target, skill, source)
    for child in _ids(skill[30]):
        ok = _cast(data, source, trigger, child, initial=initial, chain=chain + (skill_id,),
                   transfers=transfers)
        # 无命中的附加标记可跳过，电梯链不能在没有合法出口时扣费成功。
        child_cfg = _table(5046).get(child)
        if not ok and transfers is not None and child_cfg and child_cfg[19] == 2:
            return False
    return True


def _auto(data, source, side):
    points = _table(5002).get(data["mid"], {})
    if source not in points:
        return set()
    found = set()
    for part in points[source][22].partition(":")[0].split(";"):
        group = part.split("|")
        if len(group) == 3 and side in _ids(group[2]):
            marker = _fi_int(group[1])
            if not marker or marker in _marks(data, source):
                found.update(_ids(group[0]))
    return found & points.keys()


def _lift_targets(data, src, skills, chain=()):
    for key in _ids(skills):
        cfg = _table(5046).get(key)
        if key in chain or not cfg or not _condition(data, src, cfg[24]):
            continue
        targets = _targets(data, src, cfg)
        if cfg[19] == 2:
            yield from targets
        if targets and cfg[30]:
            yield from _lift_targets(data, src, cfg[30], chain + (key,))


def patrol_routes(mid, src, para, previous, routes, person):
    """只匹配脚本指定的下一站，不把传送加入普通邻接或镜像返程。"""
    if previous.get("to") != src:
        previous = {}
    last = previous.get("patrol_from", previous.get("from"))
    dest = battle._enemy_route_successor(para, src, last, patrol=True)
    if not dest or dest not in routes or dest in routes[src]:
        return routes
    data = current(mid)
    if dest in closed_spots(mid, person, transfer=True):
        return routes
    if dest not in _auto(data, src, 2):
        cfg = _building(data, src)
        if not cfg or dest not in _lift_targets(data, src, cfg[20]):
            return routes
    return {**routes, src: routes[src] | {dest}}


def record_transfer(src, dst, ident, person):
    battle._BATTLE.setdefault("transfers", []).append(
        dict(from_spot_id=src, to_spot_id=dst, target_id=ident, target_type=person))


def _building(data, site):
    row = data["buildings"].get(str(site))
    if row and row["defender"] > 0:
        return _table(5015).get(row["building_id"])


def wire(mid):
    if not mid:
        return {}
    data = current(mid)
    out = {"fairy_skill_on_spot": {s: deepcopy(_effects(data, s)) for s in data["marks"]}}
    for key, teams in data["buffs"].items():
        name = {"team_id": "team", "sangvis_team_id": "sangvis", "vehicle_with_user_id": "vehicle",
                "ally_instance_id": "ally", "squad_instance_id": "squad"}[key]
        out["fairy_skill_on_" + name] = {i: deepcopy(_buffs(data, key, i)) for i in teams}
    return out


def save_record(mid, rec):
    data = current(mid)
    if data["buildings"]:
        rec["building_info"] = json.dumps(data["buildings"], separators=(",", ":"))
    for k, v in wire(mid).items():
        if v:
            rec[k] = json.dumps(v, separators=(",", ":"))


def _give_buffs(data, target, skill, source):
    key, ident = _actor(_row(target))
    if not ident or (not skill[28] and not skill[29]):
        return
    buffs = _buffs(data, key, ident)
    data["buffs"].setdefault(key, {})[str(ident)] = buffs
    for cfg_id, count in _pairs(skill[29]):
        for iid in [i for i, row in buffs.items() if row["buff_id"] == cfg_id][:count]:
            del buffs[iid]
    configs = _table(5067)
    for cfg_id, count in _pairs(skill[28]):
        cfg = configs.get(cfg_id)
        if not cfg:
            continue
        conflict = [i for i, row in buffs.items()
                    if cfg[26] and configs[row["buff_id"]][26] == cfg[26]]
        if any(configs[buffs[i]["buff_id"]][27] > cfg[27] for i in conflict):
            continue
        for iid in conflict:
            del buffs[iid]
        for _ in range(count):
            buffs[_next(data)] = dict(buff_id=cfg_id, source_type=99910, source_value=source,
                                      start_turn=_turn(), battle_count=0, move_count=0,
                                      mission_skill_config_id=skill[0])


def tick(site, key, ident, counter):
    data = battle._BATTLE.get("field_state")
    if data:
        for row in (*_buffs(data, key, ident).values(), *_effects(data, site).values()):
            row[counter] += 1


def _occupies(row, key, ident):
    if key in ("squad_instance_id", "ally_instance_id"):
        return ident in (row.get(key + "s") or [])
    return _fi_int(row.get(key)) == ident


def _vacant(site):
    row = _row(site)
    return bool(row and not _actor(row)[1] and not row.get("enemy_team_id"))


def relocate(key, ident, src, dst):
    board = battle._BATTLE
    origin, target = _row(src), _row(dst)
    if not origin or not target or not _occupies(origin, key, ident):
        return False
    if key in ("squad_instance_id", "ally_instance_id"):
        origin[key + "s"].remove(ident)
        target.setdefault(key + "s", []).append(ident)
    else:
        origin[key] = 0
        target[key] = ident
    if key == "team_id":
        board.setdefault("team_spots", {})[str(ident)] = dst
    for name in {"ally_instance_id": ("ally_instances", "mission_ally_spots"),
                 "squad_instance_id": ("squad_spots",), "sangvis_team_id": ("sangvis_spots",),
                 "vehicle_with_user_id": ("vehicle_spots",)}.get(key, ()):
        for row in board.get(name) or []:
            if _fi_int(row.get(key) or row.get("team_id") or row.get("id")) == ident:
                row["spot_id"] = dst
    if board.get("spot_id") == src:
        board["spot_id"] = dst
    return True


def auto_move(mid, site, key, ident):
    """普通移动完成后，只在当前阵营唯一合法出口可用时附加传送。"""
    if _row(site).get("enemy_team_id"):
        return []
    data = current(mid)
    possible = _auto(data, site, 1)
    if not possible:
        return []
    person = _PERSON[key]
    choices = [n for n in possible - closed_spots(mid, person, transfer=True) if _vacant(n)]
    if len(choices) != 1 or not relocate(key, ident, site, choices[0]):
        return []
    return [dict(from_spot_id=site, to_spot_id=choices[0], target_type=person, target_id=ident)]


def _number(n):
    return type(n) is int and 0 < n < 2**63


def _pay(skill, draft):
    board = battle._BATTLE
    if skill[33] > board.get("ap", 0):
        return False
    costs = list(_pairs(skill[34]))
    if skill[15]:
        costs.append((battle.FAIRY_COMMAND_ITEM, skill[15]))
    for item, count in costs:
        if _item_num(draft, item) < count:
            return False
        state.add_item(draft, item, -count)
    board["ap"] -= skill[33]
    return True


def _control(data, req, draft):
    from . import event_routes
    trigger, site = req.get("trigger_person_spot"), req.get("building_spot_id")
    team = req.get("trigger_person_info")
    active = req.get("active_mission_skills")
    source = req.get("trigger_type")
    if (not _number(trigger) or not _number(site) or not _number(source) or source not in _TRIGGER
            or not isinstance(team, dict) or not isinstance(active, dict) or not active):
        return None
    key = _TRIGGER[source]
    ident = team.get(key)
    cfg = _building(data, site)
    points = _table(5002).get(data["mid"], {})
    if (not _number(ident) or not cfg or not _occupies(_row(trigger), key, ident)
            or _row(trigger).get("enemy_team_id") or trigger not in _range(points, site, cfg[19])):
        return None
    if key == "ally_instance_id":
        ally = _ally(ident, trigger)
        template = _table(5061).get(ally.get("ally_team_id")) if ally else None
        if not template or source != (99906 if template[38] else 99904 if template[24] else 99902):
            return None
    allowed = {str(i): _table(5046).get(i) for i in _ids(cfg[20])}
    if any(not allowed.get(k) or not isinstance(v, list) or len(v) > 1
           or not all(_number(i) for i in v) for k, v in active.items()):
        return None
    manual = [k for k in active if allowed[k][31]]
    if len(manual) != 1:
        return None
    main = manual[0]
    order = [main] + [k for k in active if k != main]
    if any(active[k] for k in order[1:]):
        return None
    transfer = []
    for k in order:
        skill = allowed[k]
        if not _condition(data, trigger, skill[24]) or not _pay(skill, draft):
            return None
        if not _cast(data, site, trigger, skill[0], selected=active[k], transfers=transfer):
            return None
    if transfer:
        if (transfer[0]["target_id"] != ident or transfer[0]["target_type"] != _PERSON[key]
                or not relocate(key, ident, trigger, transfer[0]["to_spot_id"])):
            return None
    event_routes.building(data["mid"], {"spot_id": site, "skill_id": int(main)})
    return {"spot_teleport_result": transfer}


def note_death(kind, team, iid):
    """5015.c33 按死亡的敌队或友军模板登记。506 的数组值为配置中从零开始的顺序号。"""
    data = current(battle._BATTLE["mission_id"])
    for site in data["buildings"]:
        cfg = _building(data, int(site))
        if not cfg or not cfg[33]:
            continue
        for order, part in enumerate(cfg[33].split(";")):
            tokens = _ids(part)
            if len(tokens) == 4 and tokens[:2] == [kind, team]:
                data["deaths"].setdefault(site, {})[str(order)] = [tokens[2], iid]


def _death(data, req):
    pending = req.get("building_missionskills_on_death_k")
    if not isinstance(pending, dict) or not pending:
        return None
    # 只消费战局已有的阵亡证据，不能用请求里的序号宣告一个在场 NPC 死亡。
    recorded = data.setdefault("dead_allies", [])
    for ally in battle._BATTLE.get("ally_instances") or []:
        iid = _fi_int(ally.get("ally_instance_id"))
        if iid > 0 and iid not in recorded and ally.get("hp_percent", 1) <= 0:
            note_death(2, _fi_int(ally.get("ally_team_id")), iid)
            recorded.append(iid)
    for site, orders in pending.items():
        skills = data["deaths"].get(site, {})
        if (not isinstance(orders, list) or not orders
                or any(type(i) is not int or str(i) not in skills for i in orders)
                or len(orders) != len(set(orders)) or not _building(data, int(site))):
            return None
        for order in orders:
            skill, _ = skills.pop(str(order))
            if not _cast(data, int(site), int(site), skill):
                return None
    return {}


def _ally(ident, src):
    return next((a for a in battle._BATTLE.get("ally_instances") or []
                 if a["ally_instance_id"] == ident and a["spot_id"] == src
                 and a.get("hp_percent", 1) > 0 and npc_side(a) == 1), None)


def _attack(data, req, kind, draft):
    src, site = req.get(kind + "_spot"), req.get("building_spot_id")
    if not _number(site) or not _number(src) or src == site:
        return None
    cfg = _building(data, site)
    if not cfg or cfg[12] == "Hiding" or 1 not in _ids(cfg[8]):
        return None
    row = _row(src)
    roster = draft.get(kind + "_with_user_info") or []
    if isinstance(roster, dict):
        roster = roster.values()
    ident = req.get(kind + "_with_user_id")
    unit = next((x for x in roster if _fi_int(x.get("id")) == ident), None)
    power, radius = 0, 1
    actor = kind
    if kind == "vehicle":
        if type(ident) is not int or ident < 0:
            return None
        if not ident:
            allies = [_ally(i, src) for i in row.get("ally_instance_ids", [])]
            allies = [a for a in allies if a and _table(5061)[a["ally_team_id"]][38]]
            if len(allies) != 1:
                return None
            unit = allies[0]
            actor = "ally_vehicle"
            ident = unit["ally_instance_id"]
            npc = _table(5224).get(_table(5061)[unit["ally_team_id"]][38])
            if not npc:
                return None
            vehicle, power = npc[1], npc[9]
        elif unit and _occupies(row, "vehicle_with_user_id", ident):
            vehicle, power = _fi_int(unit.get("vehicle_id")), _fi_int(unit.get("heavy_damage"))
        else:
            return None
        template = _table(5215).get(vehicle)
        if template:
            radius = max(_ids(template[46]) or [1])
            power = power or template[29]
    elif kind == "squad":
        if not _number(ident) or not unit or not _occupies(row, "squad_instance_id", ident):
            return None
        template = _table(5006).get(_fi_int(unit.get("squad_id")))
        if template:
            radius = max(_ids(template[28]) or [1])
            power = template[53] + _fi_int(unit.get("assist_damage")) * template[54] // 100
    else:
        tid = _fi_int(row.get("sangvis_team_id"))
        if not _number(ident) or not tid or not unit or str(ident) not in battle._defense_members(
                draft, "sangvis_team_id", tid):
            return None
        template = _table(5094).get(_fi_int(unit.get("sangvis_id")))
        power = _fi_int(unit.get("pow")) or (template[31] if template else 0)
    points = _table(5002).get(data["mid"], {})
    if power <= 0 or site not in _range(points, src, radius) or _fi_int(unit.get("life"), 1) <= 0:
        return None
    key = "%s:%d" % (actor, ident)
    if data["attacks"].get(key, 0) > _turn():
        return None
    costs = _ids(_game_config_str(kind + "_mission_attack_cost"))
    if len(costs) != 2:
        return None
    # 已有补给跟随出战实例。缺少持久补给字段的模板和剧情单位只记本局余量。
    offset = {"squad": 44, "sangvis": 26, "vehicle": 11}[kind]
    resource = data.setdefault("resources", {}).setdefault(key, {})
    for n, (name, cost) in enumerate(zip(("ammo", "mre"), costs)):
        capacity = template[offset + n] if template else 0
        amount = _fi_int(unit.get(name, resource.get(name, capacity)))
        if amount < cost:
            return None
        resource[name] = amount - cost
        if name in unit:
            unit[name] = str(amount - cost)
    building = data["buildings"][str(site)]
    hp = building["defender"] = max(0, building["defender"] - power)
    if not hp:
        for effects in data["marks"].values():
            for i, mark in list(effects.items()):
                if mark["source_type"] == 99910 and mark["source_value"] == site:
                    del effects[i]
    data["attacks"][key] = _turn() + 1
    result = {"building_defender": hp,
              "attack_next_turn" if kind == "squad" else "next_turn": _turn() + 1}
    if kind == "vehicle":
        result["after_exp"] = _fi_int(unit.get("exp"))
    if kind != "squad":
        result[kind + "_resource"] = dict(resource)
    return result


def perform(uid, req, action="control"):
    from . import event_routes
    board = battle._BATTLE
    with state._lock:
        battle._recover_contact()
        mid = board.get("mission_id")
        if (not mid or not isinstance(req, dict) or str(board.get("uid")) != str(uid)
                or any(k in req and str(req[k]) != str(board.get(k))
                       for k in ("mission_id", "turn", "seed", "battle_started_ns"))
                or event_routes.stale(uid, req) or (action != "death" and battle._pending_contacts())):
            return _ERROR
        before = deepcopy(board)
        done = False
        try:
            data = current(mid)
            request_key = [action, _turn(), len(board.get("move_log") or []), digest(req)]
            if data.get("last") == request_key:
                return deepcopy(data["reply"])
            original = state.load()
            draft = deepcopy(original)
            if action == "control":
                reply = _control(data, req, draft)
            elif action == "death":
                reply = _death(data, req)
            else:
                reply = _attack(data, req, action, draft)
            if reply is None:
                return _ERROR
            reply.update(ap=board["ap"], building_info=deepcopy(data["buildings"]), fairy_effect=[],
                         spot_act_info=battle._guard_wire_rows(battle._battle_spot_act()), **wire(mid))
            data["last"], data["reply"] = request_key, deepcopy(reply)
            battle._persist_battle(draft=draft)
            if draft == original:
                battle._write_contact_state(battle._BATTLE_STATE_PATH)
            else:
                battle._commit_contact(draft, kind="field")
            done = True
            return reply
        finally:
            if not done:
                board.clear()
                board.update(before)
