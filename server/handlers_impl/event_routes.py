"""限定在 FEAT-04 首批活动的本地判据。表给出门、结果和目标，网络缺证部分见 APPROX。"""
import re
from functools import lru_cache, wraps

import event_control
import state
from . import battle, battle_settle as bs, zlsr_event
from .common import _mi_int, _stc_objs


# OFFICIAL/506 5016、5002、5073。按实际消费者标注钥匙，不用 branch_next 的位置。
# 每项为 (动作, 目标, 唯一掉落, 可复用的 5073 条件)。特殊点没有同义条件时用 0。
# WEB 10130 的雷达 -> 彼此平安，机场 -> 此刻的和平；10138 维持数按本包取 3。
FORKS = {
    10106: (("spot", 7239, "101061", 4), ("spot", 7251, "101062", 1)),
    10110: (("clear", 0, "1011002", 3), ("spot", 7296, "1011001", 1)),
    10121: (("line", 2, "1012101", 3120), ("hold", 6, "1012102", 550500)),
    10123: (("spot", 7554, "1012301", 1), ("rescue", 1, "1012302", 6)),
    10124: (("spot", 7556, "1012401", 1), ("rescue", 1, "1012402", 6)),
    10126: (("spot", 7627, "1012401", 1), ("rescue", 1, "1012601", 6)),
    10130: (("spot", 7758, "1013001", 0), ("spot", 7759, "1013002", 4),
            ("spot", 7779, "1013003", 1)),
    10132: (("rescue", 1, "10133", 6), ("spot", 8914, "10134", 1038101)),
    10133: (("rescue", 1, "10134", 6), ("hold", 5, "10151", 331410)),
    10134: (("rescue", 1, "10136", 6), ("hold", 5, "10135", 331410)),
    10135: (("line", 3, "10137", 334100), ("hold", 8, "10151", 1126901)),
    10137: (("spot", 7892, "10142", 0), ("spot", 8816, "10138", 1)),
    10138: (("rescue", 2, "10143", 260900), ("line", 3, "10139", 334100)),
    10140: (("rescue", 1, "10141", 6), ("hold", 5, "10154", 331410)),
}
COLLECT = {11445, 11458}
BETTI = {11002, 11003, 11004}
BRANCH = set(FORKS) | COLLECT | BETTI
# 5003.c1 -> c2，WEB 3-6 指梦想家 900099，1740 的 900092 只属主目标。
KILLS = {10056: (1615, "1"), 10060: (1804, "1"), 10071: (1675, "2"),
         10073: (1685, "2"), 10077: (1747, "2"), 10078: (1675, "2"),
         10080: (1711, "2"), 10081: (1716, "3"), 10087: (1741, "4")}
# 5003 的三队均含 10045，映射难度共享钥匙。非静态刷点见 spawn。
JILL = {10279: (320308, "1027901", 94533), 10982: (320308, "1027901", 12696),
        10282: (320608, "1028201", 94560), 10985: (320608, "1028201", 12765),
        10284: (320805, "1028401", 94587), 10987: (320805, "1028401", 12833)}
FINALS = {10474, 11404, 11405}
CT = set(range(10106, 10158)) - {10119, 10152, 10153, 10155}
TARGETS = (CT | FINALS | {10417, 10088, 10089, 10090, 10293, 11448, 11449, 11450}
           | set(range(11003, 11011)))
TRACKED = TARGETS | BRANCH | set(KILLS) | set(JILL)
ERROR = {"__raw_text__": "error:202|该活动进度或战局已变更。"}
KEYS = "mission_key_with_user_info"
ROWS = "mission_with_user_info"


@lru_cache(maxsize=1)
def chapters():
    # 4/5/6 的清单和 mission_group_id 不一致。分号后是 0 哨兵。
    return {_mi_int(r, "id"): tuple(int(x) for x in r["reset_missions"].split(";")[0].split(",")
                                    if x.isdigit() and int(x) in CT)
            for r in _stc_objs("mission_group_info") if _mi_int(r, "id") in (4, 5, 6)}


def chapter(mid):
    return next((g for g, ids in chapters().items() if mid in ids), 0) if mid in CT else 0


def finals(wins):
    # AVG -36-5-EX / -58-EX-Final / -58-UX-Final 均要求全通。计分图单列。
    # 5047 #58010..15：UX 包含 EX。前九张为双难度，不能用普通胜场替代 UX。
    result = set()
    if {10412, 10413, 10414, 10415, 10416, 10423} <= wins:
        result.add(10474)
    if all(a in wins or a + 6 in wins for a in range(11386, 11392)):
        result.add(11404)
    if set(range(11377, 11386)) | set(range(11392, 11398)) <= wins:
        result.update((11404, 11405))
    return result


def live_keys(d, keys):
    """L1 钥匙为历史上界，10157 单独消费。回溯过的章节只认本轮确胜产出。"""
    ct = d.get("gf_ct") or {}
    if not ct:
        return keys
    active = dict(keys)
    drops = bs._event_graph()[4]
    for g, ids in chapters().items():
        cycle = ct.get(str(g))
        if not cycle:
            continue
        keep = set(cycle["won"].values()) | {"10145", "10150"}
        for mid in ids:
            for opt in drops.get(mid, ()):
                for k in opt.keys() - keep:
                    active[k] = "0"
    return active


def _expired_prefix(d, run):
    """只接受同一玩家、有明确章轮次下界的过期局。"""
    mid = run.get("mission_id")
    epoch = (run.get("gf_route") or {}).get("epoch")
    cycle = (d.get("gf_ct") or {}).get(str(chapter(mid)))
    if (not cycle or type(epoch) is not int or not run.get("uid")
            or str(run["uid"]) != str((d.get("user_info") or {}).get("id"))):
        return False
    floor = battle._reset_epoch(d, mid, active=True) if cycle.get("resets") else cycle.get("epoch", 0)
    return 0 <= epoch < floor


def _same_resume(d, run):
    info = d.get("mission_act_info")
    if not isinstance(info, dict) or str(run["mission_id"]) != str(info.get("mission_id")):
        return False
    # mission_start 取 randbelow(2**31 - 1) or 1，不能用 0、类型转换或兜底种子认领旧局。
    seed, saved = run.get("seed"), info.get("seed")
    return (type(seed) in (int, str) and type(saved) in (int, str) and str(seed) == str(saved)
            and re.fullmatch(r"[1-9][0-9]{0,9}", str(seed)) is not None and int(seed) < 2 ** 31 - 1)


def project(d):
    if d.get("gf_ct") and d.get("mission_act_info"):
        # 旧版本的 L1 和战场可能已错位。登录只修响应副本，新开局会解除空场标记。
        b = battle._BATTLE
        run = b if b.get("mission_id") else b.get("reset_empty")
        if isinstance(run, dict) and _expired_prefix(d, run) and _same_resume(d, run):
            d["mission_act_info"] = None
    ct = d.pop("gf_ct", None)
    d.pop("gf_event_run", None)
    if not ct:
        return
    d[KEYS] = live_keys({"gf_ct": ct}, d.get(KEYS) or {})
    d[ROWS][:] = [r for r in d[ROWS] if not isinstance(r, dict)
                  or _mi_int(r, "mission_id") not in CT or _mi_int(r, "is_open", 1)]


def prior_round(d, mid):
    cycle = (d.get("gf_ct") or {}).get(str(chapter(mid)))
    return bool(cycle and str(mid) not in cycle["won"])


def _downstream(start, members):
    # 弱回溯只回到指定节点，保留前缀。相同产出可有多个生产者，按本轮赢过的来源恢复。
    _, _, _, gates, drops, _ = bs._event_graph()
    affected = {start}
    while True:
        keys = {k for src in affected for opt in drops.get(src, ()) for k in opt}
        more = {m for m in members if any(k in keys for term in gates.get(m, ()) for k, _ in term)}
        if more <= affected:
            return affected
        affected |= more


def reset_owner(d, uid, req, ids):
    b = battle._BATTLE
    if not uid or str((d.get("user_info") or {}).get("id") or "") != str(uid):
        return False
    active = _mi_int(b, "mission_id")
    if active in ids and b.get("uid") and str(b["uid"]) != str(uid):
        return False
    return ("battle_started_ns" not in req or
            (active in ids and b.get("battle_started_ns")
             and str(req["battle_started_ns"]) == str(b["battle_started_ns"])))


def reset(uid, req, weak=False):
    """APPROX：仅回溯清单内关，保留跨章入口、历史钥匙、胜场和首通账本。"""
    field = "mission_id" if weak else "mission_group_id"
    if not isinstance(req, dict) or (req.keys() & {"mission_id", "mission_group_id", "campaign"}) != {field}:
        return ERROR
    value = req[field]
    if type(value) not in (int, str) or not re.fullmatch(r"[1-9][0-9]{0,8}", str(value)):
        return ERROR
    target = int(value)
    group = chapter(target) if weak else target
    members = chapters().get(group)
    if not members:
        return ERROR
    root = target if weak else members[0]
    with state._lock, event_control._lock:
        if bs._event_graph()[0].get(root) not in event_control.open_campaigns():
            return ERROR
        reset_ids = _downstream(root, members) if weak else set(members)
        d = state.load()
        rows = {_mi_int(r, "mission_id"): r for r in d.get(ROWS, ()) if isinstance(r, dict)}
        if (not reset_owner(d, uid, req, reset_ids) or not bs._available(rows.get(root))
                or root not in bs._event_progress(d)[1]):
            return ERROR
        old = (d.get("gf_ct") or {}).get(str(group)) or {}
        won = _current_wins(d, group) if weak else {}
        changed = False
        for m in reset_ids:
            won.pop(str(m), None)
            if m in rows:
                values = dict(is_open="1" if m == root else "0", is_close="0", cycle_win_count="0")
                changed |= any(rows[m].get(k) != v for k, v in values.items())
                rows[m].update(values)
        # 506 不带重置流水。同目标在下游没有新进度时只重投当前投影，不能清新开的局。
        marker = target if weak else 0
        if (changed or old.get("won") != won or old.get("reset_root") != marker
                or "battle_started_ns" in req):
            epoch = old.get("epoch", 0) + 1
            # 升级旧档时固定原章轮次下界，不能让早已过期的上游局在首次弱回溯后变回有效。
            resets = dict(old.get("resets") or {str(m): 0 for m in members})
            resets.update({str(m): epoch for m in reset_ids})
            d.setdefault("gf_ct", {})[str(group)] = dict(
                old, epoch=epoch, won=won, resets=resets, reset_root=marker,
                base_epoch=old.get("base_epoch", old.get("epoch", 0)))
            b = battle._BATTLE
            active = b.get("mission_id")
            expired = weak and active in members and active not in reset_ids and _expired_prefix(d, b)
            if expired and _same_resume(d, b):
                d["mission_act_info"] = None
            battle._commit_reset(d, reset_ids, root, bs._LAST_MISSION_RESULT,
                                 "Mission/CT reset group=%d root=%d" % (group, root), expired_prefix=expired)
        # 506 weakReset L28438 读取键集合并按键取值，槽名未明。根对象和字段名为本地合同。
        return {KEYS: live_keys(d, d.get(KEYS) or {}), ROWS: [rows[m] for m in members if m in rows]}


def serialized(fn):
    """CT 开局、部署和撤退缺少回合锁，与本章回溯串行执行。"""
    @wraps(fn)
    def checked(uid, req):
        if _mi_int(req, "mission_id") in CT or bs._BATTLE.get("mission_id") in CT:
            with state._lock, event_control._lock:
                return fn(uid, req)
        return fn(uid, req)
    return checked


def _current_wins(d, group):
    cycle = (d.get("gf_ct") or {}).get(str(group))
    if cycle:
        return dict(cycle["won"])
    # 旧档只迁移已开放且有胜场、能唯一确定结果的来源。
    keys = d.get(KEYS) or {}
    drops = bs._event_graph()[4]
    won = {}
    for r in d.get(ROWS, ()):
        m = _mi_int(r, "mission_id")
        if m not in chapters()[group] or not bs._available(r) or _mi_int(r, "win_counter") < 1:
            continue
        matches = [k for opt in drops.get(m, ()) for k in opt if _mi_int(keys, k)]
        if len(matches) == 1:
            won[str(m)] = matches[0]
    return won


def can_start(d, mid, owned):
    if mid not in TRACKED:
        return True
    owner, entries, _, gates, _, _ = bs._event_graph()
    if mid in entries.get(owner.get(mid), ()) and mid not in gates:
        return True
    if not bs._available(owned) or mid not in bs._event_progress(d)[1]:
        return False
    return mid not in FORKS or str(mid) not in _current_wins(d, chapter(mid))


def begin(mid, d=None):
    bs._BATTLE.pop("gf_route", None)
    if mid in TRACKED:
        cycle = (d.get("gf_ct") or {}).get(str(chapter(mid)), {})
        bs._BATTLE["gf_route"] = {"epoch": cycle.get("epoch", 0), "taken": [],
                                  "rescued": [], "kills": {}, "turns": 0, "line": 0}


def valid(d, mid):
    b = bs._BATTLE
    run = b.get("gf_route")
    cycle = (d.get("gf_ct") or {}).get(str(chapter(mid)), {})
    return (b.get("mission_id") == mid and run is not None
            and (run["epoch"] == cycle.get("epoch", 0)
                 or (cycle.get("resets") and battle._reset_epoch(d, mid, active=True)
                     <= run["epoch"] < cycle["epoch"]))
            and b.get("battle_started_ns") != d.get("gf_event_run")
            and (b.get("started") or bs._mission_special_type(mid) == 9))


def old_result(rec):
    mid = _mi_int(rec, "mission_id")
    return ((mid in CT or mid in zlsr_event.MISSIONS)
            and rec.get("reset_epoch", 0) < battle._reset_epoch(state.load(), mid))


def stale(uid, req):
    b = bs._BATTLE
    active = _mi_int(b, "mission_id")
    mid = _mi_int(req, "mission_id") or active
    if not active:
        last = b.get("last_result") or bs._LAST_MISSION_RESULT
        cached = _mi_int(last, "mission_id")
        if b.get("reset_empty") and not mid and not bs._cached_mission_result(cached, uid):
            return True
        if (cached in CT or cached in zlsr_event.MISSIONS) and "battle_started_ns" in req:
            if str(req["battle_started_ns"]) != str(last.get("battle_started_ns")):
                return True
    if active not in TRACKED and mid not in TRACKED:
        return False
    if bs._event_closed(mid):
        return True
    if not active:
        return not bs._cached_mission_result(mid, uid)
    return (mid != active or str(uid) != b.get("uid")
            or ("battle_started_ns" in req and str(req["battle_started_ns"]) != str(b.get("battle_started_ns")))
            or (active in TRACKED and not valid(state.load(), active)))


def credit(d, mid):
    """仅在胜利事务中写本轮来源和隐藏计数。重复 10144 继续沿用独立胜场封顶。"""
    d["gf_event_run"] = bs._BATTLE["battle_started_ns"]
    group = chapter(mid)
    run = bs._BATTLE["gf_route"]
    key = run.get("key")
    if group:
        cycles = d.setdefault("gf_ct", {})
        if str(group) not in cycles:
            cycles[str(group)] = {"epoch": 0, "won": _current_wins(d, group)}
        cycle = cycles[str(group)]
        if not key:
            key = next(iter(bs._event_graph()[4][mid][0]))
        cycle["won"][str(mid)] = key
    extra = {}
    saved = d.get(KEYS) or {}
    limits = bs._event_graph()[5]
    for k in run["kills"].values():
        extra[k] = str(min(limits[k], _mi_int(extra, k, _mi_int(saved, k)) + 1))
    return key, extra


def combination(mid, comb):
    if mid in FORKS:
        actions = FORKS[mid]
        # 7758/7892 是 c2=2,c3=1，绝不能合成“全图普通点”。保留指定标记并由服务端判点。
        comb.update(useWinType=True, win_type="|".join(str(cid) for _, _, _, cid in actions if cid),
                    gf_win_spots=[n for what, n, _, _ in actions if what == "spot"])
    elif mid in COLLECT:
        comb.update(useWinStep=True, win_step="1144501", useWinType=False, win_type="")
    elif mid in (11002, 11003):
        comb.update(useWinType=True, win_type={11002: "1100201|1100202",
                    11003: "1100304|1100301|1100302|1100303"}[mid])


def _on_team(sid):
    return next((_mi_int(r, "team_id") for r in bs._battle_spot_act()
                 if _mi_int(r, "spot_id") == sid and _mi_int(r, "team_id") > 0), 0)


def _occupied(sid):
    return bs._battle_belong().get(sid) == 1 and not any(
        _mi_int(r, "spot_id") == sid and _mi_int(r, "enemy_team_id") for r in bs._battle_spot_act())


def _connected(mid):
    # 从己方指挥部沿已占领且无守军的相邻点查到补给点。占领链不区分行军方向。
    graph = bs._map_spot_routes(mid)
    for src, adj in list(graph.items()):
        for dst in list(adj):
            graph.setdefault(dst, set()).add(src)
    home = next((s for s, b, typ, *_ in bs._map_spots(mid) if b == typ == 1), 0)
    dest = next((s for s, _, typ, *_ in bs._map_spots(mid) if typ == 6), 0)
    todo, seen = [home], set()
    while todo:
        s = todo.pop()
        if s in seen or not _occupied(s):
            continue
        if s == dest:
            return True
        seen.add(s)
        todo.extend(graph.get(s, ()))
    return False


def end_turn(mid):
    run = bs._BATTLE.get("gf_route")
    if not run or mid not in BRANCH or run.get("last_turn") == bs._battle_turn():
        return
    run["last_turn"] = bs._battle_turn()
    run["turns"] += 1
    if mid in (10121, 10135, 10138):
        run["line"] = run["line"] + 1 if _connected(mid) else 0
    # endTurn 不直接投递面板，先锁定触发动作，防止下一回合同时满足另一个出口。
    outcome(mid)


def turn_enemies(mid, turn):
    if bs._BATTLE.get("gf_route") and mid == 10087 and turn == 6:
        return {6330: 1741, 6331: 1740}  # WEB 第五回合末，机场配对 APPROX
    return {}


def start_turn(mid, *, index=None):
    run = bs._BATTLE.get("gf_route")
    if run and mid in (10121, 10135, 10138) and not _connected(mid):
        run["line"] = 0
    extra = turn_enemies(mid, bs._battle_turn())
    if extra:
        _place(bs._battle_spot_act(), extra, index=index)


def outcome(mid):
    """由当前局记录选一路。未知、缺动作、仅有伪造总数都不构成分支胜利。"""
    run = bs._BATTLE.get("gf_route")
    if not run or bs._BATTLE.get("mission_id") != mid or not bs._BATTLE.get("started"):
        return None
    if run.get("key"):
        return run["key"]
    key = None
    if mid in FORKS:
        for action, target, candidate, cid in FORKS[mid]:
            if action == "spot":
                # 8914 预设友军使行初始即为己方，不一定产生归属变化；友军本身不能过关。
                if target == 8914:
                    ok = bs._BATTLE.get("turn_ended") and _on_team(target) and _occupied(target)
                else:
                    ok = target in bs._BATTLE.get("captured_spots", ()) and _occupied(target)
            elif action == "clear":
                ok = bs._all_enemy_cleared(mid) and not any(
                    _mi_int(r, "enemy_team_id") for r in bs._battle_spot_act())
            elif action == "rescue":
                ok = len(run["rescued"]) >= target
            elif action == "line":
                ok = run["line"] >= target
            else:
                # WEB 10121/10135 的 5/7 个完整回合对应 5016 的第 6/8 回合。
                ok = run["turns"] >= target - int(mid in (10121, 10135))
            if ok:
                key, run["condition"] = candidate, cid
                break
    elif mid == 11003 and len(run.get("eliminated", ())) >= 3:
        key, run["condition"] = "1100300", 1100304
    elif mid == 11004:
        if len(run["rescued"]) >= 3:
            key, run["condition"] = "1100400", 1100401
        elif run["turns"] >= 4:
            key, run["condition"] = "1100401", 1100402
    if key:
        run["key"] = key
    return key


def reported(mid, req):
    # 仅接受本次调用显式提交的完整单组，拒绝默认补齐、双报和上一局遗留。
    if mid not in BETTI:
        return
    ids = req.get("win_type_ids")
    if not isinstance(ids, list) or len(ids) != 1:
        return
    cid = str(ids[0])
    choices = {11002: {"1100201": "1100200", "1100202": "1100201"},
               11003: {"1100301": "1100301", "1100302": "1100302", "1100303": "1100303"},
               11004: {"1100401": "1100400", "1100402": "1100401"}}
    run = bs._BATTLE.get("gf_route")
    if run and not run.get("key") and cid in choices[mid]:
        run.update(key=choices[mid][cid], condition=int(cid))


def rescue(mid, spot):
    # saveHostage 仅登记地图中的真实人质及携带梯队。回到己方机场/指挥部才算成功。
    if mid not in FORKS and mid != 11004:
        return
    run = bs._BATTLE.get("gf_route")
    team = _on_team(spot)
    if (not run or not team or spot not in bs._map_hostages(mid)
            or any(_mi_int(r, "enemy_team_id") for r in bs._battle_spot_act() if _mi_int(r, "spot_id") == spot)):
        return
    carry = run.setdefault("carry", {})
    if spot not in run["rescued"] and spot not in carry.values():
        carry.setdefault(str(team), spot)


def moved(mid, team, sid):
    run = bs._BATTLE.get("gf_route")
    if not run or team != _on_team(sid):
        return
    if mid in COLLECT:
        building = _mi_int(bs._mission_buildings(mid).get(str(sid)), "building_id")
        if building in (610002, 610003) and _occupied(sid):
            _take(run, sid)
    if mid not in FORKS and mid != 11004:
        return
    carry = run.get("carry", {})
    if str(team) in carry and _occupied(sid) and any(
            s == sid and typ in (1, 3, 7) for s, _, typ, *_ in bs._map_spots(mid)):
        run["rescued"].append(carry.pop(str(team)))


def _take(run, sid):
    if not run.get("key") and sid not in run["taken"]:
        run["taken"].append(sid)


def building(mid, req):
    """5015.c20 -> 5046.c26 -> 5031 标记。APPROX：技能及源点字段兼容本地调用。"""
    run = bs._BATTLE.get("gf_route")
    if not run or mid not in COLLECT | {11002, 11003} or run.get("key"):
        return
    sid = _mi_int(req, "spot_id") or _mi_int(req, "source_spot_id")
    skill = _mi_int(req, "skill_id") or _mi_int(req, "mission_skill_id")
    obj = _mi_int(bs._mission_buildings(mid).get(str(sid)), "building_id")
    if not _on_team(sid) or any(_mi_int(r, "enemy_team_id") for r in bs._battle_spot_act()
                                if _mi_int(r, "spot_id") == sid):
        return
    if mid in COLLECT:
        if skill == obj and obj in (610002, 610003):
            _take(run, sid)
        if (obj, skill) == (611001, 611009):
            tier = sum(len(run["taken"]) >= n for n in (12, 18, 21))
            if tier:
                run.update(key="114450%d" % tier, condition=1144504)
    elif mid == 11002:
        if (obj, skill) in ((6510003, 6510021), (6510004, 6510022)):
            reported(mid, {"win_type_ids": [1100201 + skill - 6510021]})
    elif obj == 6510018 and skill in (6510083, 6510084, 6510085):
        reported(mid, {"win_type_ids": [1100301 + skill - 6510083]})


def _jill(team):
    return any(_mi_int(g, "gun_id") == 1017 and _mi_int(g, "team_id") == team
               and ("life" not in g or _mi_int(g, "life") > 0) for g in state.load().get("gun_with_user_info", ()))


def spawn_plan(mid, teams):
    """APPROX：缺官服增援脚本的图提供固定遭遇，不按出击次数或地图胜场发键。"""
    if mid == 10081:
        extra = {6157: 1716}  # 5002 -> 5061 #10060
    elif mid in JILL and mid != 10987 and any(_jill(tid) for tid, _ in teams if tid):
        template, _, sid = JILL[mid]
        extra = {sid: template}
    else:
        return {}
    return extra


def spawn(mid, rows, teams, *, index=None, plan=None):
    _place(rows, spawn_plan(mid, teams) if plan is None else plan, index=index)


def _place(rows, extra, *, index=None):
    if not extra:
        return
    if index is None:
        index = battle._boss_index()
    health = {sid: battle._initial_health(team, index) for sid, team in extra.items()}
    for r in rows:
        sid = _mi_int(r, "spot_id")
        if sid in extra and not r.get("enemy_team_id") and not r.get("team_id"):
            r.update(enemy_team_id=extra[sid], enemy_instance_id=sid, **health[sid],
                     enemy_ai=0, enemy_ai_para="")


def killed(mid, req, team_row, iid, enemy):
    run = bs._BATTLE.get("gf_route")
    team = _mi_int(team_row, "team_id")
    if (not run or not team or iid <= 0 or req.get("if_enemy_die") not in (1, "1")
            or ("team_id" in req and _mi_int(req, "team_id") != team)
            or ("enemy_instance_id" in req and req["enemy_instance_id"] != iid)
            or _mi_int(req, "ally_instance_id") or _mi_int(req, "friend_team_id")
            or ("person_type" in req and _mi_int(req, "person_type") != 1)
            or _mi_int(bs._BATTLE.get("team_spots"), str(team)) != _mi_int(req, "spot_id")):
        return
    if mid == 11003 and enemy == 6510202:
        done = run.setdefault("eliminated", [])
        if iid not in done:
            done.append(iid)
    if mid in KILLS and enemy == KILLS[mid][0]:
        run["kills"][str(iid)] = KILLS[mid][1]
    if mid in JILL and enemy == JILL[mid][0] and _jill(team):
        run["kills"][str(iid)] = JILL[mid][1]


def result_ids():
    cid = (bs._BATTLE.get("gf_route") or {}).get("condition")
    return [cid] if cid else []
