"""battle_settle.py —— 自 server/handlers.py 原样切出的胜负结算/Mission 主域段：任务胜负/结算（CBT-01..06，含 22264 经验/评级子段）、Mission 族 15 条补齐（2026-11-19）、Mission-2 批、Mission-3 批。"""
import json
import math
import os
import re
import secrets
import sys
import time
from copy import deepcopy
from functools import wraps

import daily_data
import state

from .common import _formation_id as _battle_formation_id
from .common import _develop_number, _develop_reject, _NoAction
from .common import _advance_gun_exp, _game_config_str, _grant_inventory_item, _item_num, _stc_rows
from .common import (_rb_tick, _achievement_reply, _achievement_owner, _achievement_tick,
                     _achievement_paid, _record_achievement_claim, _achievement_player)
from .minigame_t2 import mission_handler as handler
from .common import l1, stc, _cache, _lock, _save_mails, _prize_package, _item_chunks, _merge_package, _mi_int, _req_int, _quest_tick, _stc_zip_rows, _fi_int, _first_int, _gun_collect_add, _mi_int_first, _mi_str, _new_gun_row, _split_ids
from .common import (_ensure_plain_ack, _arg_int, _package, _grant_package,
                     mails_content, _client_mails, _game_config_int, _stc_objs,
                     _mail_time_open, _prize_all_row, BASE, STC_DIR,
                     add_commander_experience)
from .battle import (BATTLE_AP_SPOT_TYPES, _BATTLE, _battle_l1_record, _battle_mirror_moves,
                     _battle_mirror_rows, _battle_settle_log, _map_spot_routes,
                     _clear_enemy_fields, _note_pending_surround, _project_unit_spot_health,
                     _save_battle_state, _spot_has_enemy_units, _spot_has_friendly_residents,
                     _swap_spot_teams, _unit_spot_health,
                     _guard_wire_rows, _contact_stage, _contact_matches, _enemy_phase,
                     _CONTACT_ERROR)
from . import battle, battle_field as field
from . import breakout, event_routes, minigame_t2, roast_event, rogue_card, zlsr_event
from .zlsr_event import (action as _zlsr_action, deployment as _zlsr_deployment,
                         entry as _zlsr_entry, mini_finish as _zlsr_mini_finish,
                         replay as _zlsr_replay, start as _zlsr_start)
_DEFAULT_MAP_SPOT_ROUTES = _map_spot_routes


# ---------------------------------------------------------------- 任务胜负/结算（CBT-01..06）
#
# 数据口径（客户端 STC 表，服务端 data/stc 有同名副本）：
#   5016 StcMission                    —— 任务行：exp_parameter / win_spot_id /
#                                        win_type / win_step / lose_type /
#                                        turn_limit / expect_* / medal_type_silver。
#   5073 StcMission_win_type_config    —— win_type / lose_type / medal_type_silver
#                                        的条件行：type + arguments。已实证：
#                                          1402 keepTurn      args=回合数
#                                          1404 saveHostage   args=人质数
#                                          1303 captureSpot   args="spot:count"
#                                          1407 loseSpot      args="spot:count"
#                                          2302 lostTeamNum   args=梯队数
#                                        其余（1101/1106/1205/2403/2406…）含义未校准，
#                                        服务端不单独判负，交给客户端 CheckWinType*。
#   5106 StcMission_win_step_control   —— win_step 链。字符串格式尚未解出
#                                        （docs/M5.5_spotaction_breakthrough.md 续九），
#                                        本批只把它作为「启用胜负判定」的开关。
#   5158 StcFight_success_condition    —— 卓越评级阈值。映射未校准，先不用。
#
# 结果对象取键/类型来自 GameData::AnalysisMissionResult(0x2120f18) 反汇编：
#   win  : rank / user_exp / turn / enemydie_num = string；medal4 = bool；
#          gundie_num / mysquad_die_num / sangvisdie_num / type5_score = int；
#          win_type_ids = int[]（MissionResult::LoadWinTypes 0x2a71300）。
#   lose : user_exp = int（与 win 不同！）；turn / enemydie_num = string。
#   类型给错会抛 "Instance of JsonData doesn't hold a string/int"（crashlog 实证）。
_MISSION_INDEX = None
_MISSION_INDEX_SRC = None
_WIN_TYPE_INDEX = None
_WIN_TYPE_INDEX_SRC = None
_WIN_STEP_INDEX = None
_WIN_STEP_INDEX_SRC = None
# 最近一次已结算结果：客户端在 battleFinish/accountMission 之间可能重复发结算
# （同一次胜利会先由 battleFinish 触发，再被 accountMission 追一次）。缓存住
# 结果，避免第二次把已经清空的战斗态误判成「无梯队 = 失败」。
# uid 一并缓存：多账号/多会话共用一个进程时，只允许同一 uid 回放。
_LAST_MISSION_RESULT = {"uid": "", "mission_id": 0, "kind": "", "payload": None}


def _file_table_index(name, columns_key="columns"):
    """data/stc/<name>.json → {首列字符串: {列名: 值}}（mtime 变化时重建）。"""
    try:
        table = stc(name)
    except (OSError, TypeError, ValueError):
        return {}
    if not isinstance(table, dict):
        return {}
    # data/stc/<id>.json 大多只有 rows（列名在 _table_meta.json）；少数表
    # （如 5005 的派生文件）自带 columns。两处都查一遍。
    cols = table.get(columns_key) or []
    if not cols:
        cols = (_table_meta().get(str(name)) or {}).get("columns") or []
    idx = {}
    for row in table.get("rows") or []:
        if not row:
            continue
        idx[str(row[0])] = {cols[i]: row[i]
                            for i in range(min(len(cols), len(row)))}
    return idx


def _mission_index():
    """5016 任务行索引（mission_id → 列名/值）。"""
    global _MISSION_INDEX, _MISSION_INDEX_SRC
    src = stc("5016")
    if src is not _MISSION_INDEX_SRC:
        _MISSION_INDEX = _file_table_index("5016")
        _MISSION_INDEX_SRC = src
    return _MISSION_INDEX or {}


def _mission_row(mid):
    """5016 任务行（列名→值）；查不到回 None。"""
    return _mission_index().get(str(mid))


def _win_type_row(config_id):
    """5073 胜利/失败条件行（id → 列名/值）；查不到回 None。"""
    global _WIN_TYPE_INDEX, _WIN_TYPE_INDEX_SRC
    src = stc("5073")
    if src is not _WIN_TYPE_INDEX_SRC:
        _WIN_TYPE_INDEX = _file_table_index("5073")
        _WIN_TYPE_INDEX_SRC = src
    return (_WIN_TYPE_INDEX or {}).get(str(config_id))


def _win_step_row(step_id):
    """5106 win_step 链行（本批只留作查表入口，格式未解，暂不参与判定）。"""
    global _WIN_STEP_INDEX, _WIN_STEP_INDEX_SRC
    src = stc("5106")
    if src is not _WIN_STEP_INDEX_SRC:
        _WIN_STEP_INDEX = _file_table_index("5106")
        _WIN_STEP_INDEX_SRC = src
    return (_WIN_STEP_INDEX or {}).get(str(step_id))




def _mission_win_type_enabled():
    """5073 条件求值开关（默认启用；GF_MISSION_WIN_TYPE=0 回退旧的硬编码分支）。"""
    return os.environ.get("GF_MISSION_WIN_TYPE", "1") != "0"


def _mission_rank_rule():
    """评级规则开关。默认 heuristic；本档没有 5158 阈值表公式（battle §3.1）。"""
    return os.environ.get("GF_RANK_RULE", "heuristic").strip().lower()


# 5073 求值器的边界日志（同 type+direction 只打一次，避免每回合刷屏）。
_WIN_TYPE_BOUNDARY_LOGGED = set()
_HOSTAGE_SOURCE_LOGGED = False


def _log_win_type_boundary(typ, direction):
    key = (int(typ), str(direction))
    if key in _WIN_TYPE_BOUNDARY_LOGGED:
        return
    _WIN_TYPE_BOUNDARY_LOGGED.add(key)
    print("[battle] 5073 type=%s (%s): 服务端无数据源 → 未知（胜负判定按"
          "未达成；abortMission 不据此判负）" % (typ, direction), flush=True)


def _split_condition_groups(expr):
    """'a,b|c' → [['a','b'], ['c']]：`|`=OR、`,`=AND。

    与客户端 CheckWinTypeOr(0x22bf8cc) / CheckWinTypeAnd(0x22ceeb0) 一致：
    先按 `|` 拆 OR 组，组内按 `,` 做 AND。
    """
    groups = []
    for group in str(expr or "").split("|"):
        parts = [p.strip() for p in group.split(",") if p.strip()]
        if parts:
            groups.append(parts)
    return groups


def _spot_belong_ok(expr, bel):
    """1101：`spotid[,spotid][|...]`，指定点位 belong==friendly。"""
    def group_ok(items):
        if not items:
            return False
        for item in items:
            if not item.isdigit():
                return False
            if int(bel.get(int(item), 0)) != 1:
                return False
        return True

    groups = _split_condition_groups(expr)
    return bool(groups) and any(group_ok(g) for g in groups)


def _spot_type_num_ok(expr, spots, bel):
    """1103：`spotType:num[,spotType:num][|...]`，每类 friendly 点位数 ≥ num。"""
    def group_ok(items):
        if not items:
            return False
        for item in items:
            m = re.match(r"^\s*(\d+)\s*:\s*(\d+)\s*$", item)
            if not m:
                return False
            styp, need = int(m.group(1)), int(m.group(2))
            if need <= 0:
                return False
            have = sum(1 for sid, b, typ, _r, _e, _p in spots
                       if int(typ) == styp
                       and int(bel.get(int(sid), int(b))) == 1)
            if have < need:
                return False
        return True

    groups = _split_condition_groups(expr)
    return bool(groups) and any(group_ok(g) for g in groups)


def _defeat_enemy_ok(expr):
    """1303/1306：`enemyTeamId[:count][,...][|...]`，指定敌队被击破次数 ≥ count。

    与旧 `_mission_capture_ok` 同口径：优先查 `killed_enemy_teams` 计数，
    再把「本场战斗新占领的点位」作为点位 id 口径的兼容兜底（1030 的 '7:1'）。
    1306 与 1303 的区别只是 flags（battle §2.2/§7.3），参数结构相同。
    """
    killed = [int(x) for x in (_BATTLE.get("killed_enemy_teams") or [])
              if str(x).lstrip("-").isdigit()]
    captured = {int(x) for x in (_BATTLE.get("captured_spots") or [])
                if str(x).lstrip("-").isdigit()}

    def group_ok(items):
        if not items:
            return False
        for item in items:
            m = re.match(r"^\s*(-?\d+)(?:\s*:\s*(\d+))?\s*$", item)
            if not m:
                return False
            target = int(m.group(1))
            need = max(1, int(m.group(2) or 1))
            if killed.count(target) >= need:
                continue
            if target in captured:
                continue
            return False
        return True

    groups = _split_condition_groups(expr)
    return bool(groups) and any(group_ok(g) for g in groups)


def _all_enemy_cleared(mid):
    """1305：本图所有带 enemy_team_id 的点位在 spot_act_info 里已清空。"""
    rows = _battle_spot_act()
    enemy_spots = [int(sid) for sid, _b, _t, _r, eteam, _p in _map_spots(mid)
                   if int(eteam or 0)]
    if not rows or not enemy_spots:
        return False
    by_spot = {}
    for r in rows:
        by_spot.setdefault(int(r.get("spot_id") or 0), []).append(r)
    for sid in enemy_spots:
        rs = by_spot.get(sid)
        if not rs:
            return False
        if any(int(r.get("enemy_team_id") or 0) for r in rs):
            return False
    return True


def _win_type_check(wr, direction="win", mid=0):
    """单条 5073 行求值 → True / False / None（三态）。

    · True  = 条件已达成；
    · False = 条件明确未达成（含参数非法）；
    · None  = 类型已识别但服务端没有数据源，或 5073 行缺失（未知）。
    None 只给 mission_abort 用来区分「未知」与「未达成」；胜负判定本身仍把
    None 当 False（不得误判胜利/失败）。
    """
    global _HOSTAGE_SOURCE_LOGGED
    if not wr:
        return None
    typ = _mi_int(wr, "type")
    args = _mi_str(wr, "arguments")
    spots = _map_spots(mid) if mid else []
    bel = _battle_belong() if mid else {}
    if typ == 1101:
        return _spot_belong_ok(args, bel)
    if typ == 1102:
        need_type = _first_int(args)
        if need_type <= 0:
            return False
        ids = [int(sid) for sid, _b, t, _r, _e, _p in spots
               if int(t) == need_type]
        return bool(ids) and all(int(bel.get(s, 0)) == 1 for s in ids)
    if typ == 1103:
        return _spot_type_num_ok(args, spots, bel)
    if typ == 1106:
        need = _first_int(args)
        if need <= 0:
            return False
        have = sum(1 for sid, b, _t, _r, _e, _p in spots
                   if int(bel.get(int(sid), int(b))) == 1)
        return have >= need
    if typ in (1205, 1207):
        # 1205/1207 = 建筑达成（args=`building_id:阈值[,…]`）。
        # 本轮实证（旧注释把它当「守军敌队 id」是错的）：
        #   5073 里 1207 的全部参数 —— 331402/331403/361404/362505/362606/
        #   335503/335603/331905/331906 —— 逐个都能在 map_buildings.json 的
        #   **building_id** 里查到（如 331402 → 图 10307 / 点位 80084），
        #   既不在 5002 的点位集合里（61,294 个 spot 全表查无），也不是
        #   7 位敌队 id；5015 该族 is_destroy 全 '0' ⇒ 不是「摧毁」。
        #   1205 同族（335403/335501/335502 同样是 building_id，阈值恒 0）。
        # 判定：建筑所在点位归我方 ⇒ 该建筑达成。阈值（0/1/2/4）的精确
        # 含义无数据可断，按「该建筑守军被清掉」这一最直接的可观测状态算，
        # 不拿它当次数——否则阈值 4 的关（335603:4）永远结不了算。
        # 本图没有这个建筑（活动图数据裁剪）→ 该组不计入；一组都没有 ⇒
        # 回到三态口径记 None，不猜。
        groups = _split_condition_groups(args)
        if not groups:
            return False
        builds = _mission_buildings(mid) if mid else {}
        by_bid = {}
        for sid, info in (builds or {}).items():
            try:
                bid = int((info or {}).get("building_id") or 0)
                sid = int(sid or 0)
            except (TypeError, ValueError):
                continue
            if bid and sid:
                by_bid.setdefault(bid, []).append(sid)
        bel = _battle_belong() if mid else {}
        results = []
        for grp in groups:
            oks = []
            for item in grp:
                m = re.match(r"^\s*(-?\d+)(?:\s*:\s*(\d+))?\s*$", item)
                if not m:
                    continue
                spots_of_bid = by_bid.get(int(m.group(1))) or []
                if not spots_of_bid:
                    continue          # 本图没有这栋建筑：这一组不算数
                oks.append(all(int(bel.get(s, 0)) == 1
                               for s in spots_of_bid))
            if oks:
                results.append(all(oks))
        if not results:
            _log_win_type_boundary(typ, direction)
            return None
        return any(results)
    if typ == 1301:
        need = _first_int(args)
        return need > 0 and _battle_enemy_kills() >= need
    if typ in (1303, 1306):
        if _defeat_enemy_ok(args):
            return True
        # 零态潮汐三张 1303 图的唯一目标不在 5002 初始敌队。与缺人质的 1404 同口径，
        # 仅在确已击破全部初始实例且场上无残敌时兜底，不能凭上报的击杀数判胜。
        if (direction == "win" and typ == 1303 and re.fullmatch(r"[1-9][0-9]*:1", args)
                and _mi_int(_mission_row(mid), "campaign") == -78):
            guards = {r[0]: r[4] for r in spots if r[4]}
            return (bool(guards) and _first_int(args) not in guards.values()
                    and guards.keys() <= set(_BATTLE.get("ach_killed_enemy_iids") or [])
                    and _all_enemy_cleared(mid)
                    and not any(_mi_int(r, "enemy_team_id") for r in _battle_spot_act()))
        return False
    if typ == 1305:
        return _all_enemy_cleared(mid)
    if typ == 1304:
        # 1304 = 「不伤害伊莱莎的情况下控制海星（占领指挥部）」组合语义
        # （5073.json 全表仅 1 行 9130910，args='9130901,91443'）。样本不足、
        # 「存活 + 占领」组合未校准 → 保守跳过：返回 None 交给客户端自己判。
        _log_win_type_boundary(typ, direction)
        return None
    if typ == 1309:
        # 1309 = 「引导指定队伍到达指定点位」位置检查（5073.json 49 行，args=
        # `队伍id,点位id`、分号分隔多组，如 6430201='6430201,62247;6430202,62249'；
        # 文案实证 mission_win_type_config-19130500「吸引叶戈尔到达上方雷达点」；
        # 旧兜底注释把 1309 归 CheckAllEnemySpot 是错的——「清空敌人」是 1305
        # 语义）。判定：队伍 A 位于点位 B → 达成。A 先查 5061（_ally_team_cfg）：
        # 命中（友军 NPC）→ 查 _BATTLE['ally_instances'] 友军位置账本
        # （_build_ally_state 建账、友军 AI 移动实时同步）；不命中（5035 敌队
        # /boss，如 9130501）→ 服务端没有敌方位置账本（enemyTurnMove 不落账），
        # 返回 None，绝不拿静态 5002.enemy_team_id 或 killed_enemy_teams 代替
        # 位置判定；5061 有行但账本无实例（未部署/不上报，如 43130001 等）→
        # None 而不是 False（1404 先例：不把「还没走到」判负，交给客户端）。
        pairs = []
        for grp in str(args or "").split(";"):
            parts = [p.strip() for p in grp.split(",") if p.strip()]
            if not parts:
                continue
            if len(parts) != 2 or not all(p.isdigit() for p in parts):
                # 参数形态与实证的「队伍id,点位id」不符 → 按 docstring 口径
                # 「False = 条件明确未达成（含参数非法）」
                return False
            pairs.append((int(parts[0]), int(parts[1])))
        if not pairs:
            return False
        spot_ids = set()
        for s in spots:
            try:
                sid = int(s[0] or 0)
                if sid:
                    spot_ids.add(sid)
            except (TypeError, ValueError, IndexError):
                continue
        results = []
        for team_id, spot_id in pairs:
            # 点位 B 不在本图 map_spots（5073 的 48 个 distinct B 全部命中
            # spot_id；mid 缺失/缺表时 spots 为空）→ 数据源缺失，未知
            if spot_id not in spot_ids:
                results.append(None)
                continue
            # 队伍 A 不在 5061（敌队模板/数据裁剪 id，如 9040101 等 7 个）→
            # 无位置账本，未知，不猜
            if not _ally_team_cfg(team_id):
                results.append(None)
                continue
            seen_inst = False
            on_spot = False
            for inst in _BATTLE.get("ally_instances") or []:
                try:
                    if int(inst.get("ally_team_id") or 0) != team_id:
                        continue
                    seen_inst = True
                    if int(inst.get("spot_id") or 0) == spot_id:
                        on_spot = True
                        break
                except (TypeError, ValueError):
                    continue
            if not seen_inst:
                # 5061 有行但 ally_instances 无实例（未部署/不上报）→ 未知
                results.append(None)
                continue
            results.append(on_spot)
        # 组间 AND 三值聚合（与 _win_type_eval3 同口径）：任一 False → False；
        # 否则任一 None → None；全 True → True
        if False in results:
            return False
        if None in results:
            _log_win_type_boundary(typ, direction)
            return None
        return True
    if typ == 1401:
        need = _first_int(args)
        return need > 0 and _battle_turn() <= need
    if typ == 1402:
        need = _first_int(args)
        return need > 0 and _battle_turn() >= need
    if typ == 1404:
        # 1404 = CanSaveHostage：MissionAction+0xcc（hasSaveHostageNum）≥ N。
        # 数据源优先级：
        #   1) Mission/saveHostage 上报（mission_save_hostage 置
        #      hostage_reported）—— 实机 0 次调用，仍是主口径；
        #   2) 静态 5002.hostage_info + 我方单位占位（_static_hostages_saved）：
        #      这次把 hostage_info 投影进 spot_act_info 后，客户端会显示人质，
        #      我方站上人质点即视为已救（覆盖 12-3 与 25 个活动奖励关）；
        #   3) 本图没有任何 hostage_info（如 11921/11928/11933）：1404 没有
        #      可解释的数据源，若敌人已全部清空则按关卡完成处理；否则未知。
        # 未救满时返回 None（未知）而不是 False：不把「还没走到人质点」的
        # 撤退判负（12-3 等客户端自己判胜的场景），也不伪造胜利。
        need = _first_int(args)
        if need <= 0:
            return False
        if _BATTLE.get("hostage_reported"):
            return len(set(_battle_hostages())) >= need
        saved = _static_hostages_saved(mid)
        if len(saved) >= need:
            return True
        static_hostages = _map_hostages(mid)
        if not static_hostages and _all_enemy_cleared(mid):
            return True
        if not _HOSTAGE_SOURCE_LOGGED:
            _HOSTAGE_SOURCE_LOGGED = True
            print("[battle] 5073 1404: 尚未收到 Mission/saveHostage 上报，"
                  "静态人质点已救 %d/%d（本图 %d 个），返回未知"
                  "（不判负，交给客户端）"
                  % (len(saved), need, len(static_hostages)), flush=True)
        return None
    if typ == 1405:
        # 1405 = CheckSupplyLineTurn（battle_research §2.2，0x22c00cc）：
        # 「补给线回合 ≥ N」，N = args。补给线回合是 MissionAction+0xd0 的
        # **独立计数器**（ctor 0x295c1c4 按 defend_line_start_turn 计算，
        # tools/_mact_dis.txt:919-935），不是原始 turn。
        # 服务端没有该值的来源 → 返回 None（未知）；绝不能用 _battle_turn()
        # 代替（10138 args=1 会在 turn=1 提前结算胜利并发经验）。
        # 注：5073 1405 的 args 与 5016.expect_defend_line_turn **不一致**
        # （21 个引用任务中 10 个不同，如 10138 1 vs 3、10334 3 vs 0），
        # 该列不是判定来源，不要引用。
        # lose_type 实测不含 1405；若将来出现，方向语义未校准，返回未知，
        # 不得因此判负。
        if direction == "lose":
            return None
        need = _first_int(args)
        if need <= 0:
            return False
        cnt = _battle_supply_line_turn()
        if cnt is None:
            _log_win_type_boundary(typ, direction)
            return None
        return cnt >= need
    if typ == 2302:
        # 2302 只作为银牌条件出现（CheckDefeatAllEnemyNumMore）；lose_type
        # 里没有它（battle §7.1），direction=lose 时显式忽略。
        if direction == "lose":
            return False
        return _battle_enemy_kills() <= max(0, _first_int(args))
    # 1205/1206/1208（建筑：1207 已按保守跳过单列，见上；1205/1206 的 ':0'
    # 疑似摧毁类语义，需 is_destroy 状态源，未取证）、1406/1407（5031
    # 特殊点位实例）、1408-1410（队伍/道具）、2204/2403/2406 及所有未知
    # type：服务端没有数据源，返回 None，由调用方决定「不判胜/不判负」；
    # 绝不当成条件已达成。1404/1405 在无数据源时同样走 None（见上）。
    _log_win_type_boundary(typ, direction)
    return None


def _win_type_eval3(expr, direction="win", mid=0):
    """5016 条件串的三态求值 → True / False / None。

    `|`=OR、`,`=AND（客户端 CheckAllWinType 0x22b5ecc 三个调用共用同一套
    5073 语义）。组内任一 False → 组 False；否则任一 None → 组 None；
    全 True → 组 True。整串任一 True → True；否则任一 None → None；
    否则 False。None = 至少一个引用无法判定（5073 缺行/无数据源）。
    """
    mid = int(mid or _BATTLE.get("mission_id") or 0)
    groups = _split_condition_groups(expr)
    if not groups:
        return False
    unknown = False
    for group in groups:
        ok = True
        group_unknown = False
        for token in group:
            wr = _win_type_row(token)
            if not wr:
                group_unknown = True
                continue
            v = _win_type_check(wr, direction, mid)
            if v is False:
                ok = False
                break
            if v is None:
                group_unknown = True
        if ok and not group_unknown:
            return True
        if ok and group_unknown:
            unknown = True
    return None if unknown else False


def _win_type_eval(expr, direction="win", mid=0):
    """布尔包装：None（未知/无数据源）按 False 处理，供胜负判定使用。"""
    return _win_type_eval3(expr, direction, mid) is True


def _mission_capture_ok(config_id):
    """5073 里 1303 captureSpot 类条件是否达成（保留旧入口）。

    参数 "9120301:1" 在 12-3（mission 117）里 **9120301 是敌队 id**
    （STC 5002 点位 90128 的 enemy_team_id），不是点位 id；1030 的 "7:1"
    也可能是敌队/点位。两种口径都查：
      · 已消灭敌队列表 _BATTLE["killed_enemy_teams"] 里的计数 ≥ args 第二段；
      · 点位归属已变我方（captureHQ 类）。
    """
    wr = _win_type_row(config_id)
    if not wr:
        return False
    return _defeat_enemy_ok(_mi_str(wr, "arguments"))


def _battle_turn():
    return max(1, _mi_int(_BATTLE, "turn", 1))


def _battle_hostages():
    h = _BATTLE.get("hostages") or []
    return h if isinstance(h, list) else []


def _static_hostages_saved(mid):
    """未收到 saveHostage 上报时，按静态 5002.hostage_info + 我方单位占位推断。

    5002 第 17 列 hostage_info（'hostage_id,hostage_hp'）由
    tools/gen_mission_battle_tables.py 投影到 map_spots_extra.json，并由
    _spot_hostage_fields 写进每条 spot_act_info 行。客户端
    CheckStartMissionEnemyData / SpotAction::UpdateInfo 从行内 hostage_*
    拿到人质；本函数把「该人质点上有我方梯队/铁血/机甲/友军」视为已救。
    这条兜底只覆盖 Mission/saveHostage 未上报的情况（实机该路由 0 次调用），
    不替代客户端上报的主路径。
    """
    spots = _map_hostages(mid)
    if not spots:
        return set()
    valid = set(spots.values())
    saved = set()
    for x in _battle_hostages():
        try:
            if int(x) in valid:
                saved.add(int(x))
        except (TypeError, ValueError):
            continue
    hs = _BATTLE.setdefault("hostages", [])
    if not isinstance(hs, list):
        hs = _BATTLE["hostages"] = []
    for row in _battle_spot_act():
        try:
            sid = int(row.get("spot_id") or 0)
        except (TypeError, ValueError):
            continue
        hid = spots.get(sid)
        if not hid:
            continue
        if (int(row.get("team_id") or 0)
                or int(row.get("sangvis_team_id") or 0)
                or int(row.get("vehicle_with_user_id") or 0)
                or row.get("ally_instance_ids")
                or row.get("squad_instance_ids")):
            saved.add(hid)
            # 记进账本：队伍随后离开人质点时不清零（否则 abortMission 时
            # 再判 1404 会退回 None，首胜奖励仍然漏发）。
            if hid not in hs:
                hs.append(hid)
    return saved


def _battle_supply_line_turn():
    """客户端 `MissionAction+0xd0` 补给线回合计数器（CheckSupplyLineTurn 0x22c00cc）。

    MissionAction..ctor（tools/_mact_dis.txt:919-935）读 JSON 键
    `defend_line_start_turn`（docs/M5.5_spotaction_breakthrough.md:471 同键）：
      start == 0 → 计数器 = 0；否则 计数器 = turn - start（写入 +0xd0）。
    服务端目前**没有该值的来源**（5016 无此列、请求体未实抓），因此
    `_BATTLE['defend_line_start_turn']` 未注入时返回 None（未知）：
    1405 不得用原始 turn 代替计数器结算（那会提前结算 10138 等关卡）。
    将来若确认了下发/上报途径，把它写进 `_BATTLE` 即可按 ctor 语义生效。
    """
    start = _BATTLE.get("defend_line_start_turn")
    if start is None:
        return None
    try:
        start = int(start)
    except (TypeError, ValueError):
        return None
    if start == 0:
        return 0
    return max(0, _battle_turn() - start)


def _battle_enemy_kills():
    return max(0, _mi_int(_BATTLE, "enemy_kills", 0))


def _battle_lost_teams():
    v = _BATTLE.get("lost_team_ids") or []
    return len(v) if isinstance(v, list) else 0


def _mission_event_score_slots(mid):
    """5016 col80 event_score → (规则id, [槽值str,…]) 或 None（空串/无竖线）。

    格式 "<规则id>|<逗号分隔槽>"（11988 规则 '1'、24 槽；11022 等规则 '0'）。
    部分行尾槽可空/可重复，split(',') 后按位取、空串当 0（侦察定案）。"""
    row = _mission_row(mid) or {}
    raw = _mi_str(row, "event_score").strip()
    if not raw or "|" not in raw:
        return None
    rule, _, rest = raw.partition("|")
    return rule.strip(), [p.strip() for p in rest.split(",")]


def _is_score_mission(mid):
    """积分关：5016 event_score 非空（与客户端 get_ShowScore = event_score
    非空判空同口径，MissionInfo[0x248].StartsWith，侦察 scoringPlan）。"""
    return _mission_event_score_slots(mid) is not None


def _es_slot(slots, i):
    """event_score 第 i 槽 → int（越界/空串/坏值当 0）。"""
    try:
        v = slots[i]
    except IndexError:
        return 0
    try:
        return int(float(v)) if v else 0
    except (TypeError, ValueError):
        return 0


def _es_table(slots, i):
    """event_score 第 i 槽的 'id:分;id:分' 表 → [(id, 分),…]（含负分）。"""
    try:
        raw = slots[i]
    except IndexError:
        return []
    out = []
    for pair in str(raw or "").split(";"):
        pair = pair.strip()
        if not pair or ":" not in pair:
            continue
        k, v = pair.split(":", 1)
        k, v = k.strip(), v.strip()
        if not k.lstrip("-").isdigit() or not v.lstrip("-").isdigit():
            continue
        out.append((int(k), int(v)))
    return out


def _battle_type5_score(mid):
    """积分关计分（本地移植口径，非官方复刻）→ int；非规则1积分关回 None。

    客户端从不解析 event_score 数值（get_ShowScore 只判空；分数全部由服务端
    经 type5_score 下发，DeploymentController.CheckEndlessScore @0x20c5f10
    `missionAction[0xC8] = json['type5_score'].GetInt()`，侦察 scoringPlan
    定案）。官方公式在官方服务端、不可对照；本引擎按 11988 自身槽值锚定：

      score = 100×击杀 + 500×占领点 + max(0, turn_limit−turn)×200
              + (我方无阵亡 ? 1000 : 0) + 槽18 事件分表命中项(±)
      clamp 到 [0, 槽5(=封顶, 11988 为 50000)]

    槽位结构可证（Cmd.StcMission._Pack col80 ↔ MissionInfo[0x248]、槽语义为
    推断★：槽0=基础分、槽5=封顶、槽18='点位/事件id:±分'——11988 的
    800004/800002 与本图点位(97xxx)不重合，通常不触发）。未开战(started=
    False)回 0，防空编队开局即结算刷分。"""
    parsed = _mission_event_score_slots(mid)
    if not parsed:
        return None
    rule, slots = parsed
    if mid in zlsr_event.TRAINING:
        return zlsr_event.score(mid, slots)
    if mid in rogue_card.MAZE:
        return rogue_card.score(mid, slots)
    if rule != "1":
        # 规则 '0'（11022 等 36 行）计分模式未知：不产分，只用于闸门。
        return None
    if not _BATTLE.get("started") and not _BATTLE.get("mission_ally_spots"):
        return 0
    row = _mission_row(mid) or {}
    turn_limit = _mi_int(row, "turn_limit")
    turn = _battle_turn()
    kills = _battle_enemy_kills()
    captured = len(set(int(x) for x in (_BATTLE.get("captured_spots") or [])
                      if str(x).lstrip("-").isdigit())
                   | set(int(x) for x in (_BATTLE.get("ally_captured_spots") or [])
                         if str(x).lstrip("-").isdigit()))
    deaths = (max(0, _mi_int(_BATTLE, "gundie_num", 0))
              + max(0, _mi_int(_BATTLE, "mysquad_die_num", 0))
              + max(0, _mi_int(_BATTLE, "sangvisdie_num", 0)))
    score = 100 * kills + 500 * captured
    if turn_limit > 0:
        score += max(0, turn_limit - turn) * 200
    if deaths == 0:
        score += 1000
    # 槽18 事件分：id 命中本场占领点/救援人质/移动落点时加（负分即减）。
    hits = (set(int(x) for x in (_BATTLE.get("captured_spots") or [])
                if str(x).lstrip("-").isdigit())
            | set(int(x) for x in (_BATTLE.get("ally_captured_spots") or [])
                  if str(x).lstrip("-").isdigit())
            | set(int(x) for x in (_battle_hostages() or [])
                  if str(x).lstrip("-").isdigit())
            | set(int(r.get("to_spot_id") or 0)
                  for r in _BATTLE.get("move_log") or []
                  if isinstance(r, dict)) - {0})
    for key, val in _es_table(slots, 18):
        if key in hits:
            score += val
    return max(0, min(score, _es_slot(slots, 5) or 50000))


def _refresh_type5_score(mid=None):
    """重算并写 _BATTLE['type5_score']，返回当前账本值（int）。

    非积分关/未知计分规则不写（保持 mission_start 复位的 0）。调用点：
    startTurn/teamMove/battleFinish/startEnemyTurn（回合或战况推进）与
    _settle_mission_win（结算定分）。"""
    mid = int(mid or _BATTLE.get("mission_id") or 0)
    if mid:
        sc = _battle_type5_score(mid)
        if sc is not None:
            _BATTLE["type5_score"] = sc
    return max(0, _mi_int(_BATTLE, "type5_score", 0))


def _battle_ctx(mid, reason=""):
    """当前战斗的结算上下文（rank/经验/结果对象共用）。"""
    return {
        "turn": _battle_turn(),
        "gundie_num": max(0, _mi_int(_BATTLE, "gundie_num", 0)),
        "mysquad_die_num": max(0, _mi_int(_BATTLE, "mysquad_die_num", 0)),
        "sangvisdie_num": max(0, _mi_int(_BATTLE, "sangvisdie_num", 0)),
        "enemydie_num": _battle_enemy_kills(),
        "type5_score": max(0, _mi_int(_BATTLE, "type5_score", 0)),
        # 客户端在 accountMission/battleFinish 里上报的 win_type_ids 优先；
        # 缺省用 5016.win_type 拆分（10820 的 "3,4" 这类多 id 串）。
        "win_type_ids": (event_routes.result_ids() if mid in event_routes.BRANCH else
                         list(_BATTLE.get("req_win_type_ids") or []) or _mission_win_type_ids(mid)),
        "reason": reason,
    }


def _mission_win_type_ids(mid):
    """任务 win_type 串 → int 数组（例：10820 的 '3,4' → [3, 4]）。"""
    row = _mission_row(mid) or {}
    return _split_ids(_mi_str(row, "win_type"))


def _mission_win_check_legacy(win_type):
    """旧硬编码分支（GF_MISSION_WIN_TYPE=0 对照用，默认不走）。"""
    for cid in _split_ids(win_type):
        wr = _win_type_row(cid)
        if not wr:
            continue
        typ = _mi_int(wr, "type")
        args = _mi_str(wr, "arguments")
        if typ == 1402:                       # keepTurn
            need = _first_int(args)
            if need > 0 and _battle_turn() >= need:
                return True, "keepTurn"
        elif typ == 1404:                     # saveHostage
            need = _first_int(args)
            if need > 0 and len(set(_battle_hostages())) >= need:
                return True, "saveHostage"
        elif typ == 1303:                     # captureSpot / 消灭指定敌队
            if _mission_capture_ok(cid):
                return True, "captureSpot"
    return False, ""


def _mission_win_check3(mid):
    """服务端胜利判定 → (True/False/None, reason)。

    规则顺序：
      1. win_spot_id>0：该点位**被占领**即胜 —— 1-1 mission 1 的
         win_spot_id=7、1-1(5) 的 91 都是敌方指挥部。占领口径：
         点位行 belong==1（我方）**且** enemy_team_id==0（守军已清），
         或该点在 `captured_spots`（清敌后由 _battle_capture /
         _settle_spot_capture 写入）。只要该点还有敌队就一律不算占领 ——
        队伍踩上敌方指挥部但守军还在，不能判胜（旧实现只看「该点上有
        我方 team_id」，于是「到达 HQ 就胜利」）。
      2. win_type 非空：按 5073 条件串求值（`|`=OR、`,`=AND，见
         `_win_type_eval3`）。False = 明确未达成；None = 至少一个条件
         无数据源/未知（客户端 CheckWinTypeOr/And 自己会判，服务端不猜）。
      3. win_spot_id==0 且 win_type 为空时才走兜底：turn_limit → 坚持到
         第 N 回合；expect_enemy_die_num → 击杀计数。
    返回 False/None 都不等于失败，只表示服务端没有可判定的胜利条件。
    """
    row = _mission_row(mid)
    if not row:
        return False, ""
    if zlsr_event.low_finish(mid):
        return True, "zlsr"
    if mid in minigame_t2.GROUP and mid not in minigame_t2.DJ:
        return minigame_t2.won(mid), "minigame"
    if mid in rogue_card.MISSIONS:
        return rogue_card.outcome(mid), "rogue_card"
    if mid in event_routes.BRANCH:
        key = event_routes.outcome(mid)
        return bool(key), "branch:" + (key or "")
    if mid in roast_event.MISSIONS:
        return bool(roast_event.outcome(mid, _BATTLE)) and not _mission_lose_check(mid)[0], "roast"
    win_spot = _mi_int_first(row, "win_spot_id")
    if win_spot > 0:
        rows = [r for r in _battle_spot_act()
                if int(r.get("spot_id") or 0) == win_spot]
        # 守军还在 = 没占领：该点任一行 enemy_team_id 非 0 就一律不算占领
        # （「走到敌方指挥部」≠「占领指挥部」）。
        garrison = any(int(r.get("enemy_team_id") or 0) for r in rows)
        owned = any(_spot_row_belong(r.get("belong")) == 1 for r in rows)
        on_spot = any(int(r.get("team_id") or 0) for r in rows)
        captured = win_spot in [int(x) for x in (_BATTLE.get("captured_spots") or [])]
        if not garrison:
            # 占领 = 已在 captured_spots（清敌后由 _battle_capture /
            # _settle_spot_capture 写入），或该点行 belong=1 且我方队伍在点上。
            # 初始就站在 win_spot 上的图（4 张）不能第一回合白送胜利；
            # 只有「战斗中占领」或「从别处走上来的队伍」才算。
            if captured or (owned and on_spot
                            and not _BATTLE.get("win_spot_start_occupied")):
                return True, "captureHQ"
            # 初始就在 win_spot 的守点图：队伍离开后再回来也算达成。
            if owned and on_spot and _BATTLE.get("win_spot_left"):
                return True, "captureHQ"
    win_type = _mi_str(row, "win_type").strip()
    if win_type:
        if not _mission_win_type_enabled():
            # 仅供对照：旧硬编码分支（1402/1404/1303），默认不走。
            return _mission_win_check_legacy(win_type)
        v = _win_type_eval3(win_type, "win", mid)
        if v is True:
            return True, "win_type"
        return (None if v is None else False), ""
    # 只有「没有胜利点位」的任务才用兜底，否则会在 1-1 杀够 3 个敌人就
    # 提前判胜（1-1 的真实条件是占领指挥部 7）。
    if win_spot > 0:
        return False, ""
    # 积分关（event_score 非空，11988 等 102 行）：服务端**不做**回合/击杀
    # 兜底判胜——turn_limit(5)/expect_enemy_die_num(10) 在这类关是计分参数，
    # 不是胜利线；胜利只由结算按钮（Mission/accountMission）产生，abortMission
    # 按撤退处理（侦察 settleButtonPlan 定案：客户端 RefreshText @0x22b9fc8
    # 的按钮可见条件 = win_type=="" 且 missionAction[0xCC]>=missionInfo[0x2E8]，
    # 服务端只需对积分关保持 win_type 原样下发空串）。
    if _is_score_mission(mid):
        return False, ""
    turn_limit = _mi_int(row, "turn_limit")
    if turn_limit > 0 and _battle_turn() >= turn_limit:
        return True, "turn_limit"
    expect_enemy = _mi_int(row, "expect_enemy_die_num")
    # >98 是哨兵（客户端 Lua 热修把它置 0 = 不要求击杀数），不能当胜利线。
    if 0 < expect_enemy <= 98 and _battle_enemy_kills() >= expect_enemy:
        return True, "enemy_die"
    # win_step 字符串格式未解（5106 链），只由客户端判定
    return False, ""


def _mission_win_check(mid):
    """布尔包装（None 按 False）；旧调用方继续用。"""
    ok, reason = _mission_win_check3(mid)
    return ok is True, reason


def _mission_lose_check(mid):
    """服务端失败判定 → (bool, reason)。

    失败条件：我方梯队全灭 / 我方指挥部被占 / lose_type 命中 / 超过 turn_limit。
    expect_hostage_num 不足与人质死亡本批没有可靠数据源（hostage_hp 未接入
    map_spots.json），交给客户端判定（见 unresolved）。
    """
    row = _mission_row(mid)
    if not row:
        return False, ""
    # 最后一队撤退才判负，同点铁血或载具仍可作战。
    # 只有「本来部署过梯队」的关卡才适用（空编队机甲关 had_teams=False）。
    if mid in minigame_t2.GROUP and (_BATTLE.get("mini") or {}).get("failed"):
        return True, "minigame"
    if mid in rogue_card.MISSIONS and (_BATTLE.get(rogue_card.RUN) or {}).get("failed"):
        return True, "rogue_card_loss"
    if (_BATTLE.get("started") and _BATTLE.get("had_teams")
            and not any(_fi_int(r.get(k)) for r in _battle_spot_act() for k in _FIGHTERS)):
        return True, "no_team"
    # 我方指挥部被占：STC 5002 里 type=1 且初始 belong=1 的点位。
    for sid, bel, typ, _route, _enemy, _pkg in _map_spots(mid):
        if int(typ) == 1 and int(bel) == 1:
            if int(_battle_belong().get(int(sid), int(bel))) != 1:
                return True, "hq_lost"
            break
    # lose_type：5073 类型串求值（实测只用到 1409/1407/1406/1402/1306）。
    # 1407 的参数是 5031 StcSpecial_spot_config.id，不是 5002 点位 id；旧实现
    # 把它当点位查归属是误判（battle §7.1）。1406/1407 在服务端没有
    # SpecialSpotAction 数据源，_win_type_eval 返回 False 并打一次边界日志；
    # 2302 不在任何 lose_type 中，direction=lose 时显式忽略。
    lose_type = _mi_str(row, "lose_type").strip()
    if lose_type and _mission_win_type_enabled():
        if _win_type_eval(lose_type, "lose", mid):
            return True, "lose_type"
    # 积分关（event_score 非空）：turn_limit 不判负——11988 的 turn_limit=5
    # 是计分参数（回合越少分越高），超时不是失败线；全灭/失指挥部/lose_type
    # 仍正常判负（上方三个分支不受影响）。
    if _is_score_mission(mid):
        return False, ""
    turn_limit = _mi_int(row, "turn_limit")
    if turn_limit > 0 and _battle_turn() > turn_limit:
        return True, "turn_limit"
    # 灰域探查的战斗点位（500041 等 5031 特殊点）：5016 行里 win_spot_id /
    # win_type / turn_limit 全空，官方语义是「清空该点守军即胜」。没有这条
    # 兜底时代理计划会无限循环 endTurn/startTurn + teamMove（2026-10-28
    # 17:52 实机：剩余 0、已消灭 5、回合 08 仍不结算）。只对带
    # daily_spot_id 的战斗生效，普通关卡行为不变。
    if _BATTLE.get("daily_spot_id"):
        enemies = [sid for sid, _bel, _typ, _nbr, enemy, _pkg
                   in _map_spots(mid) if int(enemy or 0)]
        alive = [r for r in _battle_spot_act()
                 if int(r.get("enemy_team_id") or 0)]
        if enemies and not alive and _battle_enemy_kills() >= len(enemies):
            return True, "daily_enemy_die"
    return False, ""


def _mission_result(mid):
    """当前战斗的整关结果 → ("win"/"lose", ctx) 或 None。

    只对**正在进行的同一张图**生效（mission_id 匹配 + 本场确实开过）。
    空编队/只带 mission_ally_spots 的关卡（11480-11487）也在 mission_start
    置 started=True；这里再对 mission_ally_spots 做一次兜底，胜利分支不再
    单纯依赖「有 team/vehicle 行」。结算过一次后 _finish_battle 会把
    mission_id 清 0，避免重复结算。
    """
    mid = int(mid or _BATTLE.get("mission_id") or 0)
    if not mid:
        return None
    if _mi_int(_BATTLE, "mission_id") != mid:
        return None
    if not _BATTLE.get("started") and not _BATTLE.get("mission_ally_spots"):
        return None
    # 先判胜、再判负：胜利条件已达成时不被 lose_type/全灭等失败线盖掉
    # （同回合既满足 captureHQ 又满足 lose_type 的图，结算按钮/自动结算按胜）。
    if mid in event_routes.BRANCH:
        lost, reason = _mission_lose_check(mid)
        if lost and reason != "turn_limit":
            return "lose", _battle_ctx(mid, reason)
    won, reason = _mission_win_check(mid)
    if won:
        ctx = _battle_ctx(mid, reason)
        if mid in roast_event.MISSIONS:
            ctx["win_type_ids"] = list(roast_event.outcome(mid, _BATTLE))
        return "win", ctx
    lost, reason = _mission_lose_check(mid)
    if lost:
        return "lose", _battle_ctx(mid, reason)
    return None


# ---- 经验/评级 ----------------------------------------------------------
# 枪经验表 gun_exp_info 的 exp 列是**本级所需经验**（不是累计值）：
#   lv1=100 → 到 2 级需要 100 累计；lv2=200 → 到 3 级再 200。
# 实测 L1 样本：lv70 最低 704400 = Σ(lv1..69)；lv100 = 3263300；lv110 = 5263300，
# 与 Σ 逐项吻合（最后一档 lv120 的 exp=0 是占位，累计上限 30283300）。
# 故等级 = 1 + 已吃完的档数（cum <= 总经验），上限 120。
def _gun_level_by_exp(exp):
    """枪经验 → 等级（gun_exp_info 累计表，1..120）。"""
    try:
        total = max(0, int(exp))
    except (TypeError, ValueError):
        total = 0
    lv = 1
    cum = 0
    for r in _stc_objs("gun_exp_info"):
        try:
            step = int(r.get("exp") or 0)
            cur_lv = int(r.get("lv") or 0)
        except (TypeError, ValueError):
            continue
        if step <= 0:
            continue
        nxt = cum + step
        if nxt > total:
            break
        cum = nxt
        lv = max(lv, cur_lv + 1)
    return min(120, max(1, lv))


def _mission_exp_multiplier():
    """心智升级双倍经验事件是否生效 → 1/2（game_config mindupdate_exp_double）。

    event_info 里没有对应 code 时按 1 倍；不把 game_config 的常量 2 无条件
    套到所有任务上（那会让所有经验凭空翻倍）。
    """
    now = state.now()
    evs = l1().get("event_info") or {}
    if isinstance(evs, dict):
        evs = list(evs.values())
    for ev in evs if isinstance(evs, list) else []:
        if not isinstance(ev, dict):
            continue
        code = str(ev.get("code") or "").lower()
        if "mindupdate" not in code or "double" not in code:
            continue
        try:
            start = int(ev.get("start_time") or 0)
            end = int(ev.get("end_time") or 0)
        except (TypeError, ValueError):
            continue
        if start <= now <= end:
            return max(1, _game_config_int("mindupdate_exp_double", 2))
    return 1


def _free_exp_cap(d):
    """全局经验（item 507）存储上限 = 设施 204（资料桌）当前等级 parameter_1。

    依据：`Data::GetMaxGlobalExp(0x21a5ebc)` 反汇编 `mov w0,#0xcc`(204) →
    `Data::GetEstablishWithType` → 当前等级行 `parameter_1` → `Convert::ToInt32`，
    **没有 ×10000**（battle_research §6.5）。204 的 parameter_1：
    lv0=360000、lv10=1920000。202/203/304 不参与该上限，30410 不应加入。
    """
    try:
        return int(_establish_param(d, 204, 1) or 0)
    except (TypeError, ValueError):
        return 0


def _free_exp_amount(user_exp):
    """全局经验收益 = 指挥官经验 × game_config auto_mission_exp%（本档 50%）。"""
    pct = _game_config_int("auto_mission_exp", 50)
    try:
        return max(0, int(int(user_exp) * pct / 100))
    except (TypeError, ValueError):
        return 0


def _add_free_exp(d, amount):
    """把全局经验记进 item 507（受设施 204 上限约束），返回实加值。"""
    amount = max(0, int(amount or 0))
    if not amount:
        return 0
    cap = _free_exp_cap(d)
    have = _item_number(d, 507)
    add = amount
    if cap > 0 and have + add > cap:
        add = max(0, cap - have)
    if add:
        state.add_item(d, 507, add)
    return add


# ---- A 节经验公式（docs/BATTLE_EXP_AMMO_TIMING_SPEC.md §A，2026-12-14）----
# 官方公式逐把枪计算：基础经验 × 队长 × MVP × 衰减 × 编制 × 誓约。
# 常量集中在此；GF_GUN_EXP_* 环境变量只作对照/回滚，默认严格按规格值。
GUN_EXP_BASE_MULT = 10          # A1：5016.exp_parameter × 10（1-1 = 120）
GUN_EXP_LEADER_BONUS = 1.2      # A1：队长加成（队长字段待 P0 确认，见 _battle_leader_gun_id）
GUN_EXP_MVP_BONUS = 1.3         # A1：battleFinish.mvp 指定的那把枪
GUN_EXP_OATH_BONUS = 2.0        # A1：L1 gun_with_user_info.soul_bond == 1（已誓约）
GUN_EXP_OVER_40_FLAT = 10       # A1：超出衰减等级 ≥40 → 本场固定 10（不再乘系数）
GUN_EXP_DECAY_TIERS = ((30, 0.2), (20, 0.4), (10, 0.6), (0, 0.8))
# A2 满级上限：MOD0=100 / MOD1=110 / MOD2=115 / MOD3=120。
# 依据：本次 L1 实测各 MOD 最高等级 mod0=100(24 把)、mod1=104(2)、mod2=115(11)、
# mod3=120(31)，与官方 MOD 等级上限一致；规格只写了 110/120，这里补 115 档。
GUN_LEVEL_CAP_BY_MOD = {0: 100, 1: 110, 2: 115, 3: 120}
# A3 指挥官经验逐关官方值（GFwiki 章节表；5016 无此列，9 章后无公开数据）。
# key = (campaign, sub, if_emergency)；1-1E = (1, 1, 1)（5016 mission 11 实测）。
COMMANDER_EXP_BY_STAGE = {
    (1, 1, 0): 50,
    (1, 2, 0): 450,
    (1, 3, 0): 500,
    (1, 4, 0): 550,
    (1, 5, 0): 500,
    (1, 6, 0): 700,
    (1, 1, 1): 800,
}


def _env_float(name, default):
    """环境变量浮点覆盖（解析失败回默认值）。"""
    try:
        raw = (os.environ.get(name) or "").strip()
        return float(raw) if raw else float(default)
    except (TypeError, ValueError):
        return float(default)


def _establish_param_float(d, est_type, idx, pos=0):
    """设施表参数按 float 读取（202/203 的 parameter_1 有 '4.5' 这种小数）。

    defense._param_int 只认 isdigit()，会把这些行判成缺值；A2 的 202/203
    折算比例必须用 float 口径，所以在战斗域单独读同一张静态表。
    口径与 `_establish_param` 一致：L1 outhouse_establish_info 当前等级 →
    furniture_establish_info 对应 (establish_type, establish_lv) 行。
    """
    lv = None
    l1_row = None
    for r in d.get("outhouse_establish_info") or []:
        if not isinstance(r, dict):
            continue
        try:
            if int(r.get("establish_type") or 0) == int(est_type):
                l1_row = r
                lv = int(r.get("establish_lv") or 0)
                break
        except (TypeError, ValueError):
            continue
    if lv is not None:
        for r in _stc_objs("furniture_establish_info"):
            if not isinstance(r, dict):
                continue
            try:
                if (int(r.get("establish_type") or 0) == int(est_type)
                        and int(r.get("establish_lv") or 0) == lv):
                    parts = str(r.get("parameter_%d" % idx) or "").split(",")
                    if pos < len(parts):
                        return float(parts[pos].strip())
                    break
            except (TypeError, ValueError):
                continue
    # 静态表缺行：退回 L1 行自带的同口径参数（官方服按等级写好的值）。
    if l1_row is not None:
        parts = str(l1_row.get("parameter_%d" % idx) or "").split(",")
        if pos < len(parts):
            try:
                return float(parts[pos].strip())
            except (TypeError, ValueError):
                pass
    return None


def _free_exp_rate(d, is_full):
    """A2 全局经验折算比例：满级 203 / 未满级 202 的 parameter_1 / 100。

    表缺失时回退到旧口径（202 用 game_config auto_mission_exp，203 用 100%），
    并打印 fallback 日志；正常存档（202=lv10/20%、203=lv10/100%）不会走到。
    """
    est = 203 if is_full else 202
    pct = _establish_param_float(d, est, 1)
    if pct is None:
        pct = 100.0 if is_full else float(
            _game_config_int("auto_mission_exp", 50))
        print("[battle] free exp rate fallback est=%s pct=%s" % (est, pct),
              flush=True)
    return max(0.0, float(pct) / 100.0)


def _gun_level_cap(gun):
    """A2 满级判定用的当前等级上限（MOD 0/1/2/3 → 100/110/115/120）。"""
    mod = _mi_int(gun, "if_modification")
    if mod >= 3:
        return 120
    return GUN_LEVEL_CAP_BY_MOD.get(mod, 100)


def _gun_battle_level(gun):
    """枪当前等级：L1 gun_level 优先，缺失时按 gun_exp 累计表反推。"""
    lv = _mi_int(gun, "gun_level")
    if lv > 0:
        return lv
    return _gun_level_by_exp(_mi_int(gun, "gun_exp"))


def _mission_decay_level(row):
    """A1 关卡衰减等级 D + 取值列名（查不到时 D=0 / 'none'）。

    首选 5016.recommend_gun_level（1-1=3、1-2=5…；语义最直接）。规格把
    difficulty_recommend 也列为候选列，P0 未定；这里只在首选列缺失时取
    difficulty_recommend 首段的第二个整数（如 1-1 的 '200,1' → 1），并
    在日志里标出实际来源。
    """
    d = _mi_int(row, "recommend_gun_level")
    if d > 0:
        return d, "recommend_gun_level"
    raw = _mi_str(row, "difficulty_recommend").strip()
    if raw:
        parts = raw.split(";")[0].split(",")
        if len(parts) >= 2:
            try:
                v = int(float(parts[1].strip()))
            except (TypeError, ValueError):
                v = 0
            if v > 0:
                return v, "difficulty_recommend"
    return 0, "none"


def _gun_decay_factor(level, decay_level):
    """A1 等级衰减系数；返回 None 表示命中「超出 ≥40 → 固定 10」。

    decay_level<=0（5016 两列都缺）时不套衰减也不触发固定 10 —— 没有 D
    就无法判断「超出」，按 1 倍处理并让调用方日志标 fallback。
    """
    if decay_level <= 0:
        return 1.0
    over = max(0, int(level) - int(decay_level))
    if over >= 40:
        return None
    for lo, factor in GUN_EXP_DECAY_TIERS:
        if over >= lo:
            return factor
    return 1.0


def _battle_leader_gun_id(d, gun_ids):
    """A1 队长枪 id（查不到返回 ''，队长加成按 1 处理）。

    现状（审读结论）：battleFinish 实抓 body 只有 spot_id/if_enemy_die/mvp/
    guns[]，L1 gun_with_user_info 的 location 是 1-5 编队槽、position 是
    8-18 另一字段，都不能证明是官方队长标记；docs/re2/battle_research.md
    :474 也记录 L1 没有 leader 字段（SetLastBattleLeaderGun 只记录不乘经验）。
    因此这里只接受**显式**来源：请求里若出现 leader/leader_gun_id（当前
    实抓没有）或 _BATTLE.leader_gun_id。GF_GUN_EXP_LOCATION_LEADER=1 时
    才把 location==1 当队长（P0 对照用开关，默认关闭，因为未证实）。
    """
    ids = {str(x) for x in (gun_ids or [])}
    lid = str(_BATTLE.get("leader_gun_id") or "")
    if lid and lid in ids:
        return lid
    if os.environ.get("GF_GUN_EXP_LOCATION_LEADER", "0") == "1":
        for g in d.get("gun_with_user_info") or []:
            if (str(g.get("id")) in ids
                    and str(g.get("location") or "") == "1"):
                return str(g.get("id"))
    return ""


def _battle_gun_exp(mid, d, gun_ids, mvp=None, base=None):
    """A1+A2：逐把参战枪的 (本场人形经验, 本场全局经验)。

    返回 ({gun_id: {"exp": n, "free": m}}, meta)。meta 带 base/D/来源列/
    队长/MVP，供 battleFinish 日志与验收核对。
    """
    row = _mission_row(mid) or {}
    if base is None:
        base = max(0, _mi_int(row, "exp_parameter") * GUN_EXP_BASE_MULT)
        base = max(0, int(base * _mission_exp_multiplier()))
    decay_level, decay_col = _mission_decay_level(row)
    leader = _battle_leader_gun_id(d, gun_ids)
    mvp = str(int(mvp)) if mvp else ""
    leader_bonus = _env_float("GF_GUN_EXP_LEADER", GUN_EXP_LEADER_BONUS)
    mvp_bonus = _env_float("GF_GUN_EXP_MVP", GUN_EXP_MVP_BONUS)
    oath_bonus = _env_float("GF_GUN_EXP_OATH", GUN_EXP_OATH_BONUS)
    ids = {str(x) for x in (gun_ids or [])}
    out = {}
    for g in d.get("gun_with_user_info") or []:
        gid = str(g.get("id"))
        if gid not in ids:
            continue
        if base <= 0:
            out[gid] = {"exp": 0, "free": 0}
            continue
        level = _gun_battle_level(g)
        decay = _gun_decay_factor(level, decay_level)
        if decay is None:
            # 超出 ≥40：固定 10，不再乘队长/MVP/编制/誓约（A1 原文）。
            exp = GUN_EXP_OVER_40_FLAT
        else:
            number = _mi_int(g, "number", 1)
            if number < 1:
                number = 1
            formation = 0.5 * (number + 1)       # A1：½(编制 + 1)
            oath = oath_bonus if _mi_int(g, "soul_bond") == 1 else 1.0
            value = base * decay * formation * oath
            if leader and gid == leader:
                value *= leader_bonus
            if mvp and gid == mvp:
                value *= mvp_bonus
            # 四舍五入口径未在规格中定义；取 round half up 后落整数。
            exp = int(value + 0.5)
        if exp < 0:
            exp = 0
        rate = _free_exp_rate(d, level >= _gun_level_cap(g))
        out[gid] = {"exp": int(exp), "free": int(exp * rate + 0.5)}
    return out, {
        "base": int(base), "decay_level": int(decay_level),
        "decay_col": decay_col, "leader": leader, "mvp": mvp,
        "count": len(out),
    }


def _commander_exp_value(mid, row, base_fallback):
    """A3 指挥官经验：逐关官方值表命中即用，未命中回退 exp_parameter×10。

    官方值表没有公式（1-5=500 比 1-4=550 低，非单调）；9 章以后 GFwiki
    无数据。fallback 必须是显式日志，不能静默当成官方值。
    """
    try:
        key = (int(row.get("campaign") or 0),
               int(row.get("sub") or 0),
               int(row.get("if_emergency") or 0))
    except (TypeError, ValueError):
        key = (0, 0, 0)
    if key in COMMANDER_EXP_BY_STAGE:
        return COMMANDER_EXP_BY_STAGE[key]
    print("[battle] commander exp fallback mid=%s stage=%s base=%s"
          % (mid, key, base_fallback), flush=True)
    return max(0, int(base_fallback or 0))


def _mission_exp(mid, ctx, mvp=None, gun_ids=None, d=None):
    """整关四种经验：指挥官 / 参战枪 / 参战妖精 / 全局经验（item 507）。

    基数 = 5016.exp_parameter **× 10**（普通战斗）；自动自律另用
    5039.experience（CBT-10）。

    ×10 的依据（2026-11-21 PC 客户端反汇编 + 官方存档交叉验证）：
      · `AutoMissionInfo::GetExpectedTeamExp`(0x18258BA80) 的指令流是
        `cvtdq2ps` → `mulss xmm0, xmm12` → `divss xmm0, xmm1` → 再乘四个
        因子（回合溢出惩罚 `1 - 溢出回合/50`、`(lv+1)*0.5`、1.2/1.0 队长
        加成、额外 buff）。其中 **xmm12 从 0x183940A84 读出的 float 是
        10.0**（`movss xmm12, [rip+0x13b4e5d]`），即官方公式以
        `expRate × 10` 起头。
      · 官方存档交叉验证：`.tmp/acc/l1.json` 8,991 次通关 / 6,350,613
        经验 → 平均 706；`.tmp/dev/l1.json` 12,143 次 / 5,344,369 → 平均
        440。主线 exp_parameter 区间是 12~60，×10 后为 120~600，与实测均值
        同量级；按 ×1 下发只有 12，比实测低两个数量级（纯打 1-1 要 52.9 万
        次才够 162 级）。

    2026-12-14 A 节改口径：
      · user_exp（A3）：逐关官方值表 COMMANDER_EXP_BY_STAGE；
      · gun_exp / per_gun（A1）：给了 d + gun_ids 时逐把枪套
        基础 × 队长 × MVP × 衰减 × 编制 × 誓约，
        per_gun 是 {gun_id: {"exp": n, "free": m}}；
      · free_exp（A2）：per_gun 存在时 = Σ(该枪 exp × 202/203 比例)，
        满级按 203、未满级按 202；否则回退旧 user_exp×50% 口径；
      · fairy_exp 仍用基础值（规格 A 节未改妖精经验）。
    """
    row = _mission_row(mid) or {}
    base = max(0, _mi_int(row, "exp_parameter") * GUN_EXP_BASE_MULT)
    mult = _mission_exp_multiplier()
    base = max(0, int(base * mult))
    user_exp = _commander_exp_value(mid, row, base)
    per_gun = {}
    meta = {}
    if d is not None and gun_ids:
        per_gun, meta = _battle_gun_exp(mid, d, gun_ids, mvp=mvp, base=base)
    if per_gun:
        gun_exp = max(v.get("exp") or 0 for v in per_gun.values())
        free_exp = sum(int(v.get("free") or 0) for v in per_gun.values())
    else:
        gun_exp = base
        free_exp = _free_exp_amount(user_exp)
    return {
        "user_exp": user_exp,
        "gun_exp": gun_exp,
        "fairy_exp": base,
        "free_exp": free_exp,
        # A1 逐枪结果（调用方据此填 add_gun_exp / resp.gun_exp；不发给旧客户端）。
        "per_gun": per_gun,
        "meta": meta,
    }


def _mission_silver_ok(mid, ctx):
    """银星勋章（medal4）是否达成。

    **空串 ≠ 没有银牌条件，而是走默认条件「占领所有据点」**——
    游戏内文本 `MISSIONSELECTION,40111,占领所有据点`、`40110,银星勋章`，
    且 GFwiki 新手提示写明「普通和紧急关卡都有三项成就勋章：通关、占领
    全部据点 和 S级评价，夜战关卡只有通关成就勋章」（2026-11-21 查证）。

    旧实现把空串当「无条件 → False」，导致没有 `medal_type_silver` 的
    关卡（主线 219/259 行）**永远拿不到银星**；而官方 1-1 存档里
    `medal4=1`（`.tmp/acc` 与 `.tmp/dev` 两个账号都是），1-1 的
    `medal_type_silver` 恰好是空串 —— 这就是旧判定的反例。

    非空时按 5073 条件串求值（`,`=AND、`|`=OR）；未知 type 由
    `_win_type_eval` 判 False。
    """
    row = _mission_row(mid) or {}
    if mid == roast_event.WORKSHOP and _BATTLE.get("mission_id") == mid:
        return roast_event.silver(_BATTLE)
    expr = _mi_str(row, "medal_type_silver").strip()
    if expr:
        return _win_type_eval(expr, "medal", mid)
    # 默认银星 = 全图可占领点位都归我方。belong 99/100 是客户端的
    # 隐藏/忽略点（SpotAction 的 BelongHide/BelongIgnore 分支），不参与。
    spots = _map_spots(mid)
    if not spots:
        return False
    bel = _battle_belong()
    for sid, b0, _typ, _route, _enemy, _pkg in spots:
        sid = int(sid)
        if int(b0 or 0) in (99, 100):
            continue
        if _spot_row_belong(bel.get(sid, b0)) != 1:
            return False
    return True


def _mission_rank(mid, ctx):
    """GFL 整关评价：5=S / 4=A / 3=B / 2=C / 1=失败（客户端只显示，不计算）。

    证据（官方 L1 `mission_with_user_info` 2431 行，2026-11-21 复核）：
      · `medal1=1`（已通关）1119 行，其 `bestrank` 恰好全部落在 {3,4,5}；
        `medal1=0` 的 1312 行 `bestrank` 全是 {0,1}（默认值）。
        ⇒ rank 3/4/5 是胜利评价，1 是「未通关/失败」，**方向是 5 最高**。
      · 通关者内分布：5 → 867/1119 (77.5%)、4 → 162 (14.5%)、3 → 90 (8.0%)。
        少前里 S 评价本来就容易拿，这个量级吻合。
      · `rank=5` 的 867 行里 **700 行 `medal4=0`**（80.7%）；`rank=5&medal4=1`
        只 167 行。⇒ **rank 与银牌条件独立**，银牌不能当 S 的必要条件。
        旧实现就是这样写的（注释自述「与 rank 独立」却在实现里当条件），
        导致除 104 个有银牌条件且条件已实现的任务外，几乎永远拿不到 S。

    规则（GF_RANK_RULE=heuristic，5158 是 StcFight_success_condition、
    `score_coef` 49/49 恒为 100，不是 S/A/B 阈值表）：
      · 胜利基础 3；
      · 零阵亡 → 4；
      · 零阵亡 + 回合数 ≤ expect_turn + 击杀数 ≥ expect_enemy_die_num → 5；
      · 阵亡数 > expect_gun_die_num → 2。
    """
    rule = _mission_rank_rule()
    if rule != "heuristic" and ("rank-rule", rule) not in _WIN_TYPE_BOUNDARY_LOGGED:
        _WIN_TYPE_BOUNDARY_LOGGED.add(("rank-rule", rule))
        print("[battle] GF_RANK_RULE=%s 未实现，仍用 heuristic" % rule,
              flush=True)
    row = _mission_row(mid)
    if not row:
        return 3          # 5016 查不到任务行：不给经验评级，保守回银
    gundie = max(0, int(ctx.get("gundie_num") or 0))
    enemydie = max(0, int(ctx.get("enemydie_num") or 0))
    turn = max(1, int(ctx.get("turn") or 1))
    expect_turn = _mi_int(row, "expect_turn")
    expect_enemy = _mi_int(row, "expect_enemy_die_num")
    expect_gun = _mi_int(row, "expect_gun_die_num")
    rank = 3
    if gundie == 0:
        rank = 4
        turn_ok = expect_turn <= 0 or turn <= expect_turn
        # `expect_enemy_die_num > 98` 是哨兵 = 不要求击杀数：客户端 Lua 热修
        # 明写 `if expect_enemy_die_num > 98 then expect_enemy_die_num = 0`
        # （GFLData DeploymentCampaignExplain.lua.txt），界面也不显示击杀要求。
        # 旧实现直接比 `enemydie >= 99`，这类关卡永远拿不到 S。
        enemy_ok = (expect_enemy <= 0 or expect_enemy > 98
                    or enemydie >= expect_enemy)
        # 银牌条件（medal4）与 rank 解耦，不参与评级（见 docstring 证据）。
        if turn_ok and enemy_ok:
            rank = 5
    # `expect_gun_die_num` = 己方**允许**的损失数（GFwiki「损失{0}个以内的
    # 梯队或修理{0}次以内的次数」，LanguageData 30465）：主线 259 行全是 0
    # = 要求「无损失」，不是「不限制」。所以 gundie>0 时确实拿不到 S（上面
    # gundie==0 才进 4/5 分支）；这里只在显式给了更大配额时才额外降级。
    # 官方 L1 里 rank=2 一次都没出现过（通关者只落 3/4/5），所以低于 3 的
    # 情形不强行造出来。
    if expect_gun > 0 and gundie > expect_gun:
        rank = 2
    return rank


def _int_id_list(value):
    """列表/元组 → 合法 int 列表（坏元素跳过；非列表回 []）。

    只收正整数 id：拒绝 bool（True 不是 id 1）、负数、非整型浮点（1.9 不
    截断成 1）、非数字串；整型浮点 1.0 与纯数字串 '007' 按 int 保留。"""
    out = []
    if isinstance(value, (list, tuple)):
        for x in value:
            if isinstance(x, bool):
                continue
            if isinstance(x, int):
                n = x
            elif isinstance(x, float):
                if not math.isfinite(x) or not x.is_integer():
                    continue
                n = int(x)
            elif isinstance(x, str):
                s = x.strip()
                if not s or not s.isascii() or not s.isdecimal():
                    continue
                try:
                    n = int(s)
                except (TypeError, ValueError, OverflowError):
                    continue
            else:
                continue
            if n > 0:
                out.append(n)
    return out


def _report_delta(mid, source):
    # 506 依次读取两个键并覆盖同一展示槽。未获得的品类必须缺席。
    mid = int(mid)
    if 1101 <= mid <= 1103:
        key = "gift_item200001_add"
    elif 1104 <= mid <= 1106:
        key = "item_squadReport_add"
    else:
        return {}
    n = source.get(key)
    return {key: n} if type(n) is int and n > 0 else {}


def _normalize_simulation_replay(fn):
    """旧版缓存可能直接回放完整战斗/回合包，绕过 accountMission 的归一入口。"""
    @wraps(fn)
    def checked(uid, req, **kwargs):
        reply = fn(uid, req, **kwargs)
        win = reply.get("mission_win_result") if isinstance(reply, dict) else None
        mid = _mi_int(win, "mission_id") if isinstance(win, dict) else 0
        if _simulation_mid(mid):
            reply["mission_win_result"] = _normalize_mission_payload(win, mid, "win")
        return reply
    return checked


def _mission_payload(mid, kind, ctx, exp=None, rank=1,
                     gun_rows=None, fairy_rows=None, unlock_ids=None):
    """按 AnalysisMissionResult 的类型口径拼结果对象。

    unlock_ids：本次胜利结算新开/翻转的 main mission id 列表，放进
    unlock_mission_ids（客户端 AnalysisMissionResult 忽略未知键；顶层响应
    由 _abort_top_level_keys 提升为顶层键供后续 Lua 即时刷新使用）。
    """
    common = {
        "mission_id": int(mid),
        "turn": str(int(ctx.get("turn") or 1)),
        "gundie_num": int(ctx.get("gundie_num") or 0),
        "mysquad_die_num": int(ctx.get("mysquad_die_num") or 0),
        "sangvisdie_num": int(ctx.get("sangvisdie_num") or 0),
        "enemydie_num": str(int(ctx.get("enemydie_num") or 0)),
        "type5_score": int(ctx.get("type5_score") or 0),
        "win_type_ids": [int(x) for x in (ctx.get("win_type_ids") or [])],
        # 本次通关触发解锁/翻转的主线关 id（int[]）；非胜利/无解锁为 []。
        "unlock_mission_ids": _int_id_list(unlock_ids),
        # `mission_info` 不是可选空壳：AnalysisMissionResult(0x2120f18)
        # 在 0x2122150 起**无 Contains 保护**地读取
        # mission_info.turn（op_Explicit(string)）/ gundie_num /
        # mysquad_die_num / sangvisdie_num（get_Int）/ enemydie_num
        # （op_Explicit(string)）。只给 id/mission_id 会在结果解析时抛
        # KeyNotFoundException（实机表现：abort 后弹「程序运行错误！请重新登录！」）。
        "mission_info": {
            "id": str(int(mid)),
            "mission_id": str(int(mid)),
            "turn": str(int(ctx.get("turn") or 1)),
            "gundie_num": int(ctx.get("gundie_num") or 0),
            "mysquad_die_num": int(ctx.get("mysquad_die_num") or 0),
            "sangvisdie_num": int(ctx.get("sangvisdie_num") or 0),
            # 与 root.enemydie_num 同口径：0x212236c 走 op_Explicit(string)
            # → Convert::ToInt32，必须是字符串。
            "enemydie_num": str(int(ctx.get("enemydie_num") or 0)),
        },
        "getcoin": "0",
        "guns_in_coinMission": [],
    }
    if kind != "win":
        payload = dict(common)
        payload.update({
            # lose 分支的 user_exp 是 int（win 分支才是 string）
            "rank": "1",
            "user_exp": 0,
            "add_user_exp": 0,
            "free_exp": 0,
            "add_gun_exp": [],
            "add_fairy_exp": [],
        })
        return payload
    exp = exp or {}
    payload = dict(common)
    payload.update({
        "rank": str(int(rank)),
        # medal4 = 银牌条件是否达成，与 rank 独立（官方 L1：rank=4/3 也有
        # medal4=1，rank=5 多数 medal4=0；battle §3.3）。
        "medal4": bool(_mission_silver_ok(mid, ctx)),
        "user_exp": str(int(exp.get("user_exp") or 0)),
        "add_user_exp": int(exp.get("user_exp") or 0),
        "free_exp": int(exp.get("free_exp") or 0),
        "add_gun_exp": list(gun_rows or []),
        "add_fairy_exp": list(fairy_rows or []),
        # 以下键客户端按 Contains 读；先给合法空壳，掉落链后续再补。
        # every_gun_addExp 被 AnalysisMissionResult(0x2120f18) 在 0x2122e5c
        # 用 `JsonData.op_Explicit(string)` → `Convert::ToInt32` 读取
        # （get_String 的 String 分支），**必须是字符串**；给 int 会抛
        # `InvalidCastException: Instance of JsonData doesn't hold a string`
        # （2026-10-19 19:28:58 mission 116 abort 实机「程序运行错误」的
        # 第一处崩溃点）。
        # A1 后逐枪经验可能不同，但客户端只接受单个 int；规格未定义该取谁，
        # 保持既有的「取聚合最大值」（gun_rows 里逐枪真值仍完整可用）。
        "every_gun_addExp": str(int(exp.get("gun_exp") or 0)),
        "after_duplicate1_gun_exp": [],
        "team_id": {},
        "exp": int(exp.get("user_exp") or 0),
        # main 契约：win 结算对象常驻这两个报告增量键（无增量时 0）；
        # _normalize_mission_payload 回放归一时会清掉 0 值键，只留正值。
        "gift_item200001_add": 0,
        "item_squadReport_add": 0,
        **_report_delta(mid, exp),
        # mission_type5_drop / prize / item / mission_drop / prize_id 全部是
        # Contains 保护的可选键。客户端在 mission_type5_drop 存在时会去读
        # root['item'] 并 `get_String` → Split(',')；给 [] 会抛
        # `InvalidCastException`（get_String 不支持 Array）。没有掉落数据时
        # **整组省略**，客户端跳过整个掉落分支（0x212182c tbz → 0x2121948），
        # 不能拿空数组当"合法空壳"。
    })
    return payload


def _normalize_mission_payload(payload, mid, kind):
    """把旧版/落盘缓存的结果对象补成 AnalysisMissionResult 可读的类型。

    2026-10-19 19:28:58 mission 116 abort 实机「程序运行错误」的根因是
    结果对象缺 mission_info.turn/enemydie_num、every_gun_addExp 给了 int。
    `_mission_payload` 已按新口径生成；但 `battle_state.json` 里可能残留
    旧代码写的 last_result，服务端重启后 abortMission 会原样回放 → 同一个
    崩溃。这里对回放对象做一次幂等归一（不覆盖已有的合法值）。

    `AnalysisMissionResult`(0x2120f18) 的口径：
      · root.turn / root.enemydie_num / mission_info.turn /
        mission_info.enemydie_num / every_gun_addExp → op_Explicit(string)
      · root.gundie_num / mysquad_die_num / sangvisdie_num /
        mission_info 的同名三项 / type5_score → get_Int
      · rank / user_exp（win）→ string；user_exp（lose）→ int
    """
    def _int(value, default=0):
        try:
            return int(value)
        except (TypeError, ValueError):
            return default

    def _bool(value, default=False):
        if isinstance(value, bool):
            return value
        if isinstance(value, (int, float)):
            return value != 0
        if isinstance(value, str):
            return value.strip().lower() in ("1", "true", "yes")
        return default

    if not isinstance(payload, dict):
        return _mission_payload(mid, kind, _battle_ctx(mid, "abort"),
                                exp={}, rank=1)
    if "unlock_mission_ids" in payload:
        payload = dict(payload, unlock_mission_ids=_int_id_list(payload["unlock_mission_ids"]))
    if payload.get("gf_story_rows"):
        # 延迟补投或撤退回放时，活动可能已经关闭，不改写结算缓存。
        payload = dict(payload)
        rows = [r for r in payload.pop("gf_story_rows")
                if not _event_closed(_mi_int(r, "mission_id"))]
        if rows:
            payload["gf_story_rows"] = rows
    payload["mission_id"] = (_int(payload.get("mission_id"), int(mid))
                             or int(mid))
    turn = _int(payload.get("turn"), 1)
    payload["turn"] = str(turn)
    for key in ("gundie_num", "mysquad_die_num", "sangvisdie_num"):
        payload[key] = _int(payload.get(key), 0)
    payload["enemydie_num"] = str(_int(payload.get("enemydie_num"), 0))
    payload["type5_score"] = _int(payload.get("type5_score"), 0)
    if not isinstance(payload.get("win_type_ids"), list):
        payload["win_type_ids"] = []
    # 本次解锁/翻转的主线关 id：旧缓存缺失给 []；保留已记录值（只收合法 int）。
    payload["unlock_mission_ids"] = _int_id_list(
        payload.get("unlock_mission_ids"))
    if not isinstance(payload.get("guns_in_coinMission"), list):
        payload["guns_in_coinMission"] = []
    # getcoin 也是 op_Explicit(string) → Convert.ToInt32
    # （0x212247c，Contains 守卫；存在但给 int 会抛
    # InvalidCastException: Instance of JsonData doesn't hold a string）。
    # setdefault 不会改旧缓存里的 int，这里无条件转字符串。
    payload["getcoin"] = str(_int(payload.get("getcoin"), 0))
    info = payload.get("mission_info")
    if not isinstance(info, dict):
        info = {}
        payload["mission_info"] = info
    info["id"] = str(_int(info.get("id"), int(mid)) or int(mid))
    info["mission_id"] = str(_int(info.get("mission_id"), int(mid))
                             or int(mid))
    info["turn"] = str(_int(info.get("turn"), turn))
    for key in ("gundie_num", "mysquad_die_num", "sangvisdie_num"):
        info[key] = _int(info.get(key), payload[key])
    info["enemydie_num"] = str(_int(info.get("enemydie_num"),
                                    _int(payload["enemydie_num"], 0)))
    if kind == "win":
        payload["rank"] = str(_int(payload.get("rank"), 1))
        payload["add_user_exp"] = _int(payload.get("add_user_exp"), 0)
        payload["user_exp"] = str(_int(payload.get("user_exp"),
                                      payload["add_user_exp"]))
        payload["free_exp"] = _int(payload.get("free_exp"), 0)
        payload["every_gun_addExp"] = str(
            _int(payload.get("every_gun_addExp"), 0))
        payload["medal4"] = _bool(payload.get("medal4"), False)
        for key in ("add_gun_exp", "add_fairy_exp",
                    "after_duplicate1_gun_exp"):
            if not isinstance(payload.get(key), list):
                payload[key] = []
        if not isinstance(payload.get("team_id"), dict):
            payload["team_id"] = {}
        payload["exp"] = _int(payload.get("exp"), payload["add_user_exp"])
    else:
        payload["rank"] = str(_int(payload.get("rank"), 1))
        payload["user_exp"] = _int(payload.get("user_exp"), 0)
        payload["add_user_exp"] = _int(payload.get("add_user_exp"), 0)
        payload["free_exp"] = _int(payload.get("free_exp"), 0)
        for key in ("add_gun_exp", "add_fairy_exp"):
            if not isinstance(payload.get(key), list):
                payload[key] = []
    reports = _report_delta(int(mid), payload) if kind == "win" else {}
    if _simulation_mid(mid):
        payload.pop("gift_item200001_add", None)
        payload.pop("item_squadReport_add", None)
        payload.update(reports)
    else:
        for key in ("gift_item200001_add", "item_squadReport_add"):
            if key in reports:
                payload[key] = reports[key]
            elif type(payload.get(key)) is int and payload.get(key) == 0:
                payload[key] = 0
            else:
                payload.pop(key, None)
    # 空掉落壳会让客户端 get_String 抛 InvalidCastException；没有真正的
    # 字符串 item 时整组删掉（见 _mission_payload 末尾注释）。
    if "mission_type5_drop" in payload and not isinstance(
            payload.get("item"), str):
        for key in ("mission_type5_drop", "item", "prize",
                    "mission_drop", "prize_id"):
            payload.pop(key, None)
    return payload


def _mission_rows_read(d):
    """mission_with_user_info 只读 dict 行列表（坏容器安全）。

    dict 容器按 values 保留其中 dict 行（2026-12-22 复核：旧实现把 dict 当
    空表，预置/解锁会清空并抹掉已有通关进度）；标量按 []。
    """
    rows = d.get("mission_with_user_info") if isinstance(d, dict) else None
    if isinstance(rows, list):
        return [r for r in rows if isinstance(r, dict)]
    if isinstance(rows, dict):
        return [v for v in rows.values() if isinstance(v, dict)]
    return []


def _mission_rows_writable(d):
    """mission_with_user_info 可写 list：dict 保留下属 dict 行并归一为 list。"""
    rows = d.get("mission_with_user_info") if isinstance(d, dict) else None
    if isinstance(rows, list):
        return rows
    src = rows
    if isinstance(rows, dict):
        rows = [v for v in rows.values() if isinstance(v, dict)]
    else:
        rows = []
    if isinstance(d, dict):
        d["mission_with_user_info"] = rows
    if src is not None:
        state.log_note("mission_with_user_info=%s 坏档已归一为 list（%d 行）"
                       % (type(src).__name__, len(rows)))
    return rows


def _mission_key(value):
    """按正整数识别旧档关卡，不改写原行的前导零或进度。"""
    if type(value) is int:
        return value if value > 0 else None
    if type(value) is float and value > 0 and value.is_integer():
        return int(value)
    if isinstance(value, str):
        digits = value.strip().lstrip('0')
        if len(digits) <= 19 and digits.isascii() and digits.isdecimal():
            return int(digits)
    return None


def _mission_groups(rows):
    groups = {}
    for row in rows:
        if isinstance(row, dict):
            key = _mission_key(row.get('mission_id'))
            if key:
                groups.setdefault(key, []).append(row)
    return groups


def _mission_locked(row):
    return str(row.get('is_open')) != '1' or str(row.get('is_close')) != '0'


def _mission_user_row(d, mid):
    """L1 mission_with_user_info 行（没有则按官方样本键集补一行）。

    mission_with_user_info 为 None/标量/ dict 时按 _mission_rows_writable
    归一（dict 保留原有 dict 行，不丢进度），防止坏档在登录预置/结算链路
    抛 TypeError 或覆盖已有行（2026-12-21/22 复核）。
    """
    rows = _mission_rows_writable(d)
    key = _mission_key(mid)
    for r in rows:
        if key and isinstance(r, dict) and _mission_key(r.get('mission_id')) == key:
            return r
    ui = d.get("user_info")
    if not isinstance(ui, dict):
        ui = {}
    row = {
        "id": state.next_id(d, "mission_with_user_info"),
        "user_id": str(ui.get("id") or ""),
        "mission_id": str(mid),
        "medal1": "0", "medal2": "0", "bestrank": "0", "medal4": "0",
        "counter": "0", "win_counter": "0",
        "shortest_in_coinmission": "0.00", "type5_score": "0",
        "is_open": "1", "is_drop_draw_event": "0", "is_close": "0",
        "cycle_win_count": "0", "mapped_win_counter": "0",
        "drop_item_count": "", "intensify_item": "",
    }
    if not row["user_id"]:
        row["user_id"] = str(state.ui(d).get("user_id") or "")
    rows.append(row)
    return row


def _participating_gun_rows(d):
    """本场参战枪行：battleFinish 上报的 guns[] 优先，否则按 team_spots 的
    team_id 反查 gun_with_user_info.team_id。"""
    ids = {str(x) for x in (_BATTLE.get("battle_gun_ids") or [])}
    teams = {str(t) for t in (_BATTLE.get("team_spots") or {})}
    out = []
    for g in d.get("gun_with_user_info") or []:
        if ids:
            if str(g.get("id")) in ids:
                out.append(g)
        elif teams and str(g.get("team_id")) in teams:
            out.append(g)
    return out


def _participating_fairy_rows(d, teams=None):
    """按本场确定的参战梯队，或整关坐标账本，选取妖精实例。"""
    if teams is None:
        teams = {str(t) for t in (_BATTLE.get("team_spots") or {})}
    rows = d.get("fairy_with_user_info") or {}
    if isinstance(rows, dict):
        rows = list(rows.values())
    if not teams:
        return []
    return [f for f in rows if isinstance(f, dict)
            and str(f.get("team_id")) in teams]


def _battle_unit_key(row):
    """点位行的作战单位标识，与目标实例共同组成单场流水键。

    优先级：梯队 team_id > 铁血 sangvis_team_id > 机甲 vehicle_with_user_id >
    squad_instance_ids。空串 = 该点没有我方单位（不可能是合法战斗结算）。
    """
    if not isinstance(row, dict):
        return ""
    tid = int(row.get("team_id") or 0)
    if tid:
        return "t%d" % tid
    sid = int(row.get("sangvis_team_id") or 0)
    if sid:
        return "s%d" % sid
    vid = int(row.get("vehicle_with_user_id") or 0)
    if vid:
        return "v%d" % vid
    qids = row.get("squad_instance_ids") or []
    if isinstance(qids, list) and qids:
        try:
            return "q" + ",".join(str(int(x)) for x in sorted(qids))
        except (TypeError, ValueError):
            return "q" + ",".join(sorted(str(x) for x in qids))
    return ""


def _credit_battle_exp(mid, exp, gun_ids, fairy_row, spot, enemy_died, unit_key,
                       gun_exp_by_id=None, *, turn=None, draft=None, contact=None, target=None):
    """单场经验入账（只入账客户端**每场面板**会加的那几项）。

    2026-12-14 A1：`gun_exp_by_id` = {gun_id: 本场该枪经验}（_mission_exp 的
    per_gun）；给了就逐把枪记各自的值，缺省仍用 exp["gun_exp"] 单值（旧调用
    与回归 t_battle_finish_user_exp_ledger 的 7 参数形式不变）。

    ｜客户端每场面板/整关面板分别加什么（第 5/8 轮按运行期转储复核）｜
    · 胜场 BattleResultController::Init：
      - user_exp：0x233d8f0 静态槽 'user_exp' → 0x233d924 Contains →
        0x233d974 get_Item → 0x233d9b4 stp w0,w0,[this+0xe0]（[+0xe0] =
        userToAddExp、[+0xe4] = userBattleExp = 响应 user_exp）。入口门控
        0x233daa8 读 this+0x114；该字段按 typed_inventory 字段序
        （battleController@0x90 → sucess@0x114、draw@0x115）是 **sucess**，
        在 0x233d4fc..0x233d504 由本场胜负标志置位。sucess=1 走 0x233dadc
        UserInfo::get_Exp → 0x233de4c add → 0x233de58 UserInfo::set_Exp；
        sucess=0 在 0x233de0c 置 0xad4 后跳 0x233f6b4 → 0x233f7a4 加载
        'UGUIPrefabs/ArtTextAni/ResultLossText'（失败标题）。
        ⇒ 门控语义已定死：sucess 即「本场胜利」；胜场 Init 会按响应
        user_exp 逐场累加 UserInfo.Exp（失败场不加）。
      - gun_exp(0x233de94 块) → 枪、fairy_exp(0x233f8e4 块) → 妖精、
        free_exp(0x233fbcc → set_globalFreeExp 0x377fc88) → item 507。
    · 败场：Init 在 0x233de08 跳 0x233f6b4（ResultLossText），跳过
      set_Exp/gun_exp/battle_get_fairy，只跑 fairy_exp/free_exp
      （tools/_bri_full.txt:874/884/902）。
    · 整关面板 GameData::AnalysisMissionResult(0x2120f18) 在 0x212142c
      无条件 UserInfo::set_Exp（missionResult+0x48 = user_exp），在 0x212338c
      Contains(free_exp) → 0x2123400 存 missionResult+0x60 → 0x2123460
      UserInfo::set_globalFreeExp（运行期转储 .tmp/r4_victory/pg_0x2123000.bin，
      0x212338c..0x2123460 为逐条反汇编；两个键名也已从运行期静态槽读出）。
    ⇒ 账本等式（R4）：客户端胜场 = 每场面板加 user/gun/fairy/free + 整关面板
      再加 user/free 各一次；服务端同口径——本 handler 逐场入账
      user/gun/fairy/free（胜场）/fairy/free（败场），_settle_mission_win 整关
      再入账 user/free 各一次。两边层数一致，不再有「单场发、整关没对应入账」
      的双计。
    · 主动接战按局、回合、单位、点位和服务端校验过的目标实例记账。
      同一队同回合可以连续击破多队。防守仍用接战回执键。
    · 幂等标记与该场入账在**同一次 state.mutate（同一次 L1 写盘）**里完成，
      标记写在 L1 的 battle_exp_log，不依赖 battle_state.json：重启或
      battle_state 写失败都不会出现「L1 已加经验、标记丢失」的半写状态。
    · 返回 {"free": 本次实加的全局经验, "user": 本次实加的指挥官经验}；
      重复请求 free 返回该键首次记账的实加值（不是 0），user 返回 0（本次无
      新入账，响应仍按 _disp_exp 下发首次记账值）。无作战单位（unit_key 为空）
      返回 None，调用方不下发经验键。
    """
    if not unit_key:
        return None
    seed = int(_BATTLE.get("seed") or 0)
    turn = _battle_turn() if turn is None else turn
    key = "%d:%d:%d:%s" % (int(mid or 0), seed, turn, unit_key)
    legacy = key
    if contact is None and target is not None:
        key += ":%d:%d:%d" % (spot, target["type"], target["iid"])
    gids = [str(x) for x in (gun_ids or [])]
    fid = str(fairy_row.get("id") or 0) if fairy_row is not None else ""
    hit = {"gun": {}, "fairy": {}, "free": 0, "user": 0, "dup": False}

    def apply(d):
        if not enemy_died:
            pending = d.get('battle_defeat_pending')
            if (pending and pending.get('defeat_pending', {}).get('spot') == spot and
                    all(pending.get(k) == _BATTLE.get(k) for k in ('uid', 'mission_id', 'seed', 'battle_started_ns', 'turn'))):
                d.pop('battle_defeat_pending')
        log = d.setdefault("battle_exp_log", {})
        if not isinstance(log, dict):
            log = {}
            d["battle_exp_log"] = log
        # 清掉同一任务其它 seed（旧一局）的条目：旧局要么已结算、要么被放弃，
        # 留着只会无限增长，并可能被重放当成本局标记。
        prefix = "%d:%d:" % (int(mid or 0), seed)
        for k in [k for k in list(log)
                  if str(k).split(":", 1)[0] == str(int(mid or 0))
                  and not str(k).startswith(prefix)]:
            log.pop(k, None)
        if legacy != key and legacy in log:
            # 旧流水没有点位。若既有动作回执能定位原敌人，将旧账绑定到该实例。
            # 中断后无回执时保守认作本场已入账，避免重复记账。
            prior = key
            for k, rec in (_BATTLE.get("combat_receipts") or {}).items():
                field_name, _, site = k.partition(":")
                actor, typ, iid, _ = rec["identity"]
                if rec["phase"] == _enemy_phase() and _battle_unit_key({field_name: actor}) == unit_key:
                    prior = "%s:%s:%d:%d" % (legacy, site, typ, iid)
                    break
            log.setdefault(prior, log.pop(legacy))
        prev = log.get(key)
        if isinstance(prev, dict):
            hit["dup"] = True
            hit["free"] = int(prev.get("free") or 0)
            # 重复请求：本次没有新入账，user/free 的实加都记 0；响应仍照常下发
            # 的数值由调用方用 _disp_exp 写（与首次记账值相同）。
            return True
        if enemy_died:
            # 第 8 轮账本裁定（主会话裁定 dwfq-6a113695-3，HEAD bbf4f75 记录）：
            # 胜场面板的 UserInfo/TextExp 行吃响应 user_exp，
            # 客户端在 BattleResultController.Init 的 sucess（胜利）分支按
            # 0x233de4c add / 0x233de58 set_Exp 逐场累加（见
            # mission_battle_finish 的 B 段门控证据）。服务端按场入账指挥官
            # 经验，与该累加一一对应；整关面板的 user_exp 由
            # _settle_mission_win 另入账一次（客户端 AnalysisMissionResult
            # 也会再加一遍），两层各一次。
            # 该裁定的依据（0x233de38 段反汇编：客户端无条件把响应 user_exp
            # 加到 UserInfo.Exp，旧断言「单场下发会双计」的依据被推翻）见
            # bbf4f75 的 commit message。
            add_commander_experience(d, exp.get("user_exp") or 0)
            hit["user"] = int(exp.get("user_exp") or 0)
            by_id = gun_exp_by_id or {}
            for g in d.get("gun_with_user_info") or []:
                if str(g.get("id")) in gids:
                    add = int(by_id.get(str(g.get("id")),
                                         exp.get("gun_exp") or 0))
                    old = _mi_int(g, "gun_exp", 0)
                    add = _advance_gun_exp(g, add, d)
                    hit["gun"][str(g.get("id"))] = add
        if fid:
            rows = d.get("fairy_with_user_info") or {}
            if isinstance(rows, dict):
                rows = list(rows.values())
            for f in rows:
                if isinstance(f, dict) and str(f.get("id") or 0) == fid:
                    old = _mi_int(f, "fairy_exp", 0)
                    new = old + int(exp.get("fairy_exp") or 0)
                    f["fairy_exp"] = str(new)
                    f["fairy_lv"] = str(min(100, _fairy_lv_by_exp(new)))
                    hit["fairy"][str(f.get("id"))] = int(
                        exp.get("fairy_exp") or 0)
                    break
        hit["free"] = _add_free_exp(d, int(exp.get("free_exp") or 0))
        log[key] = {"gun": dict(hit["gun"]), "fairy": dict(hit["fairy"]),
                    "free": int(hit["free"] or 0),
                    "user": int(hit["user"] or 0), "win": bool(enemy_died)}
        # 日志只用于本局幂等与整关汇总；保留最近 200 场，避免 L1 无限增长。
        while len(log) > 200:
            log.pop(next(iter(log)))
        return True

    if draft is None:
        state.mutate(apply, "battle: exp mid=%s spot=%s" % (mid, spot))
    else:
        # 同梯队刚主动出击过也可再守一次。与扣弹粮合并写 L1，以这条流水恢复战局。
        apply(draft)
        if contact is not None:
            contact["key"] = key
    if hit.get("dup"):
        print("[battle] battleFinish exp already credited key=%s" % key,
              flush=True)
    return {"free": int(hit["free"] or 0), "user": int(hit["user"] or 0)}


def _remember_mission_result(mid, kind, payload):
    # 落盘前归一，保证 battle_state.json 里不会有旧类型口径的 payload。
    # unknown 在 abortMission/accountMission 里按 win 形结果回放，按 win 归一。
    payload = _normalize_mission_payload(
        payload, mid, "lose" if kind == "lose" else "win")
    rec = {"uid": str(_BATTLE.get("uid") or ""),
           "mission_id": int(mid or 0), "kind": kind, "payload": payload}
    if mid in event_routes.CT or mid in zlsr_event.MISSIONS:
        run = _BATTLE.get("zlsr" if mid in zlsr_event.MISSIONS else "gf_route") or {}
        rec.update(reset_epoch=run.get("epoch", 0), battle_started_ns=_BATTLE.get("battle_started_ns"))
    if mid in rogue_card.MISSIONS and _BATTLE.get(rogue_card.RUN):
        rec["run_id"] = _BATTLE[rogue_card.RUN]["id"]
    _LAST_MISSION_RESULT.update(rec)
    # 同一份快照放进 _BATTLE，随 battle_state.json 持久化：
    # 服务端在 battleFinish 结算后、abortMission 到达前重启时仍可回放。
    _BATTLE["last_result"] = dict(rec)


def _cached_mission_result(mid, uid):
    """取最近一次结算快照 → (kind, payload) 或 None。

    先查进程内缓存，再查随 battle_state 落盘的 last_result。uid 非空时必须
    匹配（空 uid 的记录视为通配，兼容旧存档）。
    """
    mid = int(mid or 0)
    uid = str(uid or "")
    for rec in (_LAST_MISSION_RESULT, _BATTLE.get("last_result") or {}):
        if not isinstance(rec, dict):
            continue
        if int(rec.get("mission_id") or 0) != mid or event_routes.old_result(rec):
            continue
        kind = rec.get("kind") or ""
        if kind not in ("win", "lose", "unknown"):
            continue
        rec_uid = str(rec.get("uid") or "")
        if rec_uid and uid and rec_uid != uid:
            continue
        return kind, rec.get("payload")
    return None


def _finish_battle(mid, *, draft=None, cleared=False, l1_cleared=False):
    """结算完成：清 L1 进行中记录 + 重置内存战斗态。"""
    trial = rogue_card.draft(mid)
    if draft is not None:
        draft["mission_act_info"] = None
    elif trial is not None:
        trial.player["mission_act_info"] = None
    elif not (cleared or l1_cleared):
        _clear_battle_l1(mid)
    _BATTLE.pop("simulation_start", None)
    _BATTLE.pop("enemy_contact", None)
    _BATTLE.pop("enemy_contacts", None)
    _BATTLE.pop("range_pending", None)
    _BATTLE.pop("range_receipt", None)
    _BATTLE.pop("field_state", None)
    _BATTLE.pop("move_steps", None)
    _BATTLE.pop("zlsr", None)
    _BATTLE.pop("mini", None)
    _BATTLE.pop(rogue_card.RUN, None)
    _BATTLE.pop("gf_route", None)
    _BATTLE.pop("roast", None)
    _BATTLE.update({
        "mission_id": 0, "deploy_mission_id": 0, "spot_id": 0,
        "spot_act_info": [], "belong": None,
        "turn": 1, "ap": BATTLE_AP_PER_TURN, "seed": 0,
        "team_spots": {}, "withdrawn_team_ids": [], "lost_team_ids": [],
        "hostages": [], "hostage_reported": False,
        "enemy_kills": 0, "killed_enemy_teams": [],
        "ach_killed_enemy_iids": [], "squad_daily_kills": 0,
        "captured_spots": [], "ally_captured_spots": [],
        # 未下发的占领变化（见 _settle_spot_capture）：结算后必须清，
        # 否则下一局第一次 startTurn 会把上一局的点位当成"本局刚占领"下发。
        "pending_spot_change": [],
        # 规格 C：endTurn 结算标记随本局清空（迟到 teamMove 兜底判定用）。
        "turn_ended": 0,
        # 第 4 轮 T4：battleFinish 登记的待结算合围快照也随本局清空。
        "pending_surround": [],
        # 规格 A2：敌方回合移动 from/to 映射随本局清空。
        "enemy_turn_moves": {},
        # 巡逻进度、警戒出生点、迟到接敌归属和重放快照都只属于本局。
        "enemy_patrol_goals": {}, "enemy_patrol_progress": {},
        "guard_home": {}, "battle_started_ns": 0, "enemy_turn_cache": None,
        "encounter_teams": {}, "defeated_encounters": {},
        "win_spot_start_occupied": False,
        "win_spot_left": False, "gundie_num": 0,
        "mysquad_die_num": 0, "sangvisdie_num": 0, "battle_gun_ids": [],
        "started": False, "had_teams": False, "result_sent": True,
        "win_settled": False,
        # A1：队长/MVP 只属于本局（battleFinish 写入），结算后必须清，
        # 否则下一局没有 battleFinish 的胜利会沿用上一局加成。
        "leader_gun_id": "", "last_mvp": 0,
        # 支援限流账本必须随战斗一起清：否则下一局部署阶段的
        # allyMysideSet 会按上一局的 support_available 放行/拒绝。
        "support_limit": -1, "support_team_ids": [], "support_result": {},
    })
    _BATTLE.pop("terminal_defeat", None)
    if l1_cleared:
        _save_battle_state(strict=True)
    elif trial is None and draft is None:
        _save_battle_state()


def _score_prize_grant(d, mid, final_score):
    """积分关 score_prize（5016 col81）胜利结算发放 → 已入账 package 列表。

    两种形状并存（"<前缀>|<右段>"，侦察未定案③：前缀 '1-0'/'3-1' 含义未知，
    只取右段）：
    · 阈值形：右段 'a:b' 的 a<=1000 = 本局分数阈值，b = 5079 prizeId
      （550001 '3-1|60:7624,…'：60/120/… 是分值、7624..7628 是 prizeId，
      且 40881 等同类 prizeId 均 4-5 位、分值恒 ≤3 位——量级启发式）；
      final_score>=a 时发 _prize_package(b)。
    · 奖励形：a>1000 = item id（11988 '1-0|110081:1' 的 110081 不在 5079
      prize_all、也不在 5016 mission id 里，按道具发 ×b）。
    防重：L1 event_score_prize_got["<campaign>:<t阈值|win+itemid>"]=1，
    每 (uid,campaign,档) 只发一次（uid 即 L1 本身）。"""
    row = _mission_row(mid) or {}
    if mid in zlsr_event.TRAINING:
        return zlsr_event.grant(d, mid, final_score)
    raw = _mi_str(row, "score_prize").strip()
    if not raw or "|" not in raw:
        return []
    right = raw.split("|", 1)[1]
    campaign = _mi_int(row, "campaign")
    got = d.setdefault("event_score_prize_got", {})
    out = []
    for pair in right.split(","):
        pair = pair.strip()
        if not pair or ":" not in pair:
            continue
        a, b = pair.split(":", 1)
        a, b = a.strip(), b.strip()
        if not (a.lstrip("-").isdigit() and b.isdigit()):
            continue
        ai, bi = int(a), int(b)
        if ai <= 1000:
            # 阈值形：按本局 final_score 逐档发 prizeId（5079 行存在才发）。
            if final_score < ai or bi <= 0:
                continue
            key = "%s:t%s" % (campaign, ai)
            if got.get(key):
                continue
            prow = _prize_all_row(bi)
            if not prow:
                continue
            pkg = _prize_package(bi)
            _grant_package(d, pkg)
            got[key] = 1
            out.append(pkg)
        else:
            # 奖励形：首次胜利发 item ai×bi。
            if bi <= 0:
                continue
            key = "%s:win%s" % (campaign, ai)
            if got.get(key):
                continue
            pkg = _package(item_ids="%d-%d" % (ai, bi))
            _grant_package(d, pkg)
            got[key] = 1
            out.append(pkg)
    return out


MISSION_REWARD_TIERS_FILE = os.path.join(
    BASE, "data", "mission_reward_tiers.json")
MISSION_REWARD_LEDGER_FILE = state._runtime_path(os.path.join(
    BASE, "content", "player", "mission_reward_ledger.json"))
MISSION_REWARD_PRIZE_FILE = os.path.join(
    STC_DIR, "mission_event_prize_info.json")


def _mission_reward_tiers():
    """data/mission_reward_tiers.json（tools/gen_mission_reward_tiers.py 生成）。

    {"by_mission": {mid: {group, tier, prize_id, name}},
     "groups": {group: [mid, ...]}}；文件缺失回空结构（不发奖、不报错）。
    """
    try:
        with _lock:
            mtime = os.path.getmtime(MISSION_REWARD_TIERS_FILE)
            rec = _cache.get("mission_reward_tiers")
            if not rec or rec[0] != mtime:
                with open(MISSION_REWARD_TIERS_FILE, encoding="utf-8") as f:
                    _cache["mission_reward_tiers"] = (mtime, json.load(f))
            return _cache["mission_reward_tiers"][1]
    except (OSError, ValueError):
        return {"by_mission": {}, "groups": {}}


def _mission_event_prize_index():
    """mission_event_prize_info.json → {mission_id: prize_id}（都是字符串）。"""
    try:
        with _lock:
            mtime = os.path.getmtime(MISSION_REWARD_PRIZE_FILE)
            rec = _cache.get("mission_event_prize")
            if not rec or rec[0] != mtime:
                with open(MISSION_REWARD_PRIZE_FILE, encoding="utf-8") as f:
                    rows = json.load(f)
                idx = {}
                for item in rows if isinstance(rows, list) else []:
                    if not isinstance(item, dict):
                        continue
                    m = str(item.get("mission_id") or "").strip()
                    if m:
                        idx[m] = str(item.get("prize_id") or "").strip()
                _cache["mission_event_prize"] = (mtime, idx)
            return _cache["mission_event_prize"][1]
    except (OSError, ValueError):
        return {}


def _mission_reward_ledger():
    """活动奖励幂等账本：{uid: {mission_id: 1}}；缺失/损坏回空表。"""
    try:
        with open(MISSION_REWARD_LEDGER_FILE, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _save_mission_reward_ledger(ledger):
    """原子写回账本（同 state.save 口径：临时文件 + replace）。"""
    os.makedirs(os.path.dirname(MISSION_REWARD_LEDGER_FILE), exist_ok=True)
    tmp = MISSION_REWARD_LEDGER_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(ledger, f, ensure_ascii=False, sort_keys=True)
    os.replace(tmp, MISSION_REWARD_LEDGER_FILE)


def _mail_csv(value):
    """邮件行里的列表字段 → 逗号串（对象数组取 id；字符串原样）。"""
    if isinstance(value, dict):
        value = [value]
    if isinstance(value, (list, tuple)):
        out = []
        for item in value:
            if isinstance(item, dict):
                item = (item.get("furniture_id")
                        or item.get("commander_uniform_id")
                        or item.get("id") or 0)
            text = str(item or "").strip()
            if text:
                out.append(text)
        return ",".join(out)
    return str(value or "")


def _mission_reward_mail_row(prize_id, uid, now, mails, pkg):
    """活动关奖励邮件行：34 键与 _daily_mail_row(2511) 完全同构。

    package 走 _prize_package（prize_all 全列）——活动关 prize_id（6xxx）不在
    prize_full 的 779 行里（526/530 缺失），用 _prize_full_package 会发空包。
    """
    nid = 1
    for m in mails:
        try:
            nid = max(nid, int(m.get("id") or 0) + 1)
        except (TypeError, ValueError):
            pass
    return {
        "id": str(nid), "user_id": str(uid), "type": DAILY_MAIL_TYPE,
        "sub_id": "0",
        "user_exp": str(int(pkg.get("user_exp") or 0)),
        "mp": str(int(pkg.get("mp") or 0)),
        "ammo": str(int(pkg.get("ammo") or 0)),
        "mre": str(int(pkg.get("mre") or 0)),
        "part": str(int(pkg.get("part") or 0)),
        "core": str(int(pkg.get("core") or 0)),
        "gem": str(int(pkg.get("gem") or 0)),
        "gem_pay": str(int(pkg.get("gem_pay") or 0)),
        "gun_id": _mail_csv(pkg.get("gun_id")),
        "sangvis": str(pkg.get("sangvis") or ""),
        "fairy_ids": _mail_csv(pkg.get("fairy_ids")),
        "item_ids": str(pkg.get("item_ids") or ""),
        "equip_ids": _mail_csv(pkg.get("equip_ids")),
        "furniture": ",".join(str(f) for f in _furniture_ids_of(
            pkg.get("furniture"))),
        "gift": str(pkg.get("gift") or ""),
        "coins": str(pkg.get("coins") or ""),
        "skin": str(pkg.get("skin") or ""),
        "commander_uniform": _mail_csv(pkg.get("commander_uniform")),
        "vehicle_component": "",
        "bp_pay": str(int(pkg.get("bp_pay") or 0)),
        "chip": _mail_csv(pkg.get("chip")),
        "title": "prize-1%07d" % int(prize_id),
        "content": "prize-2%07d" % int(prize_id),
        "code": "", "start_time": str(int(now)),
        "end_time": str(int(now) + DAILY_MAIL_TTL),
        "if_read": "0", "if_received": "0", "remark": "", "if_locked": 0,
    }


_MAIN_STORY_INDEX = None


def _main_story_index():
    """5016 主线/紧急/夜战索引：(campaign, if_emergency, sub) -> mission_id。"""
    global _MAIN_STORY_INDEX
    if _MAIN_STORY_INDEX is not None:
        return _MAIN_STORY_INDEX
    idx = {}
    try:
        t = stc("5016")
        cols = t.get("columns") or []
        if not cols:
            meta = stc("_table_meta")
            cols = (meta.get("5016") or {}).get("columns") or []
        i_id = cols.index("id")
        i_c = cols.index("campaign")
        i_s = cols.index("sub")
        i_e = cols.index("if_emergency")
        i_d = cols.index("duplicate_type")
        for r in t.get("rows") or []:
            c, s, e, dup = int(r[i_c]), int(r[i_s]), int(r[i_e]), int(r[i_d])
            if c >= 0 and dup == 0 and e in (0, 1, 3):
                idx[(c, e, s)] = int(r[i_id])
    except Exception:
        idx = {}
    _MAIN_STORY_INDEX = idx
    return idx


def _story_progress(mrow):
    """通关和登录补偿共用后续关卡与章节推进规则。"""
    if not mrow:
        return [], 0
    camp = _mi_int(mrow, "campaign")
    sub = _mi_int(mrow, "sub", 0)
    emerg = _mi_int(mrow, "if_emergency")
    dup = _mi_int(mrow, "duplicate_type", 0)
    if camp < 0 or dup != 0 or emerg not in (0, 1, 3):
        return [], 0
    idx = _main_story_index()
    targets = []
    if emerg == 0:
        # 普通：解锁同章下一节；无下一节则解锁下一章第一节；第 1 节/章末同时解锁本章紧急 1 节
        nxt = idx.get((camp, 0, sub + 1))
        if nxt:
            targets.append(nxt)
        else:
            nxt_c = idx.get((camp + 1, 0, 1))
            if nxt_c:
                targets.append(nxt_c)
        if sub == 1 or not nxt:
            em1 = idx.get((camp, 1, 1))
            if em1:
                targets.append(em1)
        if camp == 4 and not nxt and (0, 0, 1) in idx:
            targets.append(idx[(0, 0, 1)])
    elif emerg == 1:
        # 紧急：解锁下一节紧急；第 4 节紧急解锁本章夜战第 1 节（4-4E 也解锁 0-1）
        nxt = idx.get((camp, 1, sub + 1))
        if nxt:
            targets.append(nxt)
        else:
            n1 = idx.get((camp, 3, 1))
            if n1:
                targets.append(n1)
            if camp == 4 and (0, 0, 1) in idx:
                targets.append(idx[(0, 0, 1)])
    elif emerg == 3:
        nxt = idx.get((camp, 3, sub + 1))
        if nxt:
            targets.append(nxt)

    advance = emerg == 0 and not idx.get((camp, 0, sub + 1)) and idx.get((camp + 1, 0, 1))
    return targets, camp + int(bool(advance))


def _closed(row):
    return isinstance(row, dict) and state._int_or_zero(row.get("is_close")) == 1


def _available(row):
    return (isinstance(row, dict) and state._int_or_zero(row.get("is_open")) == 1
            and not _closed(row))


def _ensure_open(d, mid):
    row = _mission_user_row(d, mid)
    if not _closed(row):
        row.update(is_open="1", is_close="0")
    return row


_EVENT_GRAPH = None


def _event_graph():
    """只缓存表关系，不缓存账号、已获钥匙或管理器开关。"""
    import event_control
    global _EVENT_GRAPH
    missions = _mission_index()
    if _EVENT_GRAPH and _EVENT_GRAPH[0] is missions:
        return _EVENT_GRAPH[1]
    groups = event_control.mission_campaigns()
    by_camp = {c: k for k, a in groups.items() for c in a["campaigns"]}
    owner, members, steps, gates, drops = {}, {}, {}, {}, {}
    for r in missions.values():
        camp, mid = _mi_int(r, "campaign"), _mi_int(r, "id")
        if camp not in by_camp or _mi_int(r, "duplicate_type") or _mi_int(r, "if_emergency") != -1:
            continue
        owner[mid] = by_camp[camp]
        members.setdefault(owner[mid], []).append(mid)
        if r.get("open_mission_keys"):
            # 5016：分号连接必需项，竖线分隔替代钥匙。
            gates[mid] = [[(k, int(n)) for k, n in
                           (p.split(":") for p in term.split("|"))]
                          for term in r["open_mission_keys"].split(";")]
        grants = (roast_event.workshop_drop(r, _win_step_row, _win_type_row)
                  if mid == roast_event.WORKSHOP else _drop_options(r.get("drop_mission_key")))
        if grants:
            drops[mid] = grants
    entries = {}
    for key, ids in members.items():
        group = groups[key]
        roots = {m for m in group["entries"] if owner.get(m) == key}
        mapped = {_mi_int(missions[str(m)], "mapped_mission_id") for m in roots} - {0}
        entries[key] = roots | {m for m in ids if m not in gates
                                and not missions[str(m)].get("open_mission_items")
                                and _mi_int(missions[str(m)], "mapped_mission_id") in mapped}
        # 仅整组没有钥匙、付费门和分支的早期活动按目录分章、章内按 sub。
        if not any(m in gates or m in drops or missions[str(m)].get("open_mission_items")
                   or _split_ids(missions[str(m)].get("branch_next_mission_id")) for m in ids):
            ids.sort(key=lambda m: (group["campaigns"].index(missions[str(m)]["campaign"]),
                                    missions[str(m)]["sub"]))
            steps.update(zip(ids, ids[1:]))
    if 10417 in owner:
        entries[owner[10417]].add(10417)  # 5016 无前置的独立夜战计分入口
    limits = {}
    for terms in gates.values():
        for term in terms:
            for k, n in term:
                limits[k] = max(n, limits.get(k, 0))
    graph = owner, entries, steps, gates, drops, limits
    _EVENT_GRAPH = missions, graph
    return graph


def _drop_options(raw):
    # 当前表每个分号段是独立结果，第 3 列为掉落，同段的 | 可同时给多把。
    # 只采信无额外条件的段，旧式裸 key 等同 key:1。
    options = []
    for part in (raw or "").strip(";").split(";"):
        if part in ("", "0"):
            continue
        if not part.startswith("0,0,"):
            return []
        options.append({p.split(":")[0]: int(p.partition(":")[2] or 1)
                        for p in part[4:].split("|")})
    return options


def _guaranteed_items(row):
    options = _drop_options(row.get("drop_mission_item"))
    if not options:
        return {}
    return {k: min(o[k] for o in options) for k in set.intersection(*map(set, options))}


def _selected_options(row, options, reported):
    # 只接受能与 win_type 的一个完整分组对应的实报，不拿默认补齐的全部 ID 选路。
    if row.get("id") == roast_event.PARTY:
        return roast_event.select(options, reported, _win_type_row)
    groups = str(row.get("win_type") or "").split("|")
    if reported and len(groups) == len(options) > 1:
        matches = [o for group, o in zip(groups, options)
                   if set(_split_ids(group)) == set(reported)]
        if len(matches) == 1:
            return matches
    return options


def _special_locked(mid, owned=None):
    if mid not in roast_event.GATED and mid not in breakout.STORIES:
        return False
    if owned is None:
        owned = next((r for r in state.load().get("mission_with_user_info") or []
                      if isinstance(r, dict) and _mi_int(r, "mission_id") == mid), None)
    return (_event_closed(mid) or _closed(owned)
            or (not _available(owned) and mid not in _event_progress(state.load())[1]))


def _event_closed(mid):
    if _mi_int(_mission_row(mid), "campaign") >= 0:
        return False
    import event_control
    key = _event_graph()[0].get(int(mid))
    return key is not None and key not in event_control.open_campaigns()


def _event_overlay(d, st):
    """仅改 Index/index 副本。关闭隐藏已有行，重开保留胜场和实例号。"""
    import event_control
    owner, entries, _, gates, _, _ = _event_graph()
    opened = event_control.open_campaigns(st)
    breakout.overlay(d, opened, owner)
    zlsr_event.project(d, opened)
    rogue_card.overlay(d, opened)
    rows = d.setdefault("mission_with_user_info", [])
    if not isinstance(rows, list):
        return
    visible = opened | {None}
    rows[:] = [r for r in rows if not isinstance(r, dict)
               or owner.get(_mi_int(r, "mission_id")) in visible]
    event_routes.project(d)
    have = {_mi_int(r, "mission_id") for r in rows if isinstance(r, dict)}
    used = {_mi_int(r, "id") for r in rows if isinstance(r, dict)}
    for key in sorted(opened, key=str):
        for mid in sorted(entries.get(key, ())):
            # 默认的附属入口仍有跨活动前置。手动指定的活动允许独立进入首关。
            if mid not in gates or key in st["campaigns"]:
                row = _ensure_open(d, mid)
                if not row.get("user_id"):
                    row["user_id"] = str(state.ui(d).get("id") or "")
                if mid not in have:
                    # 延用独立的响应实例号段，避免和下一次落盘分配的 id 相撞。
                    rid = 9000000 + mid
                    while rid in used:
                        rid += 1
                    row["id"] = str(rid)
                    used.add(rid)


def _event_progress(d, current=0, reported=(), route_key=None, extra=None):
    """共享胜利和登录对账。返回可确认的钥匙增量、满足条件的关卡，不在预检写盘。"""
    import event_control
    owner, _, steps, gates, drops, limits = _event_graph()
    opened = event_control.open_campaigns()
    current = int(current)
    missions = _mission_index()
    saved = d.get("mission_key_with_user_info") or {}
    keys = dict(saved) if isinstance(saved, dict) else {}
    delta, certain, targets, touched, blocked = {}, set(), set(), set(), set()
    wins = set()
    for k, n in (extra or {}).items():
        if _mi_int(keys, k) < int(n):
            keys[k] = delta[k] = str(n)
        touched.add(k)
    for row in _mission_rows_read(d):
        if (not isinstance(row, dict) or _closed(row)
                or state._int_or_zero(row.get("win_counter")) <= 0):
            continue
        mid = _mission_key(row.get("mission_id"))
        if owner.get(mid) not in opened or str(row.get("is_open", "1")) == "0":
            continue
        if mid in event_routes.CT and event_routes.prior_round(d, mid):
            continue
        wins.add(mid)
        r = missions[str(mid)]
        blocked.update(_split_ids(r.get("close_missions")))
        if mid in steps and current in (0, mid):
            targets.add(steps[mid])
        if mid not in drops:
            continue
        # 本轮胜场不能替代历史钥匙（特别是 1014401:2）。只在实胜事务中更新。
        if mid in zlsr_event.MISSIONS and mid != current:
            continue
        if mid in event_routes.CT and mid != current and d.get("gf_ct"):
            continue
        if mid == current and mid in event_routes.BRANCH:
            options = [o for o in drops[mid] if route_key in o] or drops[mid]
        else:
            options = _selected_options(r, drops[mid], reported if mid == current else ())
        union = set().union(*options)
        if current == mid:
            touched.update(union)
        for k in set.intersection(*map(set, options)):
            # 下界取已确认胜场，按实际门槛封顶，不累加回放、同组映射或重登。
            n = min(limits.get(k, 1), _mi_int(row, "win_counter") * min(o[k] for o in options))
            if mid in zlsr_event.MISSIONS:
                n = zlsr_event.drop_count(saved, k)
            if k == "1014401" and current == 10144:
                n = min(limits[k], _mi_int(saved, k) + 1)
            if _mi_int(keys, k) < n:
                keys[k] = delta[k] = str(n)
        if len(options) > 1:
            # 10402 等：结果未知，但每种结果都足以满足同一 OR 门，不伪造具体钥匙。
            certain.add(frozenset(union))
    active = event_routes.live_keys(d, keys)
    for final in event_routes.finals(wins):
        if owner.get(final) in opened and (not current or owner.get(current) == owner[final]):
            targets.add(final)
    for mid, terms in gates.items():
        if owner[mid] not in opened or mid in blocked:
            continue
        if current and not any(k in touched for term in terms for k, _ in term):
            continue
        available = active if mid in event_routes.CT and mid != 10157 else keys
        if all(any(_mi_int(available, k) >= n for k, n in term) or
               (len(term) > 1 and any(s <= {k for k, n in term if n == 1} for s in certain))
               for term in terms):
            targets.add(mid)
    return delta, targets - blocked


def _apply_event_progress(d, delta, targets):
    if delta:
        if not d.get("mission_key_with_user_info"):
            d["mission_key_with_user_info"] = _mission_key_schema()
        if isinstance(d["mission_key_with_user_info"], dict):
            d["mission_key_with_user_info"].update(delta)
    for mid in sorted(targets):
        _ensure_open(d, mid)


def _mission_campaign_progress(d):
    rec = d.get("user_record")
    return state._int_or_zero(rec.get("mission_campaign")) if isinstance(rec, dict) else 0


def _unlock_next_missions(d, mid):
    """通关解锁下一关：缺行创建，已有行强制翻转 is_open='1'/is_close='0'。

    旧实现按 `in have` 跳过已有行 → 存档里已有但锁定的目标行（is_open='0'
    或 is_close='1'）永远打不开。现在对 targets 每个 tmid：
      · 已有行 → 只改 is_open/is_close（保留 medal/counter/bestrank 等）；
        仅当原本不是 open=1/close=0 才记入翻转列表；
      · 缺行 → _mission_user_row 创建（默认 is_open='1'/is_close='0'），
        记入新增列表。
    返回本次新增与翻转的 target id 列表（int），用于日志/响应 unlock ids；
    幂等：第二次调用无变化返回 []。user_record.mission_campaign 推进保留。
    """
    targets, new_camp = _story_progress(_mission_row(mid))
    if not targets and not new_camp:
        return []
    by_mid = _mission_groups(_mission_rows_writable(d))
    changed = []
    for tmid in targets:
        key = _mission_key(tmid)
        if not key:
            continue
        matches = by_mid.get(key)
        if not matches:
            matches = by_mid[key] = [_mission_user_row(d, key)]
        elif not any(map(_mission_locked, matches)):
            continue
        for row in matches:
            row['is_open'] = '1'
            row['is_close'] = '0'
        changed.append(key)
    # 推进 user_record.mission_campaign（坏容器归一为 dict 并留痕口径保护，
    # 2026-12-22 复核：登录 settle_mission_unlocks_now 会走此路径）
    rec = d.get("user_record")
    if not isinstance(rec, dict):
        rec = {}
        d["user_record"] = rec
    if new_camp > _mission_campaign_progress(d):
        rec["mission_campaign"] = str(new_camp)
    if changed:
        state.log_note("Mission/unlock mid=%s -> %s" % (mid, changed))
    return changed


def _main_quest_rewards():
    """用主线索引解析有赠枪奖励的首通任务，忽略其他任务及空奖励。"""
    idx = _main_story_index()
    rewards = {}
    for hit in _stc_rows("main_quest_info"):
        key = str(hit.get("type") or "")
        match = re.fullmatch(r"medal1-([013])-(\d+)-(\d+)", key)
        gun = str(hit.get("gun_id") or "").strip().split("-", 1)[0]
        if not match or not gun.isdigit() or int(gun) <= 0:
            continue
        emerg, camp, sub = map(int, match.groups())
        mid = idx.get((camp, emerg, sub))
        if mid is not None:
            rewards[mid] = (str(hit.get("identity") or key), gun, hit)
    return rewards


def _grant_main_quest_mail(d, mid, now, reward=None):
    """主线首通赠枪邮件。正常首通不受已有图鉴影响。"""
    reward = reward or _main_quest_rewards().get(int(mid))
    if not reward:
        return False
    ident, gun_head, hit = reward
    mailed = d.get("main_quest_mailed")
    if not isinstance(mailed, dict):
        mailed = {}
        d["main_quest_mailed"] = mailed
    pending = d.get('main_quest_mail_pending')

    def mark_mailed():
        mailed[ident] = 1
        if isinstance(pending, dict):
            pending.pop(ident, None)
            if not pending:
                d.pop('main_quest_mail_pending', None)

    if mailed.get(ident):
        mark_mailed()
        return False
    mails = mails_content(for_update=True)
    uid = str(state.ui(d).get("id") or "")
    nid = 1
    for m in mails:
        try:
            nid = max(nid, int(m.get("id") or 0) + 1)
        except (TypeError, ValueError):
            pass

    if any(str(m.get("remark")) == "local_main_" + ident and str(m.get("user_id")) == uid for m in mails):
        mark_mailed()
        return False
    mail_row = {
        # MailType.main，任务页按 sub_id 匹配 main_quest_info.identity。
        "id": str(nid), "user_id": uid, "type": "10", "sub_id": ident,
        "user_exp": str(int(hit.get("user_exp") or 0)),
        "mp": str(int(hit.get("mp") or 0)),
        "ammo": str(int(hit.get("ammo") or 0)),
        "mre": str(int(hit.get("mre") or 0)),
        "part": str(int(hit.get("part") or 0)),
        "core": str(int(hit.get("core") or 0)),
        "gem": str(int(hit.get("gem") or 0)),
        "gem_pay": "0",
        "gun_id": gun_head,
        "sangvis": "", "fairy_ids": "",
        "item_ids": str(hit.get("item_ids") or ""),
        "equip_ids": str(hit.get("equip_ids") or ""),
        "furniture": "", "gift": "", "coins": "", "skin": "",
        "commander_uniform": "", "vehicle_component": "", "bp_pay": "0", "chip": "",
        "title": str(hit.get("title") or "主线通关奖励"),
        "content": str(hit.get("content") or "通关奖励已发送至邮箱，请查收。"),
        "code": "", "start_time": str(int(now)),
        "end_time": str(int(now) + 30 * 86400),
        "if_read": "0", "if_received": "0", "remark": "local_main_" + ident, "if_locked": 0,
    }
    mails.append(mail_row)
    try:
        _save_mails()
    except (OSError, ValueError, TypeError):
        # 原子替换未成功：不能让缓存里的未提交邮件被当作发件证据。
        _cache.pop('mails', None)
        raise
    mark_mailed()
    state.log_note("Mission/win 主线首通邮件 mid=%s quest=%s gun=%s"
                   % (mid, ident, gun_head))
    return True


FIRST_MAIN_MISSION_KEY = (1, 0, 1)   # 1-1：campaign=1/emergency=0/sub=1


def _main_mission_entries():
    """5016 主线索引 → 按 key 排序的 [(key, mission_id)]。"""
    idx = _main_story_index()
    return [(key, int(idx[key])) for key in sorted(idx)]


def _main_missions_missing(d):
    """mission_with_user_info 缺失的主线 (key, mission_id) 列表。

    键值为 None / 非 list（坏档）按空列表处理，避免 `_mission_user_row`
    setdefault 拿到 None 后在 for 迭代抛 TypeError 让登录 500。
    """
    have = _mission_groups(_mission_rows_read(d))
    return [(key, mid) for key, mid in _main_mission_entries()
            if _mission_key(mid) not in have]


def settle_main_missions_precreate(d):
    """补齐 196 个主线 mission_with_user_info 缺行（默认锁定，1-1 开放）。

    新补行：is_open='0'、is_close='0'（官方行形由 _mission_user_row 生成，
    id 唯一）；第一个普通关 1-1 的新补行标 is_open='1' 让新号能开打。
    已有行（任何 open/close/胜场）不在此列表，保持原样。返回补行数。
    """
    added = 0
    for key, mid in _main_missions_missing(d):
        row = _mission_user_row(d, mid)
        row["is_open"] = "1" if key == FIRST_MAIN_MISSION_KEY else "0"
        row["is_close"] = "0"
        added += 1
    return added


def settle_main_missions_precreate_now():
    """登录预置全部主线行（196）；无缺行不写盘，幂等。"""
    if not _main_story_index():
        return 0
    with state._lock:
        d = state.load()
        added = settle_main_missions_precreate(d)
        if added:
            state.save(d, "登录自愈：预置主线 mission_with_user_info 缺行（1-1 开放）")
        return added


def settle_mission_unlocks_now():
    """按当前存档的通关、发奖和收集记录补关补信，无缺项时不写盘。"""
    from .factory import _gun_collect_ids
    if (l1().get("_achievement_meta") or {}).get("chapter_mail"):
        _recover_chapter_mail()
    if not _main_story_index():
        return 0
    missions = _mission_index()
    rewards = _main_quest_rewards()
    main_ids = set(_main_story_index().values())

    def pending(d):
        rows = _mission_rows_read(d)
        by_mid = _mission_groups(rows)
        campaign = _mission_campaign_progress(d)
        mailed = d.get("main_quest_mailed")
        if not isinstance(mailed, dict):
            mailed = {}
        # 只有伴随本地首胜持久化的明确未发证据，才能越过旧档的持有/图鉴防重。
        undelivered = d.get('main_quest_mail_pending')
        if not isinstance(undelivered, dict):
            undelivered = {}
        _, owned = _gun_collect_ids(d)
        gun_rows = d.get("gun_with_user_info")
        if isinstance(gun_rows, list):
            iter_guns = gun_rows
        elif isinstance(gun_rows, dict):
            iter_guns = gun_rows.values()
        else:
            iter_guns = []
        owned.update(str(g.get("gun_id")) for g in iter_guns
                     if isinstance(g, dict))

        def needs_unlock(tmid):
            matches = by_mid.get(_mission_key(tmid))
            return not matches or any(map(_mission_locked, matches))

        for row in rows:
            if state._int_or_zero(row.get("win_counter")) <= 0:
                continue
            mid = _mission_key(row.get('mission_id'))
            if not mid or mid not in main_ids:
                continue
            # 已确认的主线胜场是后继解锁的证据，旧行的锁标志不抹去胜场。
            mission = missions.get(str(mid))
            targets, advance = _story_progress(mission)
            # 已有后继也要补足真正跨章的游标；普通首通仍按解锁行数计。
            unlock = any(needs_unlock(t) for t in targets) or (
                advance > max(campaign, _mi_int(mission, "campaign")))
            reward = rewards.get(mid)
            if reward and (mailed.get(reward[0]) or (reward[1] in owned and undelivered.get(reward[0]) != mid)):
                reward = None
            if unlock or reward:
                yield mid, unlock, reward

    def events(d):
        delta, targets = _event_progress(d)
        done = {_mission_key(r.get("mission_id")) for r in _mission_rows_read(d)
                if _closed(r) or _available(r)}
        return delta, {m for m in targets - done if not missions[str(m)].get("open_mission_items")}

    def apply(d):
        delta, targets = events(d)
        _apply_event_progress(d, delta, targets)
        total = len(delta) + len(targets)
        # 在锁内重新读取当前进度，避免把预检时的关卡写进另一个存档。
        for mid, unlock, reward in list(pending(d)):
            if unlock:
                try:
                    before = _mission_campaign_progress(d)
                    changed = _unlock_next_missions(d, mid)
                    after = _mission_campaign_progress(d)
                    total += len(changed) or int(after > before)
                except Exception as exc:
                    state.log_note('登录解锁失败 mid=%s: %r' % (mid, exc))
            if reward:
                try:
                    if _grant_main_quest_mail(d, mid, state.now(), reward):
                        total += 1
                except Exception as exc:
                    state.log_note('登录首通邮件失败 mid=%s: %r' % (mid, exc))
        return total

    _, total = state.mutate_if(lambda d: any(pending(d)) or any(events(d)), apply,
                               "登录自愈：补解锁主线、活动关与首通邮件")
    return total or 0


def settle_mission_key_schema_now():
    """给空 mission-key 表的新号补静态零值骨架。

    客户端用 mission_key_with_user_info 判断主线列表是否已初始化。正常新号
    从教程拿到初始钥匙；手工清空旧档或官方 PC 导出给新号时，该表可能是
    缺失、{} 或 []，服务端虽已解锁 mission_with_user_info 的下一关，列表
    仍显示「情报未解锁」。真实官方样本 的导出就是 []。

    键全集只从 5016 的钥匙掉落/开门定义提取，值统一为未持有 0；不复制任何
    账号的进度。已有非空表（包括正常老号）不触碰，钥匙计数由客户端回写。
    """
    def needs_schema(d):
        cur = d.get("mission_key_with_user_info")
        return cur is None or (isinstance(cur, (dict, list)) and not cur)

    if not needs_schema(l1()):
        return 0
    keys = _mission_key_schema()
    if not keys:
        return 0

    def apply(d):
        if not needs_schema(d):
            return 0
        d["mission_key_with_user_info"] = keys
        return len(keys)

    return state.mutate(apply, "登录自愈：新号补 mission-key 零值骨架")


def _mission_key_schema():
    try:
        t = stc("5016") or {}
        cols = t.get("columns") or []
        if not cols:
            cols = ((stc("_table_meta") or {}).get("5016") or {}).get(
                "columns") or []
        keys = set()
        for name in ("drop_mission_key", "open_mission_keys"):
            try:
                ci = cols.index(name)
            except ValueError:
                continue
            for row in t.get("rows") or []:
                if not isinstance(row, (list, tuple)) or ci >= len(row):
                    continue
                for tok in re.findall(r"\d+", str(row[ci])):
                    if int(tok) > 0:
                        keys.add(tok)
    except Exception:
        return {}
    return {k: "0" for k in sorted(keys, key=int)}


def _story_result_rows(rows):
    # Lua 用 JsonData.String 读取这五个字段，兼容旧档中的 JSON 数字。
    fields = ("mission_id", "counter", "win_counter", "is_open", "is_close")
    return [dict(r, **{k: str(_mi_int(r, k)) for k in fields}) for r in rows]


def _chapter_mission(mid):
    # 仅接管这三章，不改变 CT、肉鸽、特殊小游戏或其他章节的首胜规则。
    return _mi_int(_mission_row(mid), "campaign") in (-75, -76, -78)


def _chapter_action(fn):
    """普通活动战斗的结算入口。落盘异常必须走 506 拒单分支，不能返回空胜利对象。"""
    @wraps(fn)
    def checked(uid, req, *args, **kwargs):
        import event_control
        mid = _BATTLE.get("mission_id")
        if not _chapter_mission(mid):
            return fn(uid, req, *args, **kwargs)
        with state._lock, event_control._lock:
            if (mid != _BATTLE.get("mission_id") or str(uid) != _BATTLE.get("uid")
                    or not isinstance(req, dict) or req.get("mission_id", mid) != mid
                    or not _uint(req.get("mission_id", mid), positive=True) or _event_closed(mid)):
                return _CONTACT_ERROR
            try:
                return fn(uid, req, *args, **kwargs)
            except (OSError, ValueError):
                return {"__raw_text__": "error:202|活动战斗结算异常，请重试。"}
    return checked


def _deliver_chapter_mail(d):
    """调用方持有玩家锁。L1 里的待发信和胜场同笔提交，不从旧胜场重建。"""
    meta = d.get("_achievement_meta") or {}
    pending = meta.get("chapter_mail")
    if not pending:
        return
    uid = str(state.ui(d)["id"])
    ledger = rogue_card.reward_ledger()
    got = ledger.setdefault(uid, {})
    if any(m["user_id"] != uid for m in pending.values()):
        raise ValueError("活动首胜邮件归属不匹配")
    mails = mails_content(for_update=True)
    # 允许别的业务在故障期间投信。原信已落盘时只补账本，不重复投递。
    titles = {m.get("title") for m in pending.values()}
    existing = {rogue_card._mail_digest(m) for m in mails if m.get("title") in titles}
    seq = max((_mi_int(m, "id") for m in mails), default=0)
    additions = []
    for mail in pending.values():
        if rogue_card._mail_digest(mail) not in existing:
            seq += 1
            additions.append(dict(mail, id=str(seq)))
    if additions:
        mails.extend(additions)
        try:
            _save_mails(expected=mails)
        finally:
            with _lock:
                _cache.pop("mails", None)
    if not pending.keys() <= got.keys():
        got.update(dict.fromkeys(pending, 1))
        _save_mission_reward_ledger(ledger)
    del meta["chapter_mail"]
    state.save(d, "Mission/firstWin delivered")


def _recover_chapter_mail():
    with state._lock:
        _deliver_chapter_mail(state.load())


def _grant_mission_rewards(d, mid, now):
    """活动关首胜奖励：给 mid 与同组低 tier 成员各发一封奖励邮件。

    授予集合 = {mid} ∪ {同组 tier 更低的成员}；tier 0 只授自己。
    逐关查 mission_event_prize_info.prize_id（无行/0 跳过），幂等账本见
    MISSION_REWARD_LEDGER_FILE。返回已发 [(mission_id, prize_id), ...]。
    """
    try:
        mid = int(mid)
    except (TypeError, ValueError):
        return []
    tiers = _mission_reward_tiers()
    by_mission = tiers.get("by_mission") or {}
    entry = by_mission.get(str(mid))
    special = mid in event_routes.TARGETS or mid in rogue_card.MISSIONS
    chapter = not special and _chapter_mission(mid)
    if chapter and str(mid) not in by_mission:
        # 不依赖可选分档文件，缺档时也只按本关的精确映射发放。
        entry = {"tier": 0}
    if not entry and special and mid not in (10417, 10474):
        # 仅本批独立关。没有难度映射时，只授本关可解析的静态奖包。
        entry = {"tier": 0}
    if not isinstance(entry, dict):
        return []
    try:
        tier = int(entry.get("tier") or 0)
    except (TypeError, ValueError):
        tier = 0
    grants = [str(mid)]
    group = str(entry.get("group") or "")
    for other in (tiers.get("groups") or {}).get(group) or []:
        other = str(other)
        if other == str(mid):
            continue
        row = by_mission.get(other)
        if not isinstance(row, dict):
            continue
        try:
            other_tier = int(row.get("tier") or 0)
        except (TypeError, ValueError):
            continue
        if other_tier < tier:
            grants.append(other)
    prizes = _mission_event_prize_index()
    uid = str(state.ui(d).get("id") or "")
    trial = rogue_card.draft(mid)
    ledger = rogue_card.reward_ledger() if chapter or trial is not None else _mission_reward_ledger()
    got = ledger.setdefault(uid, {})
    mails = mails_content(for_update=special or chapter)
    if chapter:
        if not uid or not isinstance(mails, list) or not all(isinstance(m, dict) for m in mails):
            raise ValueError("活动首胜邮件无法投递")
        mails = list(mails)
        # 旧档已经通关的低难度没有本地收据，不能因为新打高难度再补一次。
        grants = [m for m in grants if m == str(mid) or not any(
            str(r.get("mission_id")) == m and _mi_int(r, "win_counter") > 0
            for r in d.get("mission_with_user_info") or [])]
    # mail.json 缺失时mails_content() 返回临时空表且 _save_mails() 没有缓存
    # 可写——此时不发奖，否则账本记了、邮件却丢了。
    can_mail = _cache.get("mails") is not None
    if chapter and not can_mail:
        raise OSError("活动首胜邮箱不可写")
    if not can_mail:
        state.log_note("Mission/win 活动奖励跳过：mail.json 不可写 mid=%s" % mid)
    granted = []
    if trial is not None:
        if not can_mail or not isinstance(mails, list) or not all(isinstance(m, dict) for m in mails):
            raise rogue_card._Invalid
        mails = list(mails)
    if can_mail:
        for grant_mid in grants:
            if grant_mid in got or (trial is not None and grant_mid in d[rogue_card.BOOK].get("mail", {})):
                continue
            prize_id = str(prizes.get(grant_mid) or "").strip()
            if not prize_id.isdigit() or int(prize_id) <= 0:
                if chapter:
                    raise ValueError("活动首胜缺少奖包映射")
                if trial is not None:
                    raise rogue_card._Invalid
                continue
            if chapter or trial is not None:
                from .common import _prize_for_grant
                pkg = _prize_for_grant(prize_id)
                if chapter and not pkg:
                    raise ValueError("活动首胜奖包无效")
            else:
                pkg = _prize_package(prize_id)
            if special and not any(v and v != "0" for v in (pkg or {}).values()):
                if trial is not None:
                    raise rogue_card._Invalid
                continue
            mails.append(_mission_reward_mail_row(
                prize_id, uid, now, mails, pkg))
            got[grant_mid] = 1
            granted.append((int(grant_mid), int(prize_id)))
    if granted and chapter:
        pending = d.setdefault("_achievement_meta", {}).setdefault("chapter_mail", {})
        pending.update((str(gid), mail) for (gid, _), mail in zip(granted, mails[-len(granted):]))
    elif granted and trial is not None:
        trial.rewards = [[str(gid), mail] for (gid, _), mail in zip(granted, mails[-len(granted):])]
    elif granted:
        _save_mission_reward_ledger(ledger)
        _save_mails()
        state.log_note("Mission/win 活动奖励 mid=%s -> %s"
                       % (mid, json.dumps(granted, ensure_ascii=False)))
    # 本组所有成员的 mapped_win_counter 置 1：只更新 L1 已存在的行。
    group_mids = {str(x) for x in
                  ((tiers.get("groups") or {}).get(group) or [])}
    group_mids.add(str(mid))
    for row in d.get("mission_with_user_info") or []:
        if isinstance(row, dict) and str(row.get("mission_id")) in group_mids:
            row["mapped_win_counter"] = "1"
    return granted


def _squad_daily_win(d, mid, mission, boss):
    """5012 简报台。没有下发抽签的单机档只启用 I 级 #1，每个北京日一次。"""
    from .common import _bj_day_start
    if not mission or _mi_int(mission, "duplicate_type") or _mi_int(mission, "if_emergency") == 2:
        return
    tasks = d.get("squad_data_daily")
    if tasks:
        rows = tasks.values() if isinstance(tasks, dict) else tasks if isinstance(tasks, list) else ()
        active = {_mi_int(x, "quest_id") or _mi_int(x, "questId"): x
                  for x in rows if isinstance(x, dict)}
    else:
        if not (any(_mi_int(r, "establish_type") == 502 and _mi_int(r, 'establish_lv') > 0
                    for r in d.get("outhouse_establish_info") or [])
                or any(_mi_int(r, "mission_id") == 79 and _mi_int(r, "win_counter") > 0
                       for r in d.get("mission_with_user_info") or [])):
            return
        active = {1: {}}
    day = _bj_day_start(state.now())
    book = d.setdefault("_career_quests", {})
    if book.get("intel_day") != day:
        book.update(intel_day=day, intel={})
    progress = book["intel"]
    mode = _fi_int(mission.get("if_emergency"), -1)
    actions = {"mission:optional": 1, "mission:%d" % int(mid): 1,
               "slay:optional": _mi_int(_BATTLE, "squad_daily_kills"), "slay:boss": int(boss)}
    if _fi_int(mission.get("campaign"), -1) >= 0 and mode in (0, 1, 3):
        actions[{0: "mission_common_win", 1: "mission_emergent_win",
                 3: "mission_night_win"}[mode]] = 1
    for tid, _, _, condition, need, _, _ in _stc_zip_rows(5012):
        row = active.get(tid)
        gain = actions.get(condition, 0)
        if row is None or not gain or _mi_int(row, "received") or _mi_int(row, "mail"):
            continue
        key = str(tid)
        old = max(_mi_int(progress, key), _mi_int(row, "count"))
        if 0 <= old < need:
            progress[key] = min(need, old + gain)
            if progress[key] == need:
                _quest_tick(d, "complete_squad_daily")


def _career_deployed(mid, rows, *, start=False, draft=None):
    deployed = {_mi_int(r, "team_id"): _mi_int(r, "spot_id") for r in rows
                if _mi_int(r, "team_id") > 0 and _mi_int(r, "spot_id") > 0}
    if not deployed or not _mission_row(mid):
        return
    score = start and -40405 <= _mi_int(_mission_row(mid), "campaign") <= -40401 and _is_score_mission(mid)
    if not score and len(deployed) < 2:
        return

    def apply(d):
        own = {_mi_int(g, "team_id") for g in d.get("gun_with_user_info") or []
               if _mi_int(g, "id") > 0 and _mi_int(g, "gun_id") > 0}
        valid = {int(s[0]) for s in _map_spots(mid)}
        spots = {deployed[t] for t in own & deployed.keys() if deployed[t] in valid}
        events = d.get("_career_quests", {}).get("events") or {}
        second = len(spots) >= 2 and not events.get("reinforce_team2")
        if second:
            _rb_tick(d, "reinforce_team2")
        if spots and score and not events.get("participate_theater"):
            _rb_tick(d, "participate_theater")
        return second
    if draft is not None:
        return apply(draft)
    state.mutate(apply, "Mission/deploy career")


def _settle_mission_win(mid, ctx, endpoint="", *, draft=None):
    """胜利结算：整关面板经验（user/free）+ 枪/妖精汇总 + 升榜。

    **结算语义（本轮明确声明的改动，与 HEAD 的差异）**：
    · 整关面板（GameData::AnalysisMissionResult 0x2120f18）会加两笔：
      user_exp（0x212142c UserInfo::set_Exp，missionResult+0x48）与
      free_exp（0x212338c Contains → 0x2123400 存 +0x60 → 0x2123460
      UserInfo::set_globalFreeExp）。这两项在**整关结算**入账一次（HEAD 的
      通关口径），本函数是它们唯一的服务端入账点。
    · 单场面板（BattleResultController::Init）在胜场逐场加 user/gun/fairy/free
      （败场只加 fairy/free），已在每场 Mission/battleFinish 由
      `_credit_battle_exp` 按同一口径入账。user_exp 的本地累加门控是
      BattleResultController.sucess（+0x114，字段序校准；sucess=0 分支落
      ResultLossText，见 mission_battle_finish 的 B 段），即只在胜场发生，
      与服务端只在胜场入账一致。整关结算只从 L1 的 battle_exp_log 汇总
      枪/妖精进结果对象，**不重复入账**。
    · 没有任何 battleFinish 的胜利（空指挥部直占 / 回合条件胜利等）：保持
      HEAD 的整关一次性入账（user/gun/fairy/free），结果对象用同一组数值。
    """
    simulation = _simulation_mid(mid)
    if simulation:
        # 禁止无战局、提前交账、仅客户端报胜或不可判定的兜底进入奖励事务。
        outcome = _mission_result(mid)
        if not outcome or outcome[0] != "win":
            return {}
        ctx = outcome[1]
    # 积分关：结算定分——重算一次并把最终分写进 ctx（下方 payload/
    # mission_with_user_info.type5_score 累加都用这个口径）。
    t5 = _battle_type5_score(mid)
    if mid in zlsr_event.TRAINING:
        t5 = zlsr_event.final_score(mid, t5)
    if t5 is not None:
        _BATTLE["type5_score"] = t5
        ctx = dict(ctx or {})
        ctx["type5_score"] = t5
    # 整关的 _mission_exp：整关面板会加的 user_exp / free_exp 用这份；有战斗
    # 时枪/妖精用 L1 battle_exp_log 里本局逐场入账的累计。
    # A1/A2：给 _mission_exp 一份 L1 快照 + 本局参战枪 id，逐把枪算整关
    # 面板的人形/全局经验（MVP 取最近一场 battleFinish 的 mvp）。
    trial = rogue_card.draft(mid)
    player = trial.player if trial is not None else draft
    _full_d = state.load() if player is None else player
    _full_gids = set()
    for _g in _participating_gun_rows(_full_d):
        if isinstance(_g, dict) and _g.get("id") is not None:
            _full_gids.add(str(_g.get("id")))
    _full_prefix = "%d:%d:" % (int(mid or 0), int(_BATTLE.get("seed") or 0))
    for _k, _v in (_full_d.get("battle_exp_log") or {}).items():
        if (str(_k).startswith(_full_prefix) and isinstance(_v, dict)):
            for _gid in (_v.get("gun") or {}):
                _full_gids.add(str(_gid))
    full_exp = _mission_exp(
        mid, ctx, mvp=_BATTLE.get("last_mvp"),
        gun_ids=sorted(_full_gids), d=_full_d)
    seed = int(_BATTLE.get("seed") or 0)
    exp = {}
    rank = _mission_rank(mid, ctx)
    silver = _mission_silver_ok(mid, ctx)
    # medal2 是客户端本地展示/持久化字段（CommonCombatSettlementController
    # 从 medal4 映射），官方 L1 2425 行全 0；服务端不再写（battle §3.2/§3.3）。
    gun_rows = []
    fairy_rows = []
    unlocked_ids = []

    progress = []
    unlocked_ids = []
    zlsr_rows = []
    chapter = _chapter_mission(mid)

    def result():
        payload = _mission_payload(mid, "win", ctx, exp=exp, rank=rank,
                                   gun_rows=gun_rows, fairy_rows=fairy_rows)
        if zlsr_rows:
            payload["gf_zlsr_after"] = zlsr_rows
        if progress:
            payload["gf_story_rows"] = _story_result_rows(progress)
        if unlocked_ids:
            payload["unlock_mission_ids"] = _int_id_list(unlocked_ids)
        return payload

    def apply(d):
        if simulation:
            run = _simulation_run(d)
            if not run:
                raise _NoAction(_CONTACT_ERROR)
            if run.get("payload"):
                return run["payload"] if run["kind"] == "win" else False
            # 旧服务端可能已在首杀发过，缺少可信数量时不补发、不猜显示值。
            if not _BATTLE.get("simulation_rewarded"):
                pkg = _simulation_grant(d, mid, 1)
                if not pkg:
                    raise _NoAction(_develop_reject("模拟作战奖励无效。"))
                if 1101 <= mid <= 1106:
                    from .defense import _simulation_response
                    awarded = _simulation_response(pkg)
                    if mid <= 1103:
                        exp["gift_item200001_add"] = awarded["gift_item"]["200001"]
                    else:
                        exp["item_squadReport_add"] = awarded["item"]["46"]
        if chapter:
            # 战场文件可能落后于 L1。重放同一局只返回已提交的回执，不加经验、币和胜场。
            _deliver_chapter_mail(d)
            meta = d.setdefault("_achievement_meta", {})
            phase = _enemy_phase()[:2]
            previous = meta.get("chapter_win") or {}
            if previous.get("phase") == phase:
                return previous["payload"]
        if _event_closed(mid):
            return False
        if mid in zlsr_event.MISSIONS and not zlsr_event.credit(d, mid):
            return False
        if not rogue_card.settle(d, mid, True):
            return False
        if mid in event_routes.TRACKED and not event_routes.valid(d, mid):
            return False
        # 本局逐场入账日志（与入账在同一次 L1 写盘里保存，见 _credit_battle_exp）。
        log = d.get("battle_exp_log") or {}
        prefix = "%d:%d:" % (int(mid or 0), seed)
        entries = [v for k, v in log.items()
                   if str(k).startswith(prefix) and isinstance(v, dict)]
        fought = bool(entries)
        # 整关面板两笔：user_exp（0x212142c set_Exp）与 free_exp
        # （0x212338c → 0x2123460 set_globalFreeExp），在整关各加一次。
        add_commander_experience(d, full_exp.get("user_exp") or 0)
        exp["user_exp"] = int(full_exp.get("user_exp") or 0)
        exp["free_exp"] = _add_free_exp(d, full_exp.get("free_exp") or 0)
        if fought:
            # 枪/妖精已在逐场入账，这里只从日志汇总进结果对象。
            gun_acc = {}
            fairy_acc = {}
            for v in entries:
                for gid, n in (v.get("gun") or {}).items():
                    gun_acc[str(gid)] = (int(gun_acc.get(str(gid)) or 0)
                                         + int(n or 0))
                for fid, n in (v.get("fairy") or {}).items():
                    fairy_acc[str(fid)] = (int(fairy_acc.get(str(fid)) or 0)
                                           + int(n or 0))
            exp["gun_exp"] = max(gun_acc.values()) if gun_acc else 0
            exp["fairy_exp"] = max(fairy_acc.values()) if fairy_acc else 0
            for g in d.get("gun_with_user_info") or []:
                gid = str(g.get("id"))
                if gid in gun_acc:
                    gun_rows.append({
                        # A1：规格要求 add_gun_exp 每行 {gun_id, exp}；
                        # gun_with_user_id/gun_exp/gun_life 是既有客户端
                        # （自动自律/回放链）读法，两套键同时给，互不破坏。
                        "gun_id": int(g.get("id") or 0),
                        "exp": int(gun_acc[gid]),
                        "gun_with_user_id": int(g.get("id") or 0),
                        "gun_exp": int(gun_acc[gid]),
                        "gun_life": int(g.get("life") or 0),
                    })
            rows = d.get("fairy_with_user_info") or {}
            if isinstance(rows, dict):
                rows = list(rows.values())
            for f in rows:
                if not isinstance(f, dict):
                    continue
                xid = str(f.get("id"))
                if xid in fairy_acc:
                    fairy_rows.append({
                        "fairy_with_user_id": int(f.get("id") or 0),
                        "fairy_exp": int(fairy_acc[xid]),
                    })
        else:
            # 无战斗胜利：HEAD 的整关一次性入账（本局没有任何逐场记录）。
            # A1：有 per_gun 时逐把枪按公式入账（无 battleFinish ⇒ 无 MVP，
            # 队长走 _battle_leader_gun_id 的显式来源；都查不到时按 1 倍）。
            exp["gun_exp"] = int(full_exp.get("gun_exp") or 0)
            exp["fairy_exp"] = int(full_exp.get("fairy_exp") or 0)
            _no_fight_per_gun = full_exp.get("per_gun") or {}
            for g in _participating_gun_rows(d):
                try:
                    old = int(g.get("gun_exp") or 0)
                except (TypeError, ValueError):
                    old = 0
                _raw_add = _no_fight_per_gun.get(
                    str(g.get("id")), exp.get("gun_exp") or 0)
                # 规格 A2.4：_mission_exp 的 per_gun 是
                # {"exp": n, "free": m}（兼容旧口径直接给 int）。
                if isinstance(_raw_add, dict):
                    _raw_add = _raw_add.get("exp")
                try:
                    add = int(_raw_add or 0)
                except (TypeError, ValueError):
                    add = 0
                add = _advance_gun_exp(g, add, d)
                gun_rows.append({
                    "gun_id": int(g.get("id") or 0),
                    "exp": add,
                    "gun_with_user_id": int(g.get("id") or 0),
                    "gun_exp": add,
                    "gun_life": int(g.get("life") or 0),
                })
            for f in _participating_fairy_rows(d):
                try:
                    old = int(f.get("fairy_exp") or 0)
                except (TypeError, ValueError):
                    old = 0
                new = old + int(exp.get("fairy_exp") or 0)
                f["fairy_exp"] = str(new)
                f["fairy_lv"] = str(min(100, _fairy_lv_by_exp(new)))
                fairy_rows.append({
                    "fairy_with_user_id": int(f.get("id") or 0),
                    "fairy_exp": int(exp.get("fairy_exp") or 0),
                })
        row = _mission_user_row(d, mid)
        # 首胜口径：在自增 win_counter 之前取旧值（活动奖励只看首胜）。
        first_win = _mi_int(row, "win_counter") == 0
        row["counter"] = str(_mi_int(row, "counter") + 1)
        row["win_counter"] = str(_mi_int(row, "win_counter") + 1)
        # 主线发送本次解锁的 id；Lua 还需要本关和可投递后继的行（含重打和末关）。
        # 活动钥匙/门槛单独结算，付费关保留独立扣费入口。
        try:
            mission = _mission_row(mid) or {}
            targets = None
            if _mi_int(mission, "campaign") < 0:
                if int(mid) in _event_graph()[0] and not _closed(row):
                    _ensure_open(d, mid)
                    picked, extra = event_routes.credit(d, mid) if mid in event_routes.TRACKED else (None, None)
                    reported = (ctx.get("win_type_ids") if mid in roast_event.MISSIONS
                                else _BATTLE.get("req_win_type_ids"))
                    delta, eligible = _event_progress(d, mid, reported, picked, extra)
                    targets = {t for t in eligible if not _mission_row(t).get("open_mission_items")}
                    _apply_event_progress(d, delta, targets)
                    if first_win:
                        for iid, qty in _guaranteed_items(mission).items():
                            _grant_inventory_item(d, iid, qty)
            else:
                unlocked_ids[:] = _int_id_list(_unlock_next_missions(d, mid))
                if int(mid) in _main_story_index().values():
                    if not _closed(row):
                        _ensure_open(d, mid)
                    targets, _ = _story_progress(mission)
            if targets is not None:
                ids = set(targets) | {int(mid)}
                progress.extend(r for r in _mission_rows_read(d)
                                if _mission_key(r.get("mission_id")) in ids and _available(r))
        except Exception as exc:
            if (mid in event_routes.TRACKED or mid in zlsr_event.MISSIONS
                    or mid in rogue_card.MISSIONS or chapter):
                raise
            state.log_note('胜利解锁失败 mid=%s: %r' % (mid, exc))
        if first_win:
            reward = _main_quest_rewards().get(int(mid))
            if reward:
                pending = d.get('main_quest_mail_pending')
                if not isinstance(pending, dict):
                    pending = d['main_quest_mail_pending'] = {}
                pending[reward[0]] = int(mid)
                try:
                    _grant_main_quest_mail(d, mid, state.now(), reward)
                except Exception as exc:
                    if trial is not None:
                        raise
                    # 与本次胜场同盘：邮箱失败不能把明确待发的奖励变成历史猜测。
                    state.log_note('胜利首通邮件失败 mid=%s: %r' % (mid, exc))
            else:
                try:
                    _grant_main_quest_mail(d, mid, state.now())
                except Exception as exc:
                    if trial is not None:
                        raise
                    state.log_note('胜利首通邮件失败 mid=%s: %r' % (mid, exc))
        # 活动关卡通关掉落对应活动代币/勋章（仅对 event_control 开启的活动生效）。
        try:
            import event_control
            mrow = _mission_row(mid)
            camp_id = _mi_int(mrow, "campaign", 0) if mrow else 0
            ev_drops = event_control.stage_clear_tokens(camp_id)
            if ev_drops and (first_win or mid not in minigame_t2.GROUP):
                for _iid, _qty in ev_drops:
                    state.add_item(d, _iid, _qty)
                state.log_note("Mission/win 活动代币掉落 mid=%s camp=%s -> %s"
                               % (mid, camp_id, json.dumps(ev_drops)))
        except Exception:
            if trial is not None or chapter:
                raise
        # 任务进度：胜利键。
        #   · mission = 5188 identity=4「通过任意关卡2次」（type=mission,
        #     count=2，官方文案「通过任意关卡」；自律作战不经过本函数）。
        #     2026-11-20 设备账本实证当天抽中 identity=4 却永远 0/2。
        #   · s_win = S 评价：_mission_rank 的 5 = 卓越（金星），5188 identity=2
        #     「以S评价赢得8场战斗」/ 5189 identity=3「累计以S评价赢得8场战斗」。
        #   · win_boss = 5189 identity=2「累计消灭1个首领单位」（type=win_boss,
        #     count=1）；5016.boss_team_id 是本关 BOSS 敌队 id（>1 才当真实 id，
        #     1 是哨兵），battleFinish 的 enemy_died 分支把被清空的敌队 id 记进
        #     killed_enemy_teams，命中即说明本局消灭 BOSS 队。
        # 2026-12-15 修复（B1.7）：
        #   · 删除每场胜利固定 +1 的 win_normal/win_enemy 泛键，以及资源关
        #     胜利记模拟作战的错误埋点（模拟作战只由 defense.py 的
        #     _simulation_grant / _trial_sweep 记，不含融合演习）。
        #   · win_normal / win_enemy 是 5188 identity=1「战斗胜利情况下消灭50个
        #     普通单位」/ 5189 identity=1「累计消灭50个普通单位」的官方文案，
        #     按 ctx.enemydie_num 的击杀数记：kills=max(0,enemydie_num)，
        #     若本局 BOSS 被击杀则扣除 1 个首领单位（normal_kills）。
        # 注意 operation 不在这里记（Operation/finishOperation 记）。
        mrow = _mission_row(mid) or {}
        win_keys = ["mission"]
        if int(rank) >= 5:
            win_keys.append("s_win")
        boss_tid = _mi_int_first(mrow, "boss_team_id")
        killed = [int(x) for x in
                  (_BATTLE.get("killed_enemy_teams") or [])
                  if str(x).lstrip("-").isdigit()]
        boss_killed = bool(boss_tid > 1 and boss_tid in killed)
        if boss_killed:
            win_keys.append("win_boss")
        _quest_tick(d, *win_keys)
        _squad_daily_win(d, mid, mrow, boss_killed)
        if _mi_int(mrow, "campaign") == -10006 and int(mid) in (11482, 11483):
            _rb_tick(d, "vehicle_shooting_range")
        kills = max(0, _mi_int(ctx or {}, "enemydie_num", 0))
        normal_kills = max(0, kills - (1 if boss_killed else 0))
        if normal_kills > 0:
            _quest_tick(d, "win_normal", n=normal_kills)
            _quest_tick(d, "win_enemy", n=normal_kills)
        # 活动关首胜奖励（邮件）：模拟作战 if_emergency==2 不发；幂等账本
        # mission_reward_ledger.json 保证同一 uid/同一关只发一次。
        if first_win and mid != 10417 and _mi_int(_mission_row(mid) or {}, "if_emergency") != 2:
            _grant_mission_rewards(d, mid, state.now())
        row["bestrank"] = str(max(_mi_int(row, "bestrank"), int(rank)))
        if int(rank) >= 3:
            row["medal1"] = "1"
        # medal4 = 银牌条件达成（与 rank 解耦）；medal2 交给客户端。
        if silver:
            row["medal4"] = "1"
        row["type5_score"] = str(_mi_int(row, "type5_score")
                                 + int(ctx.get("type5_score") or 0))
        # 积分关 score_prize（5016 col81）：阈值形按本局分、奖励形首胜，
        # 逐档入账（防重键见 _score_prize_grant）。
        prizes = _score_prize_grant(d, mid, int(ctx.get("type5_score") or 0))
        if mid in zlsr_event.MISSIONS:
            zlsr_rows.extend(zlsr_event.sync_rows(d, mid))
        if prizes:
            state.log_note(
                "Mission/win mid=%s score=%s score_prize 发放 %s 档"
                % (mid, ctx.get("type5_score"), len(prizes)))
        if simulation:
            payload = result()
            d.setdefault("_achievement_meta", {})["simulation"] = dict(
                phase=run["phase"], kind="win", payload=payload)
            d["mission_act_info"] = None
            return payload
        if chapter:
            payload = result()
            meta["chapter_win"] = dict(phase=phase, payload=payload)
            d["mission_act_info"] = None
            return payload
        return True

    # 既有 l1.changes.log 字段保持 HEAD 口径（exp/free 记 _mission_exp 的整关值；
    # 实际入账在 apply 里按上限/日志计算，日志字段与 HEAD 一样是配置值）。
    committed = apply(player) if player is not None else state.mutate(
        apply, "Mission/win mid=%s rank=%s exp=%s free=%s"
        % (mid, rank, full_exp.get("user_exp"), full_exp.get("free_exp")))
    if not committed and (mid in event_routes.TRACKED or mid in zlsr_event.MISSIONS
                          or mid in rogue_card.MISSIONS or chapter or simulation):
        return {}
    payload = committed if chapter or simulation else result()
    if chapter:
        _recover_chapter_mail()
    _battle_settle_log("win", mid, endpoint, [], "win_rank_%s_%s"
                       % (rank, (ctx or {}).get("reason") or ""))
    _remember_mission_result(mid, "win", payload)
    if chapter or simulation:
        _finish_battle(mid, draft=draft, cleared=True)
    else:
        _finish_battle(mid)
    return payload


def _settle_mission_lose(mid, ctx, endpoint="", *, draft=None):
    """失败结算：只 counter+1；不加经验、不加 win_counter、不升榜。"""
    def apply(d):
        if _event_closed(mid) or not rogue_card.settle(d, mid, False):
            return False
        row = _mission_user_row(d, mid)
        row["counter"] = str(_mi_int(row, "counter") + 1)
        return True

    trial = rogue_card.draft(mid)
    player = trial.player if trial is not None else draft
    payload = _mission_payload(mid, "lose", ctx or {})
    reason = (ctx or {}).get("reason")
    terminal = _BATTLE.get("terminal_defeat") if reason == "no_team" else None
    settled = None
    if terminal is not None:
        settled = {"uid": str(_BATTLE.get("uid") or ""), "mission_id": mid,
                   "kind": "lose", "payload": payload, "terminal_defeat": terminal}

    def apply_terminal(d):
        if not apply(d):
            return False
        # 败场计数与结算收据同盘提交；战斗盘只投影清场结果。
        d["mission_act_info"] = None
        d["_battle_terminal_loss"] = settled
        return True

    note = "Mission/lose mid=%s reason=%s" % (mid, reason)
    if player is not None:
        committed = apply_terminal(player) if settled is not None else apply(player)
    elif settled is not None:
        with state._lock:
            d = state.load()
            previous = d.get("_battle_terminal_loss")
            if (isinstance(previous, dict) and previous.get("uid") == settled["uid"]
                    and previous.get("mission_id") == mid
                    and previous.get("terminal_defeat") == terminal):
                settled = previous
                payload = settled["payload"]
                committed = True
            else:
                committed = apply_terminal(d)
                state.save(d, note)
    else:
        committed = state.mutate(apply, note)
    if not committed and mid in rogue_card.MISSIONS:
        return {}
    if _simulation_mid(mid) and player is not None:
        player.setdefault("_achievement_meta", {})["simulation"] = dict(
            phase=_simulation_phase(), kind="lose", payload=payload)
    _battle_settle_log("lose", mid, endpoint, [],
                       "lose_%s" % (reason or ""))
    _remember_mission_result(mid, "lose", payload)
    if settled is None:
        _finish_battle(mid, draft=draft)
    else:
        _BATTLE["last_result"]["terminal_defeat"] = terminal
        _finish_battle(mid, l1_cleared=True)
    return payload


def _attach_mission_result(resp, uid=None, endpoint="", *, draft=None):
    """给 startTurn/startEnemyTurn/endEnemyTurn/teamMove 的响应挂结算块。

    结算对象之外**必须在响应顶层补齐** `win_type_ids` / `guns`：
    `RequestStartTurnHandle` 收到作战结果时调
    `GameData.AnalysisMissionResult` → `MissionResult.LoadWinTypes`，后者从
    **响应顶层**读 win_type_ids；只在 mission_win_result/mission_lose_result
    对象内给值时顶层缺失，LoadWinTypes 抛 NRE（2026-11-24 14:41:24 实机
    logcat：回合耗尽判负那一帧
    `RequestStartTurnHandle → AnalysisMissionResult → LoadWinTypes` 整段异常），
    结算面板不显示、客户端停在「回合04」而服务端已清战场。
    这与 abortMission 的 `_abort_top_level_keys` 是同一个客户端读取口径，
    任何带整关结果的响应都适用（不是某张图的补丁）。
    """
    mid = int(_BATTLE.get("mission_id") or 0)
    res = _mission_result(mid)
    if not res:
        return resp
    kind, ctx = res
    # 参战枪 id 必须在结算清空前捕获（_settle_mission_* → _finish_battle 会清账本）。
    gun_ids = [str(x) for x in (_BATTLE.get("battle_gun_ids") or [])]
    _turn_before = _BATTLE.get("turn")
    if kind == "win":
        payload = _settle_mission_win(mid, ctx, endpoint, draft=draft)
    else:
        payload = _settle_mission_lose(mid, ctx, endpoint, draft=draft)
    resp["mission_win_result" if kind == "win" else "mission_lose_result"] = payload
    try:
        resp.update(_abort_top_level_keys(payload, gun_ids, draft=draft))
    except Exception as _e:  # 顶层附加键失败不阻断主响应
        print("[battle] attach mission result top-level keys error: %s" % _e,
              flush=True)
    # 验收取证：结果下发到哪个端点、回合、顶层 win_type_ids 是否补齐。
    print("[battle] attach mission result mid=%s kind=%s turn=%s "
          "top_win_type_ids=%s top_guns=%s"
          % (mid, kind, _turn_before, resp.get("win_type_ids"),
             len(resp.get("guns") or [])), flush=True)
    return resp


def _replay_pending_result(resp, uid=None, tag=""):
    """回放「battleFinish 当场结算、客户端下一帧才消费」的结果块（第 23 轮）。

    根因（第 22 轮实机 5 杀判胜、WIN 全局面板不弹）：
      battleFinish 当场判胜时 mission_win_result 挂在 battleFinish 响应上，
      但 `RequestBattleFinishHandle`(0x2168070) **不调 AnalysisMissionResult**
      （docs/re2/battle_research.md §1.1：该 handler 全函数 grep
      AnalysisMissionResult = 0；真正消费整关结果的是下一帧的
      RequestEndAllFriendTurnHandle / RequestStartTurnHandle /
      RequestMoveTeamHandle）。而 `_finish_battle` 已清场（mission_id=0），
      之后客户端回地图的任何回合请求都走空壳 → WIN/LOSE 面板永远不弹，
      客户端停在「回合03 已消灭5」与已清场的服务端脱节。

    修法：battleFinish 结算时 payload 已存 last_result（_remember_mission_result
    → 进程内 + battle_state.json 落盘）。本 helper 在 **startTurn**（用户定案
    2026-11-22 的判胜投递端点：RequestStartTurnHandle 既有 AnalysisDaySpot
    重画通道、又调 AnalysisMissionResult）的清场分支把该块挂回响应，并置
    consumed（随 battle_state 落盘）防每帧重复弹面板。

    口径：
      · mid != 0 时不动作（战斗中的结果仍走 _attach_mission_result 常规路径）；
      · kind=win/lose 同口径（0 弹药强攻判负的 battleFinish 响应同样不被读，
        第 19 轮「判负后客户端继续回合04」遗留与本修法同源）；
      · 顶层键用 _abort_top_level_keys（LoadWinTypes 读顶层 win_type_ids 的
        第 3 轮定案；guns 从 payload.add_gun_exp 提取参战枪 id，再按 L1 现值
        补 life——结算时 _BATTLE.battle_gun_ids 已被清，不能直接复用）；
      · uid 不匹配的旧存档不回放（防跨账号误弹）；
      · startEnemyTurn 不挂（RequestStartEnemyTurnHandle 不在
        AnalysisMissionResult 的 find_callers 里，挂了无人读）；endTurn 不挂
        （用户定案 2026-11-22：endTurn 无重画消费者，结算面板会打断回合循环）。
    """
    if int(_BATTLE.get("mission_id") or 0):
        return resp  # 战斗仍在进行：结果由 _attach_mission_result 常规路径处理
    rec = _BATTLE.get("last_result") or {}
    if not isinstance(rec, dict) or rec.get("consumed") or event_routes.old_result(rec):
        return resp
    mid = int(rec.get("mission_id") or 0)
    kind = rec.get("kind")
    payload = rec.get("payload")
    if not mid or kind not in ("win", "lose") or not isinstance(payload, dict):
        return resp
    rec_uid = str(rec.get("uid") or "")
    if rec_uid and uid and rec_uid != str(uid):
        return resp
    payload = _normalize_mission_payload(payload, mid, kind)
    resp["mission_win_result" if kind == "win" else "mission_lose_result"] = payload
    gun_ids = []
    for g in (payload.get("add_gun_exp") or []):
        try:
            gun_ids.append(int(g.get("gun_with_user_id") or 0))
        except (TypeError, ValueError, AttributeError):
            continue
    try:
        resp.update(_abort_top_level_keys(payload, gun_ids))
    except Exception as _e:  # 顶层附加键失败不阻断主响应
        print("[battle] replay pending result top-level error: %s" % _e,
              flush=True)
    rec["consumed"] = True
    _BATTLE["last_result"] = rec
    receipt = _BATTLE.get("enemy_receipt") or {}
    if tag == "startTurn" and "end" in receipt and "next" not in receipt:
        receipt["next"] = deepcopy(resp)
    if rogue_card.draft(mid) is None:
        _save_battle_state()
    print("[battle] replay pending %s mid=%s on %s top_win_type_ids=%s"
          % (kind, mid, tag, resp.get("win_type_ids")), flush=True)
    return resp


# new_spot_change 的元素字段名（客户端 ChangeSpotType 的 6 个 int）。
# 反汇编 `MissionAction::ReadChangeSpot`(0x182379F50) 的结构是：
#   get_String → Replace('\\','/') → ToObject → get_Count
#   → 循环 get_Item(i) 拿到**对象** → 6× get_Item(字段名).get_Int()
#   → new ChangeSpotType(...)
# 即「装着 JSON 的字符串」，元素是**按字段名取值的对象**，不是数组。
# 字段名本身没逐条解出（ChangeSpotType 的 fieldStart 是 -1 特殊值），
# 所以这里把点位行能给的键全带上：多给键客户端不读，少给才会 get_Item
# 到 null。6 个 int 的语义按 spot_act_info 同口径（spot_id/belong/team_id/
# enemy_team_id/…）——归属变化只需要客户端能把 belong 覆盖掉。
def _spot_change_rows(spots):
    """归属变化 → new_spot_change 的行列表（还没序列化）。"""
    bel = _battle_belong()
    act = {}
    for row in _BATTLE.get("spot_act_info") or []:
        try:
            act[int(row.get("spot_id") or 0)] = row
        except (TypeError, ValueError):
            continue
    out = []
    for sid in spots or []:
        try:
            sid = int(sid or 0)
        except (TypeError, ValueError):
            continue
        if not sid:
            continue
        own = _spot_row_belong(bel.get(sid, 0))
        row = dict(act.get(sid) or {})
        row["spot_id"] = sid
        # belong 与 change_belong 同时给：前者是 spot_act_info 口径，后者是
        # metadata 里实证存在的独立字面量（`change_belong`/`change_belong1`/
        # `change_belong2` 三条），两种读法都覆盖。
        row["belong"] = own
        row["change_belong"] = own
        out.append(row)
    return out


def _spot_change_for(spots):
    """new_spot_change 的值：**装着 JSON 的字符串**（空则回空串）。

    客户端对它是 `get_String()`：给数组/null 会拿不到字符串，`ToObject`
    直接抛；所以调用方必须用 `_put_spot_change` 只在非空时放键。
    """
    rows = _spot_change_rows(spots)
    if not rows:
        return ""
    return json.dumps(rows, separators=(",", ":"), ensure_ascii=False)


def _put_spot_change(resp, spots):
    """有归属变化才往响应里放 new_spot_change；没有就**整个键省略**。

    `RequestStartTurnHandle` 用 `Contains("new_spot_change")` 决定是否调
    `ReadChangeSpot`；放一个 `[]` 或 `""` 进去等于让它去解析非 JSON，
    这是「占领后点位一直不变蓝」的直接原因（旧实现恒发空数组）。
    """
    rows = _spot_change_for(spots)
    if rows:
        resp["new_spot_change"] = rows
    return resp


def _put_change_belong(resp, spots, belong=1):
    """白天图「当场归属变化」通道：change_belong = {"<spot_id>": <int>}。

    客户端 AnalysicsSpotChange 白天分支（0x297b97c）按 get_Keys 逐项
    Int32.Parse(键)→get_Int(值)→SpotAction.set_belong；值必须是 int、键是
    字符串。startTurn 的 handler 不调它（实机 find_callers 全集）；
    GF_ENDTURN_DAY_KEY=lua 时 endTurn 也带这个键，作为
    commonaudio_pcall.lua 里 endTurn 归属重画热修的输入（默认改用官方
    change_belong1，见 mission_end_turn）。teamMove/battleFinish 系响应也带
    这个键。非空才放键。
    """
    rows = {}
    for sid in spots or []:
        try:
            sid = int(sid or 0)
        except (TypeError, ValueError):
            continue
        if sid and str(sid) not in rows:
            rows[str(sid)] = int(belong)
    if rows:
        resp["change_belong"] = rows
    return resp




def _absorb_request_stats(req, endpoint=""):
    """把 accountMission/battleFinish 上报的统计并入战斗账本（只增不减）。

    endpoint 只用于取证日志区分来源（本函数被 mission_battle_finish 与
    mission_account 两处调用）；不参与任何记账逻辑。
    """
    req = req or {}
    if _BATTLE.get("mission_id") in minigame_t2.GROUP or _simulation_mid(_BATTLE.get("mission_id")):
        req = {k: v for k, v in req.items() if k not in ("turn", "enemydie_num", "win_type_ids")}
    for key in ("turn", "gundie_num", "mysquad_die_num", "sangvisdie_num"):
        if key in req:
            _BATTLE[key] = max(_mi_int(_BATTLE, key), _req_int(req, key))
    if "enemydie_num" in req:
        _BATTLE["enemy_kills"] = max(_battle_enemy_kills(),
                                     _req_int(req, "enemydie_num"))
    if _BATTLE.get("mission_id") in roast_event.MISSIONS and "win_type_ids" in req:
        _BATTLE["req_win_type_ids"] = roast_event.reported(req["win_type_ids"])
    elif isinstance(req.get("win_type_ids"), list):
        vals = []
        for x in req["win_type_ids"]:
            try:
                vals.append(int(x))
            except (TypeError, ValueError):
                continue
        _BATTLE["req_win_type_ids"] = vals
    # ===== 第 7 轮 T0：记录请求体里的战斗统计块（只加日志，不改行为）=====
    # 背景：V6-A（单场 BATTLE SETTLEMENT 面板「指挥官经验+0 / 全局经验+0」）的
    # 定位需要这些块——客户端把本场战斗的统计以 1000/1001/1002/1003 四个对象上报
    # （1000=战场/敌方整体统计如敌方等级 "15":82；1002=逐枪；1003=妖精；1001=空），
    # 而服务端此前**完全忽略**它们（本函数只吸收 turn/gundie/enemydie/win_type_ids）。
    # 这里把它们原样打进 logcat，供下一轮反查「客户端本地算经验时哪个输入为 0」。
    # 只记日志：不写入 _BATTLE、不改任何响应、不改控制流、不改返回值。
    # （反汇编已证：客户端单场面板经验由 BattleResultController 本地计算，
    #   RequestBattleFinishHandle(0x2168070) 不读服务端响应里的经验字段；所以
    #   定位「+0」只能靠这些请求体统计块 + 客户端侧插桩，不能靠服务端补响应字段。）
    # 不用 try/except 吞异常：json.dumps 对 dict（json 反序列化产物）不会抛；
    # 若真的抛，那是上游数据异常，应当暴露而不是掩盖。
    # 事件名带实际端点：本函数被 battleFinish 与 accountMission 共用，不能都标成
    # battleFinish（否则 accountMission 的请求会被误标）。
    _blocks = {k: req.get(k) for k in ("1000", "1001", "1002", "1003")
               if k in req}
    if _blocks:
        print("[battle] stats blocks endpoint=%s mid=%s blocks=%s"
              % (endpoint or "-", _BATTLE.get("mission_id") or 0,
                 json.dumps(_blocks, ensure_ascii=False)[:1500]),
              flush=True)


# ================================================================ Mission 族 15 条补齐（2026-11-19）
#
# 与上几段（「路由覆盖补齐」「Gun 族 12 条补齐」「Dorm 族 11 条补齐」）同理：
# 集中追加在文件末尾，避免与并行工作流在文件上部（战斗/任务）的编辑冲突；
# 后续整理再按模块搬进 Mission 段（handlers.py:24102 起的 startTurn/teamMove 一带）。
#
# 信封判据（与上几段一致，来自运行时 dump 反汇编实证的规律）：
#   SuccessHandleData      → WWW::get_text → ConnectionController::CheckONE
#                            （0x27ab950，只认明文 "[]"/"1"）→ 必须 return []
#                            且登记 gfserver.PLAIN_ACK_ROUTES
#   SuccessJsonHandleData  → JsonWWWResultHandler → '#'+gzip 加密 JSON 信封
# 506 的 Mission/guide 有独立 WWW 回调。网关按本次返回值区分关卡确认和旧全局 JSON。
#
# 取证命令（契约逐条给出，本轮用 grep 复核过槽位行号）：
#   grep -n <route> tools/_simrecon_requrls_map.out   # `static+0xNNN slot=…`
#   python tools/findmethod.py <RequestXxx> --all     # 类归属 / midx / VA
#   python tools/keyscan.py <meta> [--all]            # 请求/响应键（空 = 无证据）
# offset/8 = RequestUrls 字段下标；本段所有槽位都落在 0xd8..0x1040 区间。
#
# 低置信（confidence=low）的条目一律是「最小安全骨架」：回结构合法的空对象
# `{}`（本批 requiredKeys 全空），**不编造任何字段值**，实机验证后再定形。


def _mission_move_state_resp():
    """回合/移动类端点的战场态响应（形状同 Mission/friendTeamMove）。

    键集逐字取自 handlers.py:25144-25150（friendTeamMove 的 return，实抓形状），
    六项都是战斗账本里的真值，不是构造值：
      spot_act_info / new_spot_change / ally_instance_info / turn / ap / type5_score。
    （2026-11-20 复核修正：初版漏了 turn，与「逐字取自」的声明不符，已补——
    turn 同 friendTeamMove 取 _BATTLE.get("turn") or 1。）
    """
    return {"spot_act_info": _guard_wire_rows(_battle_spot_act()),
            "ally_instance_info": _ally_instance_rows(),
            "turn": _BATTLE.get("turn") or 1,
            "ap": _BATTLE.get("ap") or 0,
            "type5_score": _BATTLE.get("type5_score") or 0}


def _mission_guide_steps(raw):
    """506 Mission.get_triggerGuide：下划线分组，组号和步号均为 Int32。"""
    if not isinstance(raw, str) or not raw:
        return None
    steps = {}
    for item in raw.split("_"):
        if not re.fullmatch(r"[0-9]{1,10},(?:-1|[0-9]{1,10})", item):
            return None
        group, step = map(int, item.split(","))
        if group in steps or max(group, step) > 2147483647:
            return None
        steps[group] = step
    return steps


def _mission_guide_sync(req):
    mid = req.get("mission_id")
    if type(mid) not in (str, int) or not re.fullmatch(r"[1-9][0-9]{0,9}", str(mid)):
        return
    mid = str(mid)
    steps = _mission_guide_steps(req.get("guide"))
    if not steps or not _mission_row(mid):
        return
    with state._lock:
        d = state.load()
        rows = d.get("mission_guide_info", {})
        if isinstance(rows, list):
            by_id = {}
            for row in rows:
                if not isinstance(row, dict) or not row.get("mission_id"):
                    return
                key = str(row["mission_id"])
                if key in by_id:
                    return
                by_id[key] = row
            rows = by_id
        if not isinstance(rows, dict):
            return
        # 导入档可能用旧键索引。按行内 mission_id 更新，不能覆盖另一关。
        key = next((k for k, row in rows.items()
                    if isinstance(row, dict) and str(row.get("mission_id")) == mid), mid)
        row = rows.get(key, {"mission_id": mid})
        if not isinstance(row, dict) or str(row.get("mission_id")) != mid:
            return
        old = _mission_guide_steps(row["guide"]) if row.get("guide") else {}
        if old is None:
            return
        # 仅合并上报的组。-1 为完成，延迟到达的中间步骤不得重新打开。
        for group, step in steps.items():
            if old.get(group) != -1:
                old[group] = step
        guide = "_".join("%d,%d" % pair for pair in old.items())
        if row.get("guide") == guide:
            return
        rows[key] = dict(row, mission_id=mid, guide=guide)
        d["mission_guide_info"] = rows
        state.save(d, "Mission/guide %s" % mid)


@handler("Mission/abortBreakout")
def mission_abort_breakout(uid, req):
    return breakout.handle("abort", uid, req)


@handler("Mission/breakoutBattleWin")
def mission_breakout_battle_win(uid, req):
    return breakout.handle("win", uid, req)


@handler("Mission/buildingSkillPerformOnDeath")
@_zlsr_action
def mission_building_skill_perform_on_death(uid, req):
    if _BATTLE.get("mission_id") == minigame_t2.GIFTS:
        return minigame_t2.perform(uid, req)
    return field.perform(uid, req, "death")


@handler("Mission/coinBattleFinish")
def mission_coin_battle_finish(uid, req):
    """金币关卡战斗结算。**最小安全骨架 —— 契约未实证，实机验证后再定形。**

    证据来源：
      · 路由：tools/_simrecon_requrls_map.out:271 `static+0x880
        slot=0x7b1f300 'Mission/coinBattleFinish'`；0x880/8 = 272 =
        RequestUrls 字段 idx272 'CoinBattleFinish'；
      · 类归属：遍历全部 382 个 Request* 类型名无 Coin 相关战斗类（只有
        RequestGetBuildCoin 与 UI 类 UICoinBattleSetting）⇒ 信封未实证；
      · 请求键：无对应方法可扫 ⇒ 无证据。
    请求键：无实证。
    响应键：无实证 ⇒ 回空对象 `{}`，不编造字段值。
    落账：不动盘（金币关的奖励表未实证，凭空发奖会污染账本）。
    """
    state.log_note("Mission/coinBattleFinish 请求（契约未实证，回空对象）"
                   "req=%r" % (json.dumps(req, ensure_ascii=False)[:200],))
    return {}


@handler("Mission/coinTeam")
def mission_coin_team(uid, req):
    """金币关卡编队变更。**最小安全骨架 —— 契约未实证，实机验证后再定形。**

    证据来源：
      · 路由：tools/_simrecon_requrls_map.out:270 `static+0x878
        slot=0x7a3b688 'Mission/coinTeam'`；0x878/8 = 271 =
        RequestUrls 字段 idx271 'CoinTeamChanged'；
      · 类归属：同 Mission/coinBattleFinish，全 Request* 类型表遍历无命中
        ⇒ 信封未实证；
      · 请求键：无证据。
    请求键：无实证。
    响应键：无实证 ⇒ 回空对象 `{}`。
    落账：不动盘。
    """
    state.log_note("Mission/coinTeam 请求（契约未实证，回空对象）"
                   "req=%r" % (json.dumps(req, ensure_ascii=False)[:200],))
    return {}


@handler("Mission/endOtherSideTurn")
def mission_end_other_side_turn(uid, req):
    """第三方（other side）回合结束。**最小安全骨架 —— 契约未实证，实机验证后再定形。**

    证据来源：
      · 路由：tools/_simrecon_requrls_map.out:234 `static+0x758
        slot=0x79e30d0 'Mission/endOtherSideTurn'`；0x758/8 = 235 =
        RequestUrls 字段 idx235 'EndThirdTurn'；
      · 注意 RequestOthersideTurnMove 对应的是 0x750（Mission/othersideTurnMove），
        不是本条；本条无同名 Request* 类；
      · 信封：无类归属 ⇒ 按同族 Mission/endEnemyTurn 判 JSON 信封。
    请求键：无实证。
    响应键：无实证 ⇒ 复用同族 Mission/endEnemyTurn（handlers.py:25899-25906）
      的键集 spot_act_info / new_spot_change / type5_score，值取自战斗账本。
      **不挂 _attach_mission_result**：本条路由的回合语义未实证，若在这里触发
      整关结算，可能让一次未证实的动作提前判胜/判负（同族 endEnemyTurn 会挂，
      但它有实抓证据）。结算仍由 battleFinish/abortMission 完成。
    落账：不推进回合号、不落盘。
    """
    return {"spot_act_info": _guard_wire_rows(_battle_spot_act()),
            "type5_score": _refresh_type5_score(
                int(_BATTLE.get("mission_id") or 0))}


@handler("Mission/enemyTurnMove")
def mission_enemy_turn_move(uid, req):
    """已有接战先读盘。仅在显式续步、守军击破前敌后尝试同点的下一场。"""
    from . import battle
    with state._lock:
        battle._recover_contact()
        if (_BATTLE.get("uid") and str(uid) != str(_BATTLE["uid"])) or not isinstance(req, dict):
            return _CONTACT_ERROR
        cache = _BATTLE.get("enemy_turn_cache") or {}
        last = _BATTLE.get("enemy_receipt") or {}
        phase = _enemy_phase()
        if any(k in req and str(req[k]) != str(_BATTLE.get(k))
               for k in ("mission_id", "turn", "seed", "battle_started_ns")):
            return _CONTACT_ERROR
        if cache.get("phase") == phase and cache.get("follow"):
            return deepcopy(cache["response"])
        if (cache.get("phase") == phase == last.get("phase") and "end" not in last
                and not battle._pending_contacts()):
            retry = {x["spot_id"] for x in _BATTLE.get("enemy_receipts", {}).values()
                     if x["phase"] == phase and x["result"][1]}
            if retry:
                before = deepcopy(_BATTLE)
                try:
                    moves = _enemy_move_turn(phase[0], "Mission/enemyTurnMove", persist=False,
                                             player=state.load(), retry_spots=retry)
                    if moves:
                        used = _BATTLE["move_steps"][str(phase[2])]["4"]
                        moved = {x["enemy_instance_id"] for x in moves}
                        used.update({str(i): 1 for i in moved})
                        night = _night_enemy_rows(phase[0])
                        for row in night:
                            if row["enemy_instance_id"] not in moved:
                                row["from_spot_id"] = row["to_spot_id"]
                        cache["response"].update(_mission_move_state_resp(), enemy_move=moves,
                                                 target_moved_step=deepcopy(_BATTLE["move_steps"]),
                                                 enemy_instance_info=_enemy_instance_map(phase[0]),
                                                 night_enemy=night, summon_enemy1=[])
                        cache["follow"] = True
                        battle._persist_battle()
                        return deepcopy(cache["response"])
                except Exception:
                    _BATTLE.clear()
                    _BATTLE.update(before)
                    raise
        return dict(_mission_move_state_resp(), enemy_move=[], ally_move=[],
                    target_moved_step=deepcopy(_BATTLE.get("move_steps", {})))


@handler("Mission/guide")
def mission_guide(uid, req):
    """506 RequestMissionGuide 走 WWW 回调。带关卡号的坏包也不能写全局。"""
    if "mission_id" in req:
        _mission_guide_sync(req)
        return []
    from .index import _sync_guide
    return {"guide": _sync_guide(req, "Mission/guide")}


@handler("Mission/gunAllyBattleSkillSwitch")
def mission_gun_ally_battle_skill_switch(uid, req):
    """友军（gun ally）战斗技能开关。**信封 = JSON（'#'+gzip）**。

    证据来源：
      · 路由：tools/_simrecon_requrls_map.out:224 `static+0x708
        slot=0x799ba10 'Mission/gunAllyBattleSkillSwitch'`；0x708/8 = 225 =
        RequestUrls 字段 idx225 'AllyTeamSwitch'；
      · 类归属：候选类 RequestAllySquadSkillSwitch（findmethod.py --all →
        ['.ctor','Request','SuccessJsonHandleData']）名称只匹配 ally+squadSkill，
        与 gun+allyBattleSkill 不完全同名，属**同族推断非实证**；
      · 请求键：keyscan 109244 空 ⇒ 无证据。
    请求键：无实证。
    响应键：无实证 ⇒ 复用同族 Mission/*SkillPerform 的实现
      （handlers.py:25883-25896 mission_other_skill_perform），该族已覆盖
      *SkillPerform 与 *SkillSwitch 的语义。
    落账：不落盘（开关状态由客户端本地维护，服务端无对应账本字段）。
    """
    return mission_other_skill_perform(uid, req)


@handler("Mission/intelligencePoint")
def mission_intelligence_point(uid, req):
    """按 5016 的 open_mission_items 扣费。同一战役的映射关卡共用一次解锁。"""
    invalid = {"__raw_text__": "error:1|该关卡无法使用情报点解锁。\n"}
    mid = next((str(req[k]).strip() for k in ("mission_id", "id", "mission", "missionId")
                if req.get(k) is not None), "")
    try:
        missions = _mission_index()
    except (OSError, TypeError, ValueError):
        return invalid
    row = missions.get(mid)
    camp = _mi_int(row, "campaign")
    if camp not in (-31, -32, -33):
        return invalid
    costs = {}
    for token in str(row.get("open_mission_items") or "").split(","):
        pair = token.split(":")
        if len(pair) != 2:
            return invalid
        iid, qty = (_arg_int(v.strip()) for v in pair)
        if not iid or not qty or min(iid, qty) <= 0:
            return invalid
        costs[iid] = costs.get(iid, 0) + qty

    group = _mi_int(row, "mapped_mission_id")
    mids = [mid]
    if group > 0:
        mids = [key for key, r in missions.items()
                if _mi_int(r, "campaign") == camp and _mi_int(r, "mapped_mission_id") == group]

    def apply(d):
        existing = {str(r.get("mission_id")): r for r in d.get("mission_with_user_info") or []
                    if isinstance(r, dict)}
        if _closed(existing.get(mid)):
            return invalid
        if row.get("open_mission_keys"):
            if _event_closed(mid) or int(mid) not in _event_progress(d)[1]:
                return invalid
        missing = [key for key in mids if not _available(existing.get(key))]
        # 重试或修复旧档的同组缺行时不二次扣费。首次解锁先校验全部道具。
        if len(missing) == len(mids):
            if any(_item_num(d, iid) < qty for iid, qty in costs.items()):
                return {"__raw_text__": "error:1|情报点不足。\n"}
            for iid, qty in costs.items():
                state.add_item(d, iid, -qty)
        for key in missing:
            if not _closed(existing.get(key)):
                _ensure_open(d, key)
        return {}

    return state.mutate(apply, "Mission/intelligencePoint mid=%s" % mid)


@handler("Mission/missionGroupReset")
def mission_group_reset(uid, req):
    return event_routes.reset(uid, req)


@handler("Mission/myforceActiveSpecialSkill")
def mission_myforce_active_special_skill(uid, req):
    """我方（myforce）主动特殊技能。**信封 = JSON（'#'+gzip）**。

    证据来源：
      · 路由：tools/_simrecon_requrls_map.out:209 `static+0x690
        slot=0x7a17ef8 'Mission/myforceActiveSpecialSkill'`；0x690/8 = 210 =
        RequestUrls 字段 idx210 'BuffSangvischipSpecialSkill'；
      · 类归属：候选类 RequestBuffSangvisChipSpecialSkill（findmethod.py --all →
        ['.ctor','Request','SuccessJsonHandleData','CheckAmmoMre',
        '<SuccessJsonHandleData>b__9_0']）与 RequestSangvisChipSpecialSkill
        均属 **sangvis 芯片技能**而非 myforce，属同族推断非实证；
      · 请求键：无证据。
    请求键：无实证。
    响应键：无实证 ⇒ 复用同族 Mission/myforceSkillPerform 的实现
      （handlers.py:25883-25896 mission_other_skill_perform，该族已含
      Mission/myforceSkillPerform 路由）。
    落账：不落盘（同族 handler 也只回战场态）。
    """
    return mission_other_skill_perform(uid, req)


@handler("Mission/noBattleMeet")
def mission_no_battle_meet(uid, req):
    """无战斗遭遇（不交战接触）。**最小安全骨架 —— 契约未实证，实机验证后再定形。**

    证据来源：
      · 路由：tools/_simrecon_requrls_map.out:226 `static+0x718
        slot=0x79e7508 'Mission/noBattleMeet'`；0x718/8 = 227 =
        RequestUrls 字段 idx227 'AllyCuipiBattle'；
      · 类归属：候选类 RequestAllyCuipiBattle（findmethod.py --all →
        ['.ctor','Request','SuccessJsonHandleData']）字段名与路由名不匹配
        （AllyCuipiBattle vs noBattleMeet），仅为位置相邻推断；
      · 请求键：keyscan 无命中。
    请求键：无实证。
    响应键：无实证 ⇒ 回空对象 `{}`。
    落账：不动盘。
    """
    state.log_note("Mission/noBattleMeet 请求（契约未实证，回空对象）"
                   "req=%r" % (json.dumps(req, ensure_ascii=False)[:200],))
    return {}


@handler("Mission/no_skip_winter_activity")
def mission_no_skip_winter_activity(uid, req):
    """506 RequestCredits 只写 mission_id。提前跳过直接退出，不发送请求。"""
    import achievement_system
    import event_control
    if (not isinstance(req, dict) or set(req) != {"mission_id"}
            or not _uint(req["mission_id"], positive=True)):
        return {"__raw_text__": "error:202|片尾请求无效。"}
    mid = req["mission_id"]
    if mid != 11985:
        # 其他活动的已知片尾沿用原确认，不能改写其成就进度。
        if achievement_system.mission_achievements("c_no_skip_activity", mid):
            return {}
        return {"__raw_text__": "error:202|片尾请求无效。"}
    with state._lock, event_control._lock:
        d = state.load()
        if (str(state.ui(d).get("id")) != str(uid) or _event_closed(mid)
                or not any(_mi_int(r, "mission_id") == mid and _mi_int(r, "win_counter") > 0
                           and not _closed(r) for r in d.get("mission_with_user_info") or [])):
            return {"__raw_text__": "error:202|请先完成片尾对应关卡。"}
        recorded = False
        if achievement_system.record_mission(d, uid, "c_no_skip_activity", mid):
            try:
                state.save(d, "Mission/no_skip_winter_activity")
            except OSError:
                return {"__raw_text__": "error:202|片尾记录保存失败，请重试。"}
            recorded = True
    return _achievement_reply({}) if recorded else {}


@handler("Mission/organizePackage")
def mission_organize_package(uid, req):
    return breakout.handle("organize", uid, req)


# ================================================================ Mission-2 批
# 契约来源：本批 15 条全部 envelope=json（类归属均带 SuccessJsonHandleData，
# 无一条是 SuccessHandleData），故 plainAcks 为空、本段不调用 _ensure_plain_ack。
# 信封判定依据见 handlers.py:40378-40383 的同一段说明（gfserver.py:2826-2834：
# 不在 PLAIN_ACK_ROUTES 的路由自动走 '#'+gzip）。
# 取证命令（契约逐条给出）：
#   grep -n <route> tools/_simrecon_requrls_map.out   # `static+0xNNN slot=…`
#   python tools/findmethod.py <RequestXxx> --all     # 类归属 / midx / VA
#   python tools/clsfields.py --exact <RequestXxx>    # 请求字段表
# offset/8 = RequestUrls 字段下标。low 条目一律是最小安全骨架：回结构合法的
# 空对象 `{}` 或同族已实证键集，**不编造任何字段值**。


def _mission_req_dict(req):
    """请求体归一化成 dict（本批 low-confidence 端点用）。

    本批多条路由的请求体是客户端内联 LitJson 构造、形状无实证，理论上可能
    是裸数组；既有同族 handler（如 mission_team_move handlers.py:24130）
    都直接 `req.get(...)`，遇数组会 AttributeError → 500。这里统一在入口
    把非 dict 归一成空 dict（= 骨架行为），不改动任何既有 handler。
    """
    return req if isinstance(req, dict) else {}


def _mission_fix_id_list(req, *keys):
    """从修复类请求里收集待修实例 id（Mission/quickFix* 三条共用）。

    形态容错（三种都吃，对应 mission_quick_fix_gun handlers.py:36619-36631 的
    既有做法）：裸 id / 裸数组 / {id: 1} 形态的字典 / 含 id 键的对象数组。
    `listGuns`（clsfields 里的字段名）既可能是 id 数组也可能是对象数组，
    两种都按内层 id 键优先解析。返回纯十进制字符串列表，空/0 剔除。
    """
    out = []

    def take(v):
        if isinstance(v, dict):
            inner = [v.get(k) for k in ("id", "gun_with_user_id",
                                        "sangvis_with_user_id",
                                        "vehicle_with_user_id")
                     if v.get(k) not in (None, "")]
            if inner:
                out.extend(str(x) for x in inner)
            else:
                # fix_guns 形态 {实例id: 1}：键名就是 id。只认纯数字键——
                # 否则 {vehicle: {...}} 这类「字段名当键」的对象会被误当 id。
                out.extend(str(k) for k in v
                           if str(k).lstrip("-").isdigit())
        elif isinstance(v, list):
            for x in v:
                take(x)
        elif v not in (None, ""):
            out.append(str(v))

    # 请求体可能是裸数组（内联 LitJson 构造，形状未实证）：数组按元素解析，
    # 只有 dict 才按键取。避免 `key in req` 在数组上退化成元素相等匹配。
    if isinstance(req, list):
        take(req)
        return [x for x in out if x and x != "0"]
    if not isinstance(req, dict):
        return []
    for key in keys:
        if key in req:
            take(req.get(key))
    return [x for x in out if x and x != "0"]


def _mission_fix_state_resp():
    """修复、增援共用的战场态。回当前点位、剩余行动点和积分，不推进回合。"""
    return {"spot_act_info": _guard_wire_rows(_battle_spot_act()),
            "ap": _BATTLE.get("ap") or 0,
            "type5_score": _BATTLE.get("type5_score") or 0}


@handler("Mission/othersideTurnMove")
def mission_otherside_turn_move(uid, req):
    """第三方（other side）回合移动。**信封 = JSON（'#'+gzip）**。

    证据来源：
      · 类归属 RequestOthersideTurnMove（tools/findmethod.py Otherside →
        .Request midx=109908 / .SuccessJsonHandleData midx=109909；方法名以
        SuccessJsonHandleData 结尾 ⇒ JSON 信封）；
      · clsfields --exact RequestOthersideTurnMove 只有 jsonData 一个业务字段
        ⇒ 请求体由内联 LitJson 构造，键名无实证；
      · 路由槽 tools/_simrecon_requrls_map.out:233 `static+0x750
        'Mission/othersideTurnMove'` → RequestUrls 第 234 字段 ThirdTurnMove。
    请求键：无实证（requiredKeys 空）。
    响应键：复用同族 Mission/friendTeamTurn（handlers.py:25137-25147）的战场态
      六键 spot_act_info / new_spot_change / ally_instance_info / turn / ap /
      type5_score（helper 见 handlers.py:40395 `_mission_move_state_resp`）。
    落账：**不移动第三方单位、不推进回合号**——同 Mission/enemyTurnMove
      （handlers.py:40607-40635）的口径：第三方位置账本的写入口径未实证，
      动它会让客户端本地模拟与服务器下发不一致。请求里的 from/to 只进日志。
    """
    frm = _arg_int(_mission_req_dict(req).get("from_spot_id"), 0) or 0
    to = _arg_int(_mission_req_dict(req).get("to_spot_id")
                  or _mission_req_dict(req).get("target_spot_id"), 0) or 0
    print("[battle] othersideTurnMove from=%s to=%s（未实证，只回态不移动）"
          % (frm, to), flush=True)
    return _mission_move_state_resp()


@handler("Mission/pauseTurnTime")
def mission_pause_turn_time(uid, req):
    """回合倒计时暂停。**最小安全骨架 —— 契约未实证，实机验证后再定形。**

    证据来源：
      · 路由槽 tools/_simrecon_requrls_map.out:240 `static+0x788
        'Mission/pauseTurnTime'`；0x788/8 = 241 = RequestUrls 字段 idx241
        'PauseTurn'；
      · 信封：python tools/findmethod.py Pause 与 clsfields PauseTurn 均无任何
        Request* 类（客户端此处只做本地倒计时 UI，无 typed 请求类）⇒ 信封
        无类归属可判，按同族回合类端点 mission_start_turn（handlers.py:24084）
        / endTurn 均为 JSON 暂定；
      · 请求键：无对应方法可扫 ⇒ 无证据（requiredKeys 空）。
    请求键：无实证（只记日志，不解析）。
    响应键：无实证 ⇒ 回空对象 `{}`（结构合法的 JSON 字典；客户端若在取键前
      带 Contains 守卫则不会 NRE）。不编造字段值。
    落账：不动盘（倒计时由客户端本地维护，服务端无暂停账本）。
    """
    state.log_note("Mission/pauseTurnTime 请求（契约未实证，回空对象）"
                   "req=%r" % (json.dumps(req, ensure_ascii=False)[:200],))
    return {}


@handler("Mission/quickFixSangvis")
def mission_quick_fix_sangvis(uid, req):
    """战役内铁血（Sangvis）快速修复。**信封 = JSON（'#'+gzip）**。

    证据来源：
      · 类归属 RequestMissionFixSangvis（tools/findmethod.py MissionFix →
        .Request midx=109877 / .SuccessJsonHandleData midx=109878 ⇒ JSON 信封）；
      · clsfields --exact RequestMissionFixSangvis 字段：spotId / teamId /
        listGuns；
      · 路由槽 tools/_simrecon_requrls_map.out:157 `static+0x4f0`。
    请求键：spotId / teamId / listGuns（metadata 字段表；线上 JSON 键名是
      snake_case 还是 PascalCase **未实抓**，故 list_guns 等写法一并容错）。
    响应键：回同族 Mission/reinforceTeam 的四键（handlers.py:25161-25163，
      helper `_mission_fix_state_resp`）——本路由响应键未实证，取已实证同族形状。
    落账：按契约复用 gun_fix_guns 的 {if_quick:1, fix_guns:{id:1}} 口径
      （同 quickFixGun handlers.py:36635-36636）。**边界**：gun_fix_guns 只扫
      L1 gun_with_user_info（handlers.py:16811），铁血实例在
      sangvis_with_user_info，id 不匹配时它静默不落账——铁血修复是否扣快速
      修复契约、以及要写哪些字段都未实证，这里**不臆造**，只如实留痕。
    """
    ids = _mission_fix_id_list(req, "listGuns", "list_guns",
                               "gun_with_user_id", "gun_id", "gun_ids")
    if ids:
        gun_fix_guns(uid, {"if_quick": 1, "fix_guns": {x: 1 for x in ids}})
    else:
        state.log_note("Mission/quickFixSangvis 无可解析实例 id（req=%r）" % (req,))
    return _mission_fix_state_resp()


@handler("Mission/quickFixSquad")
def mission_quick_fix_squad(uid, req):
    """战役内小队快速修复。**信封按 JSON 暂定 —— 契约未实证，实机验证后再定形。**

    证据来源：
      · 路由槽 tools/_simrecon_requrls_map.out:159 `static+0x500
        'Mission/quickFixSquad'`；0x500/8 = 160 = RequestUrls 字段
        'MissionFixSquad'；
      · 但 python tools/findmethod.py MissionFix 只返回 RequestMissionFix /
        RequestMissionFixVehicle / RequestMissionFixSangvis 三个类，**没有**
        RequestMissionFixSquad（hits=11 全列已核）⇒ 信封无法由回调方法名定案。
        候选两种口径冲突：quickFixGun 是明文 ack（handlers.py:36613-36614），
        quickFixSangvis 是 JSON ⇒ 本单元按契约先按 JSON 实现。
    请求键：无实证；按 mission_quick_fix_gun（handlers.py:36619-36631）的多键
      容错解析 id（helper `_mission_fix_id_list`）。
    响应键：同族 Mission/reinforceTeam 四键（helper `_mission_fix_state_resp`）。
      **若实机证明是明文 ack**，本响应体必须改成 `return []` 并登记
      PLAIN_ACK_ROUTES —— 本单元按 ask 规则 5 不改 gfserver.py。
    落账：同 quickFixSangvis，复用 gun_fix_guns 的 {if_quick:1, fix_guns:{id:1}}。
    """
    ids = _mission_fix_id_list(req, "listGuns", "list_guns",
                               "gun_with_user_id", "gun_id", "gun_ids")
    if ids:
        gun_fix_guns(uid, {"if_quick": 1, "fix_guns": {x: 1 for x in ids}})
    else:
        state.log_note("Mission/quickFixSquad 无可解析实例 id（req=%r）" % (req,))
    return _mission_fix_state_resp()


@handler("Mission/quickFixVehicle")
def mission_quick_fix_vehicle(uid, req):
    """战役内载具（机甲）快速修复。**信封 = JSON（'#'+gzip）**。

    证据来源：
      · 类归属 RequestMissionFixVehicle（tools/findmethod.py MissionFix →
        .Request midx=109880 / .SuccessJsonHandleData midx=109881 ⇒ JSON 信封）；
      · clsfields --exact RequestMissionFixVehicle 字段：spotId / vehicle；
      · 路由槽 tools/_simrecon_requrls_map.out:158 `static+0x4f8`。
    请求键：spotId / vehicle（metadata 字段表；线上键名未实抓）。
    响应键：同族 Mission/reinforceTeam 四键（helper `_mission_fix_state_resp`）。
    落账：同 quickFixSangvis 口径复用 gun_fix_guns。**边界**：载具实例在 L1
      vehicle_with_user_info（VEHICLE_INFO_KEY，handlers.py:1922），不在
      gun_with_user_info，id 不匹配时**不落账、不臆造**载具修复字段
      （载具的生命/修复列未实证）。
    """
    ids = _mission_fix_id_list(req, "vehicle", "vehicle_with_user_id")
    if ids:
        gun_fix_guns(uid, {"if_quick": 1, "fix_guns": {x: 1 for x in ids}})
    else:
        state.log_note("Mission/quickFixVehicle 无可解析实例 id（req=%r）" % (req,))
    return _mission_fix_state_resp()


@handler("Mission/reinforceSangvisTeam")
def mission_reinforce_sangvis_team(uid, req):
    """铁血队增援。**信封 = JSON（'#'+gzip）**。

    证据来源：
      · 类归属 RequestSangvisReinforce（tools/findmethod.py RequestSangvis →
        .Request midx=110090 / .SuccessJsonHandleData midx=110091 ⇒ JSON 信封）；
      · clsfields --exact RequestSangvisReinforce 字段：SangvisTeamId；
      · 路由槽 tools/_simrecon_requrls_map.out:213 `static+0x6b0
        'Mission/reinforceSangvisTeam'` → RequestUrls idx214
        ReinforceSangvisTeam（名字完全吻合）。
    请求键：SangvisTeamId（另容错读 sangvis_team_id）。
    响应键：委托同族 Mission/reinforceTeam（handlers.py:25151-25163）。
    落账：**不把 SangvisTeamId 传进 withdrawn_team_ids 比对**——
      mission_reinforce_team 的撤退表存的是枪队 id（handlers.py:25157-25160，
      写入点 handlers.py:24896），铁血 id 与枪队 id 是不同命名空间但都是小整数，
      直接比对会撞号误拒（撤了梯队 1 就连带拒绝铁血队 1）。铁血撤退账本未单列，
      本单元不新增；因此这里传空 req 只取同族响应形状。
    """
    tid = (_arg_int(_mission_req_dict(req).get("SangvisTeamId"), 0)
           or _arg_int(_mission_req_dict(req).get("sangvis_team_id"), 0) or 0)
    print("[battle] reinforceSangvisTeam sangvis_team_id=%s（不比对枪队撤退表）"
          % tid, flush=True)
    out = _reinforce_auxiliary(uid, {})
    if out:
        return out
    if _BATTLE.get("mission_id") and str(uid) == str(_BATTLE.get("uid")):
        return _mission_fix_state_resp()
    return {}


@handler("Mission/reinforceSquad")
def mission_reinforce_squad(uid, req):
    """小队增援。**信封 = JSON（'#'+gzip）**。

    证据来源：
      · 类归属 RequestSquadReinforce（tools/findmethod.py RequestSquad →
        .Request midx=110283 / .SuccessJsonHandleData midx=110284 ⇒ JSON 信封）；
      · clsfields --exact RequestSquadReinforce 字段：squad / spot；
      · 路由槽 tools/_simrecon_requrls_map.out:211 `static+0x6a0` →
        RequestUrls idx212 ReinforceSquadTeam（名字吻合）。
    请求键：squad / spot。
    响应键：委托同族 Mission/reinforceTeam（handlers.py:25151-25163）。
    小队用 squad_instance_ids，编号可能与普通梯队相同，不能借普通梯队落位。
    """
    return _reinforce_auxiliary(uid, _mission_req_dict(req))


@handler("Mission/reinforceVehicle")
def mission_reinforce_vehicle(uid, req):
    """载具（机甲）增援。**信封 = JSON（'#'+gzip）**。

    证据来源：
      · 类归属 RequestVehicleReinforce（tools/findmethod.py RequestVehicle →
        .Request midx=110462 / .SuccessJsonHandleData midx=110463 ⇒ JSON 信封）；
      · clsfields --exact RequestVehicleReinforce 字段：vehicle / spot；
      · 路由槽 tools/_simrecon_requrls_map.out:212 `static+0x6a8` →
        RequestUrls idx213 ReinforceVehicleTeam（名字吻合）。
    请求键：vehicle / spot。
    响应键：委托同族 Mission/reinforceTeam（handlers.py:25151-25163）。
    落账：同 reinforceSangvisTeam，**不把 vehicle 传进枪队撤退表**（不同命名
      空间、同为大整数/小整数会撞号）；载具撤退账本未单列，本单元不新增。
    """
    vid = _arg_int(_mission_req_dict(req).get("vehicle"), 0) or 0
    print("[battle] reinforceVehicle vehicle=%s（不比对枪队撤退表）" % vid,
          flush=True)
    out = _reinforce_auxiliary(uid, {})
    if out:
        return out
    if _BATTLE.get("mission_id") and str(uid) == str(_BATTLE.get("uid")):
        return _mission_fix_state_resp()
    return {}


@handler("Mission/sangvisActiveSpecialSkill")
def mission_sangvis_active_special_skill(uid, req):
    """铁血芯片主动技能。**信封 = JSON（'#'+gzip）**。

    证据来源：
      · 类归属 RequestSangvisChipSpecialSkill（tools/findmethod.py
        RequestSangvisChipSpecialSkill --all → .Request midx=110032 /
        .SuccessJsonHandleData midx=110033 / <SuccessJsonHandleData>b__9_0
        midx=110034 ⇒ JSON 信封）；
      · clsfields --exact 字段 7 项：sangvisTeam / chipData /
        sangvisTeamSpotAction / targetSpotAction / currentChipType /
        rushsucess / jsonData；
      · 路由槽 tools/_simrecon_requrls_map.out:208 `static+0x688` →
        RequestUrls idx209 SangvisSpecialSkill（名字吻合）。
    请求键：上述 6 项业务字段（线上键名未实抓；handler 不解析，只透传）。
    响应键：委托同族 Mission/*SkillPerform（handlers.py:25869-25877
      mission_other_skill_perform：ap / spot_act_info / fairy_effect，三项
      全取战斗账本真值）。
    落账：不落盘（技能效果由客户端本地结算，同族 handler 也只回态）。
    说明：契约提到「可并入同一函数」，本单元**选择独立函数委托**而不是给
      mission_other_skill_perform 追加装饰器——避免修改既有 handler（并行单元
      可能同时在改它），行为与并入等价。
    """
    return mission_other_skill_perform(uid, req)


@handler("Mission/sangvisAttackBuilding")
def mission_sangvis_attack_building(uid, req):
    return field.perform(uid, req, "sangvis")


@handler("Mission/sangvisBattleFinish")
@_zlsr_action
def mission_sangvis_battle_finish(uid, req):
    return _resolve_battle_finish(uid, req, field="sangvis_team_id")


@handler("Mission/sangvisBattleSkillSwitch")
def mission_sangvis_battle_skill_switch(uid, req):
    """铁血战斗技能切换。**信封 = JSON（'#'+gzip）**。

    证据来源：
      · 类归属 RequestSangvisSkillSwitch（tools/findmethod.py RequestSangvis →
        .Request midx=110105 / .SuccessJsonHandleData midx=110106 ⇒ JSON 信封）；
      · clsfields --exact 字段：sangvisTeam / jsonData；
      · 路由槽 tools/_simrecon_requrls_map.out:223 `static+0x700` →
        RequestUrls idx224 SangvisTeamSwitch（语义吻合）。
    请求键：sangvisTeam（handler 不解析，只透传）。
    响应键：委托同族 Mission/*SkillPerform（handlers.py:25869-25877：
      ap / spot_act_info / fairy_effect）；该族已覆盖 *SkillPerform 与
      *SkillSwitch 的语义（另见 handlers.py:40664 gunAllyBattleSkillSwitch 同式）。
    落账：不落盘（开关状态由客户端本地维护，服务端无对应账本字段）。
    """
    return mission_other_skill_perform(uid, req)


@handler("Mission/sangvisMove")
def mission_sangvis_move(uid, req):
    """铁血队移动。**信封按 JSON 暂定 —— 契约未实证，实机验证后再定形。**

    证据来源：
      · 路由槽 tools/_simrecon_requrls_map.out:204 `static+0x668
        'Mission/sangvisMove'` → RequestUrls idx205 MoveSangvisTeam；
      · python tools/findmethod.py RequestMove / clsfields MoveSangvis 均无对应
        Request 类（同族 teamMove 有 RequestTeamMove midx=11925）⇒ 请求体是
        内联 LitJson，键名无实证；信封按同族 mission_team_move 的 JSON 口径。
    请求键：无实证。按 mission_team_move（handlers.py:24130-24135）的
      {person_type, person_id, from_spot_id, to_spot_id, move_type} 容错读，
      person_type 强制 2（铁血，person_key=sangvis_team_id，见 handlers.py:24134）。
    响应键：委托 mission_team_move，故与 teamMove 同（ap / type5_score /
      new_spot_change，占领时 night_spots，必要时挂结算）。
    落账：**仅在 to_spot_id 与 person_id 都可读时才委托**（否则只回同族
      战场态 = 骨架行为），避免用全 0 请求去扣 AP / 改账本。AP 成本沿用
      BATTLE_MOVE_COST（铁血移动是否有独立成本常量未实证）。
    """
    frm = _arg_int(_mission_req_dict(req).get("from_spot_id"), 0) or 0
    to = _arg_int(_mission_req_dict(req).get("to_spot_id"), 0) or 0
    pid = (_arg_int(_mission_req_dict(req).get("person_id"), 0)
           or _arg_int(_mission_req_dict(req).get("sangvis_team_id"), 0) or 0)
    if not to or not pid:
        print("[battle] sangvisMove 缺 to/person_id（to=%s pid=%s req=%r），"
              "只回态不移动" % (to, pid, req), flush=True)
        return _mission_move_state_resp()
    return mission_team_move(uid, {
        "person_type": 2, "person_id": pid,
        "from_spot_id": frm, "to_spot_id": to,
        "move_type": _arg_int(_mission_req_dict(req).get("move_type"), 1) or 1})


@handler("Mission/shoppingBreakout")
def mission_shopping_breakout(uid, req):
    return breakout.handle("shop", uid, req)


@handler("Mission/squadAttackBuilding")
def mission_squad_attack_building(uid, req):
    return field.perform(uid, req, "squad")


# ================================================================ Mission-3 批
# 契约来源：本批 13 条全部 envelope=json（有类归属的 8 条回调名均以
# SuccessJsonHandleData 结尾；无类归属的 5 条按同族战斗协议暂定 json），
# 故 plainAcks 为空、本段不调用 _ensure_plain_ack、不回 `[]`。
# 信封判定口径同 Mission-2 批（handlers.py:40378-40383 的信封判据说明，
# 见 gfserver.py:2826-2834：不在 PLAIN_ACK_ROUTES 的路由自动走 '#'+gzip）。
# 取证命令（逐条实跑于本单元）：
#   grep -n <route> tools/_round2/_urls_full.txt      # `+0xNNN  Mission/xxx`
#   grep -n <route> tools/_simrecon_requrls_map.out   # `static+0xNNN slot=…`
#   python tools/findmethod.py <类名>                  # 类归属 / midx / meta
#   python tools/clsfields.py --exact <RequestXxx>    # 请求字段表（字段名≠JSON 键）
#   python tools/keyscan.py <midx>                    # 方法体字面量 / VA / size
#   python tools/lit_slot.py --scan <midx>            # 方法体指令（密文时 0 条）
# offset/8 = RequestUrls 字段下标。
# 实机调用量（本单元开工前 server/logs/requests.log 实测，命令
#   `grep -c "gw Mission/<route> " server/logs/requests.log`）：
#   本批 13 条**全部为 0**；同表对照组 Mission/teamMove = 367、
#   Mission/supplyTeam = 54 ⇒ 无一条有实抓请求体/响应样本可依据。
# 因此本批一律不编造字段值：有同族实证键集的按同族键集回真值，无同族的
# 回结构合法空对象 `{}`。low 条目按 ask 规则 3 只做「最小安全骨架」。


def _mission_m3_req_dict(req):
    """Mission-3 批的请求体归一化（非 dict 一律折成空 dict）。

    本批多条路由无 typed Request 类（内联 LitJson 构造），请求体理论上可能是
    裸数组；既有同族 handler 直接 `req.get(...)`，遇数组会 AttributeError。
    这里在入口折成 dict = 骨架行为，不改动任何既有 handler。
    （与 Mission-2 批的 _mission_req_dict handlers.py:40833 同口径，本批独立
    定义以遵守「辅助函数放本模块段内」的约束。）
    """
    return req if isinstance(req, dict) else {}


@handler("Mission/squadBattleSkillSwitch")
def mission_squad_battle_skill_switch(uid, req):
    """小队战斗技能切换。**信封 = JSON（'#'+gzip）**。

    证据来源：
      · 类归属 RequestSquadSkillSwitch（python tools/findmethod.py SkillSwitch
        → `.ctor midx=110288 va=0x32ffdb8` / `.Request midx=110289
        va=0x32ffe28` / `.SuccessJsonHandleData midx=110290 va=0x32ffe98`；
        方法名以 SuccessJsonHandleData 结尾 ⇒ JSON 信封）；
      · clsfields --exact RequestSquadSkillSwitch 字段：squadTeam / jsonData
        （+3 个 Hotfix 桩）⇒ 请求体由内联 LitJson 构造，**字段名≠JSON 键**，
        不据此猜键；
      · keyscan 110290 只打出 `== method 110290 va=0x32ffe98 size=0x80`
        （无任何字面量行）；lit_slot --scan 110290 只打出固定前缀
        `relocs in usage range: 249088`、无任何 adrp+ldr 键行；直接反汇编
        midx 110290 得 **0 条指令**（方法体首字节是密文）⇒ 无响应键可提取；
      · 路由：tools/_round2/_urls_full.txt:226 `+0x06f8
        Mission/squadBattleSkillSwitch`；tools/_simrecon_requrls_map.out:222
        `static+0x6f8 slot=0x7ab3d70`；0x6f8/8 = 223 = RequestUrls idx223。
    请求键：无实证（requiredKeys 空；handler 不解析）。
    响应键：委托同族 Mission/*SkillPerform（handlers.py:25869-25877
      mission_other_skill_perform：ap / spot_act_info / fairy_effect，三项全取
      战斗账本真值）。同族 sangvisBattleSkillSwitch（handlers.py:41174-41191）
      已是同一写法。
    落账：不落盘（技能开关状态由客户端本地维护，服务端无对应账本字段）。
    """
    return mission_other_skill_perform(uid, req)


@handler("Mission/squadMove")
@_contact_stage("player")
def mission_squad_move(uid, req):
    return mission_team_move(uid, dict(req, person_type=7, person_id=req.get("squad_instance_id")
                                       or req.get("squad_with_user_id") or req.get("person_id")))


@handler("Mission/startBreakoutMission")
def mission_start_breakout_mission(uid, req):
    return breakout.handle("start", uid, req)


@handler("Mission/startOtherSideTurn")
def mission_start_other_side_turn(uid, req):
    """第三方（other side）回合开始。**最小安全骨架 —— 契约未实证，实机验证后再定形。**

    证据来源：
      · 路由：tools/_round2/_urls_full.txt:236 `+0x0748
        Mission/startOtherSideTurn`；tools/_simrecon_requrls_map.out:232
        `static+0x748 slot=0x7a7a5f0`；0x748/8 = 233 = RequestUrls idx233；
      · python tools/findmethod.py startOtherSide / OtherSideStart / StartOther
        **全部 `# hits=0`** ⇒ 无 typed 类；
      · **不要错配**：RequestOthersideTurnMove（midx 109908/109909/109910）对应的是
        同表相邻的 +0x0750 Mission/othersideTurnMove（tools/_round2/_urls_full.txt:237，
        requrls_map.out:233），不是本条 +0x0748；另 RequestStartEnemyTurn 也不是
        本路由的类；
      · 信封：无类归属 ⇒ 按同族回合类端点（mission_start_enemy_turn 等均为 json）
        暂定 json。
    请求键：无实证（requiredKeys 空；handler 不解析，只进日志）。
    响应键：取同族 mission_start_enemy_turn（handlers.py:25467-25479）的键集，
      但**去掉会产生创建语义的两项**：night_enemy 固定空数组（该字段的建队语义
      见 handlers.py:25459-25464，只在敌方回合开始由客户端 AnalysisNightEnemy
      以 true 消费，第三方回合重复下发可能重复建队），night_ally 同为空数组。
      其余 change_belong1 / enemy_instance_info / ally_instance_info /
      night_spots / fairy_effect / type5_score / spot_act_info /
      new_spot_change 全取战斗账本真值。
    落账：**不推进回合号、不落盘、不挂 _attach_mission_result**——本路由回合
      语义未实证，在此触发整关结算会让一次未证实的动作提前判胜/判负（同族
      Mission/endOtherSideTurn handlers.py:40583-40604 出于同一理由不挂）。
      结算仍由 battleFinish / accountMission 完成。
    """
    mid = _BATTLE.get("mission_id") or 0
    minigame_t2.switch_side(mid)
    print("[battle] startOtherSideTurn（未实证，只回第三方回合态，不推进回合号）",
          flush=True)
    # ===== 第 4 轮 T4：第三方回合开始也不结算合围（R2）=====
    # 合围/判胜统一只在 Mission/startTurn；本路由只回第三方回合态。
    # 与 startEnemyTurn 同 schema：change_belong1/2 保留空集合做兼容。
    return {"change_belong1": [],
            "change_belong2": [],
            "enemy_instance_info": _enemy_instance_map(mid),
            "ally_instance_info": _ally_instance_rows(),
            # 契约未实证：不在第三方回合开始重复下发敌队创建行（见 docstring）。
            "night_enemy": [],
            "night_spots": _night_spots(mid, _BATTLE.get("spot_id") or 0),
            "night_ally": [],
            "fairy_effect": [],
            "type5_score": _refresh_type5_score(mid),
            "spot_act_info": _guard_wire_rows(_battle_spot_act())}


@handler("Mission/supplySangvis")
def mission_supply_sangvis(uid, req):
    """铁血（Sangvis）队补给。**信封 = JSON（'#'+gzip）**。

    证据来源：
      · 类归属 RequestSangvisSupply（python tools/findmethod.py RequestSangvis
        → `.ctor midx=110110 va=0x355e140` / `.Request midx=110111
        va=0x355e1e8` / `.SuccessJsonHandleData midx=110112 va=0x355e290`；
        方法名以 SuccessJsonHandleData 结尾 ⇒ JSON 信封）；
      · clsfields --exact 字段：teamid / spotId / jsonData（+3 个 Hotfix 桩）；
      · keyscan 110112 无字面量行（只有 `== method 110112 va=0x355e290
        size=0xa8`）；lit_slot --scan 110111 解出的是 UI 路径字面量
        '.usm' / 'QuestPart/Quest'（不是响应键），110112 同类得
        'QuestPart/Quest2' ⇒ requiredKeys 留空；
      · 路由：tools/_round2/_urls_full.txt:224 `+0x06e8 Mission/supplySangvis`；
        requrls_map.out:220 `static+0x6e8 slot=0x7a6b048`；0x6e8/8 = 221。
    请求键：无实证。**不按字段名猜键**——同族 RequestTeamMove 的字段名与真实
      JSON 键不符（handlers.py:24119-24121 实证）。本 handler 不解析请求。
    响应键：委托同族 mission_supply_team（handlers.py:25385-25401，四键
      spot_act_info / new_spot_change / ap / type5_score，全取账本真值）；
      该同族实机有 54 次调用，其中 44 次已由本 handler 应答、10 次是加 handler
      之前落「未注册兜底」（命令：`grep -c "gw Mission/supplyTeam "
      server/logs/requests.log` = 54，再按 `[handler]` / `未注册兜底` 分组
      得 44 / 10）；口径为「不扣资源、不改 L1」（handlers.py:25391）。
    落账：不动盘（补给资源/弹药口粮公式未定案，同族也未扣）。
    """
    return mission_supply_team(uid, _mission_m3_req_dict(req))


@handler("Mission/supplySquad")
def mission_supply_squad(uid, req):
    """小队补给。**信封 = JSON（'#'+gzip）**。

    证据来源：
      · 类归属 RequestSquadSupply（python tools/findmethod.py Supply →
        `.ctor midx=110297` / `.Request midx=110298 va=0x2dff580 size=0x180` /
        `.SuccessJsonHandleData midx=110299 va=0x2dff700 size=0xb8`；方法名以
        SuccessJsonHandleData 结尾 ⇒ JSON 信封）；
      · clsfields --exact 字段：squadInstanceId / spotId / jsonData（+3 Hotfix 桩）；
      · keyscan 110299 输出仅 `== method 110299 va=0x2dff700 size=0xb8` 无键；
        lit_slot --scan 110298 只有固定前缀 `relocs in usage range: 249088`、
        无键行；直接反汇编 midx 110298 得 **0 条指令**（方法体密文）
        ⇒ requiredKeys 留空；
      · 路由：tools/_round2/_urls_full.txt:223 `+0x06e0 Mission/supplySquad`；
        requrls_map.out:219 `static+0x6e0 slot=0x79f8350`；0x6e0/8 = 220。
    请求键：无实证（不按字段名猜键，理由同上条）。
    响应键：委托同族 mission_supply_team（handlers.py:25385-25401）：只回
      spot_act_info / new_spot_change / ap / type5_score，**不扣资源**。
    落账：不动盘。
    """
    return mission_supply_team(uid, _mission_m3_req_dict(req))


@handler("Mission/teamBreakout")
def mission_team_breakout(uid, req):
    return breakout.handle("team", uid, req)


@handler("Mission/vehicleAttackBuilding")
def mission_vehicle_attack_building(uid, req):
    return field.perform(uid, req, "vehicle")


@handler("Mission/vehicleBattleFinish")
@_zlsr_action
def mission_vehicle_battle_finish(uid, req):
    return _resolve_battle_finish(uid, req, field="vehicle_with_user_id")


@handler("Mission/vehicleBattleSkillSwitch")
def mission_vehicle_battle_skill_switch(uid, req):
    """载具（机甲）战斗技能切换。**信封 = JSON（'#'+gzip）**。

    证据来源：
      · 类归属 RequestVehicleSkillSwitch（python tools/findmethod.py SkillSwitch
        → `.ctor midx=110470 va=0x4c8a6b8 size=0x90` / `.Request midx=110471
        va=0x4c8a748 size=0xc` / `.SuccessJsonHandleData midx=110472
        va=0x4c8a754 size=0x34`；方法名以 SuccessJsonHandleData 结尾 ⇒ JSON 信封）；
      · clsfields --exact 字段：vehicleTeam / jsonData（+3 Hotfix 桩）；
      · keyscan 110472 无字面量行（方法体 `strb wzr,[x19,#0x34]` 复位状态位后
        虚调用 +0x188，纯状态复位）；lit_slot --scan 110470 只有固定前缀无键行
        ⇒ requiredKeys 空；
      · 路由：tools/_round2/_urls_full.txt:229 `+0x0710
        Mission/vehicleBattleSkillSwitch`；requrls_map.out:225 `static+0x710
        slot=0x7aa3610`；0x710/8 = 226。
    请求键：无实证（handler 不解析，只透传）。
    响应键：委托同族 Mission/*SkillPerform（handlers.py:25869-25877：
      ap / spot_act_info / fairy_effect，全取账本真值）。
    落账：不落盘（开关状态由客户端本地维护）。
    """
    return mission_other_skill_perform(uid, req)


_TARGET_KEYS = ("target_type", "target_id", "enemy_instance_id", "enemy_team_id", "ally_instance_id",
                "ally_team_id", "ally_enemy")
_FIGHTERS = {"team_id": "guns", "sangvis_team_id": "sangvises", "vehicle_with_user_id": "vehicle"}


def _uint(value, bits=31, *, positive=False):
    return type(value) is int and int(positive) <= value < 2**bits


def _valid_combat_fields(req):
    if not isinstance(req, dict):
        return False
    if "if_enemy_die" in req and (type(req["if_enemy_die"]) not in (bool, int)
                                  or req["if_enemy_die"] not in (0, 1)):
        return False
    for key in ("spot_id", "from_spot_id", "to_spot_id", "mission_id", "turn", "seed",
                "enemy_team_id", "ally_team_id", "ally_enemy", "team_id", "sangvis_team_id", "person_type"):
        if key in req and not _uint(req[key], positive=True):
            return False
    for key in ("target_id", "enemy_instance_id", "ally_instance_id", "vehicle_with_user_id",
                "person_id", "squad_instance_id", "battle_started_ns"):
        if key in req and not _uint(req[key], 63, positive=True):
            return False
    for key in ("boss_hp", "gundie_num", "mysquad_die_num", "sangvisdie_num", "enemydie_num"):
        if key in req and not _uint(req[key]):
            return False
    for key in ("mvp", "leader_gun_id", "leader", "leader_with_user_id"):
        if key in req and not _uint(req[key], 63):
            return False
    if "current_time" in req:
        stamp = req["current_time"]
        if (type(stamp) not in (int, str) or not re.fullmatch(r"[1-9][0-9]{0,9}", str(stamp))
                or int(stamp) >= 2**31):
            return False
    if "target_type" in req and (type(req["target_type"]) is not int or req["target_type"] not in (4, 5, 6)):
        return False
    if "win_type_ids" in req and (not isinstance(req["win_type_ids"], list) or any(
            not (_uint(i) or (type(i) is str and re.fullmatch(r"[0-9]{1,10}", i) and int(i) < 2**31))
            for i in req["win_type_ids"])):
        return False
    p = req.get("enemy_hp_percent", 1.0)
    return type(p) in (float, int) and 0 <= p <= 1 and math.isfinite(p)


def _melee_request(req, kind):
    if not _valid_combat_fields(req) or not req.get("spot_id") or "against_info" in req:
        return None
    flag = req.get("if_enemy_die")
    if flag is None:
        return None
    name = _FIGHTERS[kind]
    if any(k in req for k in _FIGHTERS.values() if k != name):
        return None
    if name in req:
        members = [req[name]] if name == "vehicle" else req[name]
        if (not isinstance(members, list) or any(
                not isinstance(m, dict) or not _uint(m.get("id"), 63, positive=True)
                or not _uint(m.get("life")) for m in members)
                or len({m["id"] for m in members}) != len(members)):
            return None
    return dict(req, if_enemy_die=bool(flag))


def _combat_phase(uid, req):
    owner = _BATTLE.get("uid")
    return bool(_BATTLE.get("mission_id") and (not owner or str(uid) == str(owner))
                and all(k not in req or req[k] == _fi_int(_BATTLE.get(k))
                        for k in ("mission_id", "seed", "battle_started_ns", "turn")))


def _battle_target(req, contact=None):
    """同一点可同时有普通敌与多个 NPC。只在缩小到唯一实例后允许写入。"""
    spot = req["spot_id"]
    targets = []
    for row in _battle_spot_act():
        team = _fi_int(row.get("enemy_team_id"))
        if team > 0 and _fi_int(row.get("spot_id")) == spot:
            iid = _fi_int(row.get("enemy_instance_id"))
            if iid > 0:
                targets.append(dict(type=4, iid=iid, team=team, row=row))
    linked = {int(i) for r in _battle_spot_act() if _fi_int(r.get("spot_id")) == spot
              for i in r.get("ally_instance_ids") or []}
    for row in _BATTLE.get("ally_instances") or []:
        if _fi_int(row.get("spot_id")) != spot or battle._percent(row, "hp_percent") <= 0:
            continue
        cfg = battle._ally_team_cfg(row.get("ally_team_id")) or {}
        side = battle._ally_side(row, cfg)
        team = _fi_int(row.get("ally_enemy")) or _fi_int(cfg.get("enemy_team_id"))
        iid = _fi_int(row.get("ally_instance_id"))
        if side in (0, 2) and team > 0 and iid > 0 and iid in linked:
            targets.append(dict(type=5 if side == 2 else 6, iid=iid, team=team, row=row))
    matches = []
    for obj in targets:
        typ, iid, team = obj["type"], obj["iid"], obj["team"]
        if contact and (typ != 4 or (iid, team) != (contact["enemy_instance_id"], contact["enemy_team_id"])):
            continue
        values = dict(target_type=typ, target_id=iid, enemy_instance_id=iid, enemy_team_id=team)
        if typ != 4:
            values.update(ally_instance_id=iid, ally_team_id=_fi_int(obj["row"].get("ally_team_id")),
                          ally_enemy=team)
        if all(k not in req or req[k] == values.get(k) for k in _TARGET_KEYS):
            matches.append(obj)
    return matches[0] if len(matches) == 1 else None


def _battle_target_present(spot):
    """该点位是否存在任何可交战敌/NPC 实例（用于区分「无敌可打」与歧义/错配）。"""
    spot = _fi_int(spot)
    rows = _battle_spot_act()
    for row in rows:
        if (_fi_int(row.get("spot_id")) == spot
                and _fi_int(row.get("enemy_team_id")) > 0
                and _fi_int(row.get("enemy_instance_id")) > 0):
            return True
    linked = {int(i) for r in rows if _fi_int(r.get("spot_id")) == spot
              for i in r.get("ally_instance_ids") or []}
    for row in _BATTLE.get("ally_instances") or []:
        if _fi_int(row.get("spot_id")) != spot or battle._percent(row, "hp_percent") <= 0:
            continue
        cfg = battle._ally_team_cfg(row.get("ally_team_id")) or {}
        side = battle._ally_side(row, cfg)
        team = _fi_int(row.get("ally_enemy")) or _fi_int(cfg.get("enemy_team_id"))
        iid = _fi_int(row.get("ally_instance_id"))
        if side in (0, 2) and team > 0 and iid > 0 and iid in linked:
            return True
    return False


def _remaining_health(target, req, *, ranged=False):
    """B 属于首领，P 属于非首领。NPC 的 hp_percent 单独控制行动与存活。"""
    ally = target["type"] != 4
    key = "ally_boss_hp" if ally else "boss_hp"
    row = target["row"]
    old, hp = _fi_int(row.get(key)), req.get("boss_hp")
    change = {}

    def _sync_enemy_shared(p):
        change["enemy_hp_percent"] = p
        # 混编行且无独立己方血量投影时，hp_percent 是己方共享血量：
        # 敌我同点碰撞行保留双方各自血量，只有纯敌行/带独立投影行才同步。
        if not (battle._spot_has_friendly_residents(row)
                and "unit_hp_percent" not in row
                and "resident_hp_projection" not in row):
            change["hp_percent"] = p

    if ranged:
        change[key] = hp
        p = float(req["enemy_hp_percent"])
        if ally:
            change["ally_enemy_hp_percent"] = p
        else:
            _sync_enemy_shared(p)
    else:
        if hp and hp < old:
            change[key] = hp
        elif old and hp != old:
            state.log_note("battle: 保留首领残血，原因=%s" % (
                "未上报" if hp is None else "零值未确认灭队" if not hp else "超过已确认值"))
        if not ally:
            _sync_enemy_shared(battle._enemy_row_hp_percent(row))
    row.update(change)
    if ally:
        for a in _BATTLE.get("mission_ally_spots") or []:
            if _fi_int(a.get("ally_instance_id")) == target["iid"]:
                a.update(change)


def _combat_state(mid):
    out = _mission_move_state_resp()
    out.update(enemy_instance_info=_enemy_instance_map(mid), seed=_battle_seed())
    if _mission_special_type(mid) == 1:
        out.update(night_enemy=_night_enemy_rows(mid), night_spots=_night_spots_state(mid))
        for row in out["night_enemy"]:
            row["from_spot_id"] = row["to_spot_id"]
    return out


def _refresh_combat_cache(mid):
    cache = _BATTLE.get("enemy_turn_cache")
    if not cache or cache["phase"] != _enemy_phase():
        return
    cache.pop("follow", None)
    cached = cache["response"]
    cached.update(_combat_state(mid), enemy_move=[], ally_move=[], spot_teleport_result=[])
    if _mission_special_type(mid) != 1:
        cached["night_enemy"] = _night_enemy_rows(mid)
    for row in cached["night_enemy"]:
        row["from_spot_id"] = row["to_spot_id"]


def _range_vehicle(req):
    # 506 RequestVehicleRangeAtk..ctor 只发送当前载具点和所选目标点。
    source, target = req.get("from_spot_id"), req.get("to_spot_id")
    if not source or not target or source == target or req.get("spot_id", target) != target:
        return None
    vehicles = [r for r in _battle_spot_act() if _fi_int(r.get("spot_id")) == source
                and _fi_int(r.get("vehicle_with_user_id")) > 0]
    if len(vehicles) != 1:
        return None
    vehicle = _fi_int(vehicles[0]["vehicle_with_user_id"])
    if req.get("vehicle_with_user_id", vehicle) != vehicle:
        return None
    player = state.load()
    if (str(state.ui(player).get("id")) != str(_BATTLE["uid"])
            or not battle._defense_members(player, "vehicle_with_user_id", vehicle)):
        return None
    return vehicles[0], dict(req, spot_id=target)


def _range_context(obj, vehicle, spot):
    return dict(phase=_enemy_phase(), source=_fi_int(vehicle["spot_id"]),
                vehicle=_fi_int(vehicle["vehicle_with_user_id"]), spot=spot,
                target_type=obj["type"], target_id=obj["iid"], team=obj["team"],
                ally_team_id=obj["row"].get("ally_team_id") if obj["type"] != 4 else None)


@handler("Mission/vehicleRangeAtk")
@_zlsr_action
def mission_vehicle_range_atk(uid, req):
    """先锁定部署中的载具和本局唯一目标。重发不创建第二个待结动作。"""
    with state._lock:
        battle._recover_contact()
        if (not _valid_combat_fields(req) or not _combat_phase(uid, req) or event_routes.stale(uid, req)
                or battle._pending_contacts() or _BATTLE.get("turn_ended")):
            return _CONTACT_ERROR
        pair = _range_vehicle(req)
        if not pair:
            return _CONTACT_ERROR
        vehicle, aim = pair
        target = _battle_target(aim)
        if not target:
            return _CONTACT_ERROR
        battle._initial_boss_hp(target["team"])  # 校验运行模板，不写回满血值。
        action = _range_context(target, vehicle, aim["spot_id"])
        pending = _BATTLE.get("range_pending")
        if pending:
            return _combat_state(action["phase"][0]) if pending == action else _CONTACT_ERROR
        before = deepcopy(_BATTLE)
        _BATTLE["range_pending"] = action
        try:
            reply = _combat_state(action["phase"][0])
            battle._commit_contact()
            return reply
        except Exception:
            _BATTLE.clear()
            _BATTLE.update(before)
            raise


@handler("Mission/vehicleRangeAtkFinish")
@_zlsr_action
def mission_vehicle_range_atk_finish(uid, req):
    """506 远程只报告 against_info 内的双血量，己方撤离不是敌队死亡。"""
    with state._lock:
        battle._recover_contact()
        if (not _valid_combat_fields(req) or not _combat_phase(uid, req) or event_routes.stale(uid, req)
                or battle._pending_contacts()):
            return _CONTACT_ERROR
        info = req.get("against_info")
        if (not _valid_combat_fields(info) or not _combat_phase(uid, info)
                or not {"spot_id", "target_type", "target_id", "boss_hp", "enemy_hp_percent"} <= info.keys()
                or any(k in req and req[k] != info.get(k) for k in (*_TARGET_KEYS, "boss_hp", "enemy_hp_percent"))):
            return _CONTACT_ERROR
        digest = field.digest(req)
        action = _BATTLE.get("range_pending")
        if not action:
            last = _BATTLE.get("range_receipt") or {}
            if last.get("phase") == _enemy_phase() and digest == last.get("digest"):
                return deepcopy(last["reply"])
            return _CONTACT_ERROR
        pair = _range_vehicle(dict(from_spot_id=action["source"], to_spot_id=info["spot_id"],
                                   vehicle_with_user_id=action["vehicle"]))
        obj = _battle_target(info)
        if (not obj or not pair or req.get("vehicle_with_user_id", action["vehicle"]) != action["vehicle"]
                or req.get("from_spot_id", action["source"]) != action["source"]
                or req.get("to_spot_id", action["spot"]) != action["spot"]
                or _range_context(obj, pair[0], info["spot_id"]) != action):
            return _CONTACT_ERROR
        old = _fi_int(obj["row"].get("boss_hp" if obj["type"] == 4 else "ally_boss_hp"))
        p = (battle._enemy_row_hp_percent(obj["row"]) if obj["type"] == 4 else
             battle._percent(obj["row"], "ally_enemy_hp_percent"))
        if info["boss_hp"] > old or info["enemy_hp_percent"] > p:
            return _CONTACT_ERROR
        before = deepcopy(_BATTLE)
        try:
            _remaining_health(obj, info, ranged=True)
            _BATTLE.pop("range_pending")
            mid = action["phase"][0]
            _refresh_combat_cache(mid)
            reply = _combat_state(mid)
            _BATTLE["range_receipt"] = dict(phase=action["phase"], digest=digest, reply=deepcopy(reply))
            battle._commit_contact()
            return reply
        except Exception:
            _BATTLE.clear()
            _BATTLE.update(before)
            raise


@handler("Mission/weakReset")
def mission_weak_reset(uid, req):
    return event_routes.reset(uid, req, weak=True)


# ---------------------------------------------------------------- 邮件/羁绊/探索

def _seven_issue_mail(kind, day, uid, now, mails):
    """逐行校验；缺奖包或空附件不是一次有效的发信。"""
    from .common import _seven_mail_package, _seven_uint
    try:
        table = stc("seven_attendance_info")
    except (OSError, ValueError):
        return
    for row in table if isinstance(table, (list, tuple)) else ():
        if (not isinstance(row, dict) or _seven_uint(row.get("type"), low=1) != kind
                or _seven_uint(row.get("day"), low=1, high=7) != day):
            continue
        pid = _seven_uint(row.get("prize_id"))
        if pid is None:
            continue
        try:
            source = _prize_all_row(pid) if pid else row
            if not isinstance(source, dict) or not source or any(
                    _seven_uint(0 if source.get(k) in (None, '') else source[k]) is None for k in
                                 ("user_exp", "mp", "ammo", "mre", "part", "core", "gem", "gem_pay", "bp_pay")):
                continue
            # 通用转换会过滤不合法的装备、家具等条目，必须先校验原始附件。
            if pid and _seven_mail_package(source) is None:
                continue
            pkg = _prize_package(pid) if pid else row
            if pkg.get('vehicle_component') not in (None, '', '0', 0, []):
                continue  # 邮件行不会保留该列，不能发部分奖再核销。
            # 直接附件列的形状来自七日表；不能把坏字符串当成非空奖品。
            if not pid:
                items = row.get("item_ids")
                gun = row.get("gun_id")
                if (gun not in (None, "") and _seven_uint(gun) is None
                        or items not in (None, "", "0") and (
                            not isinstance(items, str) or not re.fullmatch(
                                r"[1-9][0-9]{0,8}-[1-9][0-9]{0,8}(?:[,|][1-9][0-9]{0,8}-[1-9][0-9]{0,8})*",
                                items))):
                    continue
            mail = _mission_reward_mail_row(pid, uid, now, mails, pkg)
        except (TypeError, ValueError, OverflowError, AttributeError):
            continue
        if _seven_mail_package(mail) is not None:
            return mail


def _recover_seven_issue(d, old, period, now, rows):
    """只接受同次邮件替换中持久化的意图，不能用孤立的超前旧信推高收据。"""
    from .common import _seven_candidate, _seven_uint
    rec = d["user_record"]
    for mail, day in rows:
        if not isinstance(intent := mail.get("_seven_issue"), dict):
            continue
        ident = _seven_uint(mail.get("id"), low=1)
        sent = _seven_uint(mail.get("start_time"), low=period[1], high=now)
        if (intent != {"period": list(period[:2]), "id": ident, "sent": sent, "base": old}
                or ident is None or sent is None or ident <= old.get("last_id", 0)
                or _seven_uint(mail.get("end_time"), high=253402271999) != period[2] - 1
                or str(mail.get("user_id")) != str(state.ui(d).get("id"))
                or mail.get("if_received") != "0"):
            continue
        prior = [(m, n) for m, n in rows if m is not mail]
        base = _seven_candidate(rec, old, period, now, prior)
        login_day = (sent - period[1]) // 86400 + 1
        if (base is None or ident <= base["last_id"] or day != len(base["days"]) + 1
                or day > 7 or login_day in base["days"]):
            continue
        base["days"].append(login_day)
        progress = _seven_candidate(rec, base, period, now, rows)
        if progress is not None:
            d["seven_login_supply"] = progress
            rec["seven_attendance_days"] = ",".join(map(str, progress["days"]))
            state.save(d, "seven login supply recovery")
            return progress
    return old


def _settle_seven_login_now(*, issue=True):
    """登录、月签和邮件页共用一次日切。实际登录日决定解锁数，收据决定是否发奖。"""
    from .common import _seven_candidate, _seven_day, _seven_period, _seven_receipts, _validated_seven_book
    # l1() 的缓存锁与 state.save 的替换锁不同，不能在锁外预读月签正在写的档。
    with state._lock:
        now = state.now()
        d = state.load()
        period = _seven_period(d, now)
        if not period:
            return
        kind, start, end = period
        today = (now - start) // 86400 + 1
        rec = d["user_record"]
        old = _seven_receipts(d)
        if old is None:
            return
        mails = mails_content(for_update=True)
        rows = [(m, day) for m in mails if (day := _seven_day(m, period, now))]
        if not issue and not rows:
            return
        # 新档迁移也必须按原提交日恢复，不能用下一次请求的日期代替。
        old = _recover_seven_issue(d, old, period, now, rows)
        progress = _seven_candidate(rec, old, period, now, rows)
        if progress is None:
            return
        days, paid, last_id = (progress[k] for k in ("days", "paid", "last_id"))
        mail = None
        if issue and today not in days and len(days) < 7:
            day = len(days) + 1
            if day not in paid and not any(n == day for _, n in rows):
                mail = _seven_issue_mail(kind, day, state.ui(d).get("id"), now, mails)
                if mail is None:
                    return
                last_id = max(last_id + 1, int(mail["id"]))
                mail.update(id=str(last_id), type="14", sub_id=str(day), end_time=str(end - 1),
                            _seven_issue={"period": [kind, start], "id": last_id,
                                          "sent": now, "base": old})
            days.append(today)
        progress.update(days=sorted(days), last_id=last_id)
        if _validated_seven_book(progress) is None:
            return
        # 先验证整份候选账，再改邮件缓存或落盘；保留发生冲突的旧证据。
        dirty = mail is not None
        for m, day in rows:
            if day in paid and str(m.get("if_received")) != "1":
                m.update(if_received="1", if_read="1")
                dirty = True
        if mail is not None:
            mails.append(mail)
        if dirty:
            try:
                _save_mails()
            except OSError:
                # 不把仅留在内存的意图当成已换盘的凭证。
                with _lock:
                    _cache.pop("mails", None)
                raise
        csv = ",".join(map(str, progress["days"]))
        if progress != old or rec.get("seven_attendance_days") != csv:
            d["seven_login_supply"] = progress
            rec["seven_attendance_days"] = csv
            state.save(d, "seven login supply")


@handler("Index/getMailList")
def get_mail_list(uid, req):
    """邮件列表（增量拉取）。行 schema 见 samples 里 Index/home 的
    index_getmaillist（33 字段）；内容来自 content/player/mail.json。

    形态（RequestMailList::SuccessJsonHandleData VA 0x2e9fe68，方法体加密 →
    从 /proc/<pid>/mem 按页 dump 再反汇编）：handler 对传入的 JsonData
    **按下标迭代**（get_Count + get_Item(int)），每项取 `["id"]`（get_String）
    ——所以顶层必须是**行数组**。以前回 {mail_list:…, index_getmaillist:[…],
    list:[…]}，客户端按下标取到第二个值（一个数组）再取 ["id"] →
    InvalidOperationException "Instance of JsonData is not a dictionary"
    （2026-10-09 实机 logcat 实证：它先把响应原文打出来，再在同一帧抛异常）。"""
    _recover_chapter_mail()
    _settle_mail_path()          # 卡琳娜每日复位 + 格琳娜每日答谢邮件
    from .quest import _career_snapshot
    return _career_snapshot()[2]


def _gun_mail_tag(mail):
    # 普通信删后可能复用编号。收据还要核对来源、有效期与附件。
    return [str(mail.get(k) or "") for k in
            ("user_id", "type", "sub_id", "start_time", "end_time", "gun_id")]


def _grant_mail(d, mail, *, receipt=None):
    """按邮件行发奖；**解析异常只记日志、不抛出**（一封坏邮件不能把整次
    「领取全部」打成 500 —— 2026-10-14 实机验收：coins='1-1120' 让
    int('1-1120') 抛 ValueError，整次领取失败、客户端一直转圈）。
    返回 True 表示新发奖，None 表示仅修复已入账的邮件状态，False 表示未领取。"""
    if not _mail_time_open(mail, state.now()):
        return False  # 过期/未到生效时间：单领与全领共用展示侧的有效期判断
    if str(mail.get("type")) == "21":
        return False  # 只能由 _career_claim 校验并提交
    if str(mail.get("if_locked")) == "1":
        return False
    try:
        reward = rogue_card.issued_mail(d, mail)
        if reward:
            if d[rogue_card.BOOK]["mail"][reward].get("paid"):
                return False
            trial = deepcopy(d)
            if not _grant_mail_inner(trial, dict(mail), receipt=receipt):
                return False
            trial[rogue_card.BOOK]["mail"][reward]["paid"] = True
            mail.update(if_received="1", if_read="1")
            d.update(trial)
            return True
        if str(mail.get("type")) == "2":
            import achievement_system as ach
            player = _achievement_player(d)
            rid = str(mail.get("sub_id") or "")
            meta = d.get(ach.META_KEY) or {}
            if (not rid or not player or not _achievement_owner(mail, player)
                    or rid in meta.get("paid_ids", [])):
                return False
            # 只在试算成功后同时提交附件和收据。上次写信后的回执可能尚未来得及落盘。
            trial = deepcopy(d)
            if not _grant_mail_inner(trial, dict(mail), receipt=receipt):
                return False
            _record_achievement_claim(trial, mail)
            d.update(trial)
            return True
        if str(mail.get("type")) == "14":
            # 钱包和收据同一次落 L1。先用副本，失败不能污染余额或邮件缓存。
            import copy
            from .common import _seven_candidate, _seven_day, _seven_mail_package, _seven_period, _seven_receipts, _seven_uint
            now = state.now()
            period = _seven_period(d, now)
            day = _seven_day(mail, period, now)
            book = _seven_receipts(d)
            end = _seven_uint(mail.get("end_time", period[2] if period else 0), high=253402271999)
            if (not day or not book or book["period"] != list(period[:2])
                    or day > len(book["days"]) or day in book["paid"]
                    or end is None or now > end):
                return False
            rows = [(m, n) for m in mails_content() if (n := _seven_day(m, period, now))]
            candidate = _seven_candidate(d["user_record"], book, period, now, rows)
            if candidate is None or day in candidate["paid"]:
                return False
            pkg = _seven_mail_package(mail)
            if pkg is None:
                return False
            trial = copy.deepcopy(d)
            if not _grant_mail_inner(trial, dict(mail), receipt=receipt):
                return False
            trial["seven_login_supply"]["paid"].append(day)
            d.update(trial)
            return True
        if str(mail.get("type")) == "10":
            owner = str(state.ui(d).get("id") or "")
            quest = str(mail.get("sub_id") or "")
            if quest and str(mail.get("remark")) == "local_main_" + quest:
                if not owner or str(mail.get("user_id")) != owner:
                    return False
                # 发件凭证不代表已领。按玩家和首通任务记账，不用可能复用的邮箱行号。
                paid = d.get("_main_quest_mail_paid", {}).get(owner, {})
                if paid.get(quest):
                    mail.update(if_received="1", if_read="1")
                    return None
                trial, claimed_mail = deepcopy(d), dict(mail)
                if not _grant_mail_inner(trial, claimed_mail, receipt=receipt):
                    return False
                trial.setdefault("_main_quest_mail_paid", {}).setdefault(owner, {})[quest] = 1
                d.update(trial)
                mail.update(claimed_mail)
                return True
        mid = str(mail.get("id") or "")
        gun = str(mail.get("gun_id") or "").strip() not in ("", "0")
        if gun and (not mid or not _achievement_owner(mail, _achievement_player(d))):
            return False
        # 一键会继续处理下一封。坏附件不能把同封的部分资产带进下一次提交。
        # 纯钱包和普通道具信只复制相关库存，避免逐封复制整个旧档。10606 还会推进协议。
        if (gun or any(mail.get(k) not in (None, "", 0, "0", []) for k in
                       ("skin", "furniture", "equip_ids", "fairy_ids", "commander_uniform"))
                or any(i == 10606 for i, _ in _item_chunks(mail.get("item_ids")))):
            trial = deepcopy(d)
        else:
            fields = ("user_info", "explore_info", "item_with_user_info", "gift_with_user_info",
                      "_achievement_meta", "medal_with_user_info")
            trial = deepcopy({k: d[k] for k in fields if k in d})
        if not _grant_mail_inner(trial, dict(mail), receipt=receipt):
            return False
        meta = trial.setdefault("_achievement_meta", {})
        if gun:
            meta.setdefault("pending_gun_mails", {})[mid] = _gun_mail_tag(mail)
        elif mid:
            # 非人形信也可能在 L1 替换后丢失邮箱回执。内容摘要排除可变的已读、锁定标记。
            meta.setdefault("pending_mail_rewards", {})[mid] = rogue_card._mail_digest(mail)
        d.update(trial)
        mail.update(if_received="1", if_read="1")
        return True
    except (TypeError, ValueError, KeyError, AttributeError) as e:
        state.log_note("_grant_mail 解析失败 mail=%s: %r（跳过该封，不置 if_received）"
                       % (mail.get("id"), e))
        return False


def _grant_mail_inner(d, mail, *, receipt=None):
    """按邮件行发奖（mp/ammo/mre/part/core/gem/gem_pay/item_ids/coins/gun_id）。
    item_ids 形如 "41-50" 或 "41-50|9-10"（id-数量，| 分隔）。四基础资源走
    add_wallet（explore_info 钱包锚），其余只落 user_info。

    coins 是**"币种id-数量"**（客户端 5079 的 coins 列格式，如 "1-1120"）：
    1/2/3 = user_info.coin1/2/3（客户端 GetUserCoin(0x39ddb04) 同口径），
    其余 id 当道具发。旧实现直接 int(coins) → 遇到 "1-1120" 必崩。"""
    from .common import _fairy_reward_entries, _int_csv, _parse_fairy_reward, _uniform_ids_of
    from .shop import _grant_present
    # 只构造本路径实际发放的列。按 506 的对象数组回写家具、装备和妖精实例。
    pkg = _package(gem_pay=0)
    for key in ("mp", "ammo", "mre", "part", "core", "gem", "gem_pay"):
        pkg[key] = int(mail.get(key) or 0)
    if mail.get("user_exp") not in (None, ""):
        pkg["user_exp"] = mail["user_exp"]  # 由 _grant_package 在写入前严格校验
    for key in ("coins", "item_ids", "gift"):
        pkg[key] = ",".join("%d-%d" % (i, n) for i, n in _item_chunks(mail.get(key)) if i and n)
    pkg["furniture"] = _int_csv(mail.get("furniture"))
    pkg["equip_ids"] = _int_csv(mail.get("equip_ids"))
    pkg["fairy_ids"] = [f for f in _fairy_reward_entries(mail.get("fairy_ids"))
                        if _parse_fairy_reward(f)[0] > 0]
    skins = d.get("skin_with_user_info") or {}
    pkg["skin"] = ",".join(str(i) for i in dict.fromkeys(_int_csv(mail.get("skin")))
                           if str(i) not in skins)
    uniforms = _uniform_ids_of(mail.get("commander_uniform"))
    if uniforms:
        owned = {str(r["commander_uniform_id"]) for r in d.get("commander_uniform_info") or []}
        pkg["commander_uniform"] = [{"commander_uniform_id": i} for i in dict.fromkeys(uniforms)
                                    if str(i) not in owned]
    for key in ("chip", "sangvis", "bp_pay"):
        v = mail.get(key)
        if v not in (None, "", "0", 0, []):
            pkg[key] = v
    _grant_present(d, pkg)
    from .quest import record_medals
    record_medals(d, _item_chunks(pkg["item_ids"]))
    gun_id = str(mail.get("gun_id") or "").strip()
    if gun_id not in ("", "0"):
        from .common import _grant_gun
        from .factory import _gun_5005
        # _mission_reward_mail_row 用 _mail_csv 写入，重复模板也逐份发放。
        for part in gun_id.split(","):
            if not part.strip().isdigit() or not _gun_5005(int(part)):
                raise ValueError("invalid mail gun")
            _grant_gun(d, int(part))
    if receipt is not None:
        receipt.update(pkg)  # 人形由 _claim_mails 对已追加的实例统一投影
    mail["if_received"] = "1"
    # 领取附件同时视为已读；勋章邮件还须由 get_mail_resource 移除，避免首页重复提示。
    mail["if_read"] = "1"
    return True


def _mail_result(d):
    mails = _client_mails(mails_content(), d)
    as_dict = {str(m.get("id")): m for m in mails if isinstance(m, dict)}
    return {"mail_list": as_dict, "index_getmaillist": mails, "list": mails,
            "item_with_user_info": d.get("item_with_user_info", []),
            "gun_with_user_info": d.get("gun_with_user_info", []),
            "user_info": state.ui(d)}


def _claim_mails(apply, note, mid=None):
    from collections import Counter
    from .quest import _career_claim, _career_save_mails

    def attachment_row(m):
        kind = str(m.get("type"))
        if kind in ("14", "21") or (
                kind == "10" and m.get("sub_id")
                and str(m.get("remark")) == "local_main_" + str(m["sub_id"])):
            return None  # 有各自的业务收据，不靠邮箱行识别
        # 行号可复用：还须匹配收件人、发信内容和整份附件。已读/锁定不改变原信。
        return json.dumps({k: v for k, v in m.items()
                           if k not in ("if_read", "if_received", "if_locked")},
                          sort_keys=True, ensure_ascii=False, separators=(",", ":"))

    receipt_key = "_mail_attachment_pending"
    with state._lock:
        _recover_chapter_mail()
        _settle_seven_login_now(issue=False)
        d = state.load()
        owner = str(state.ui(d).get("id") or "")
        pending = set(d.get(receipt_key, {}).get(owner, ()))
        mails = mails_content(for_update=True) if pending else mails_content()
        seen = Counter()
        candidates = []
        projecting = set()
        for m in list(mails):
            row = attachment_row(m)
            if row is None:
                continue
            seen[row] += 1
            if str(m.get("if_received")) == "1":
                continue
            # 同号同内容也可能有多行；只补账原邮箱中的对应一行。
            receipt = f"{seen[row]}:{row}"
            if receipt in pending:
                projecting.add(receipt)
                if str(m.get("type")) == "2":
                    mails.remove(m)
                else:
                    m.update(if_received="1", if_read="1")
            else:
                candidates.append((m, receipt))

        package = _career_claim(d, mails, mid=mid)
        player, paid = _achievement_paid(mails, d)
        selected = [m for m in mails if str(m.get("type")) == "2" and m.get("sub_id")
                    and (mid is None or str(m.get("id")) == mid) and _achievement_owner(m, player)]
        # 首胜附件与收据同写。玩家档提交后丢失邮箱回执，只补领信状态。
        issued = [(m, key) for m in mails if (mid is None or str(m.get("id")) == mid)
                  and (key := rogue_card.issued_mail(d, m))]
        repaired = False
        for m, key in issued:
            if d[rogue_card.BOOK]["mail"][key].get("paid") and str(m.get("if_received")) != "1":
                m.update(if_received="1", if_read="1")
                repaired = True
        for field, tag in (("pending_gun_mails", _gun_mail_tag),
                           ("pending_mail_rewards", rogue_card._mail_digest)):
            pending_meta = (d.get("_achievement_meta") or {}).get(field)
            if not pending_meta:
                continue
            # L1 已提交、邮箱替换中断时只补领取标记。下次随业务提交清掉已确认的收据。
            unconfirmed = {}
            for m in mails:
                key = str(m.get("id"))
                if (key in pending_meta and str(m.get("if_received")) != "1"
                        and pending_meta[key] == tag(m)):
                    unconfirmed[key] = pending_meta[key]
                    if mid is None or mid == key:
                        m.update(if_received="1", if_read="1")
                        repaired = True
            d["_achievement_meta"][field] = unconfirmed
        recovered = False
        for m in selected:
            if str(m["sub_id"]) in paid and _record_achievement_claim(d, m):
                recovered = True
        try:
            # 生涯已在 _career_claim 生成带等级、编制和技能的投影，只追加普通附件。
            start = len(d.get("gun_with_user_info") or [])
            outcome = apply(d)
            if len(outcome) == 3:
                changed, removed, apply_repaired = outcome
                repaired = repaired or bool(apply_repaired)
            else:
                changed, removed = outcome
            added = (d.get("gun_with_user_info") or [])[start:]
            # 领后删信中断或同批有重复信，只清理本次选中的本人成就邮件。
            paid = (d.get("_achievement_meta") or {}).get("paid_ids", [])
            stale = [m for m in selected if str(m["sub_id"]) in paid and m in mails]
            for m in stale:
                mails.remove(m)
            projecting.update(receipt for m, receipt in candidates if str(m.get("if_received")) == "1")
            committed_mail = bool(changed or package["career_mail_ids"])
            if committed_mail or recovered or repaired:
                # 只保留本次仍待投影的原信；已读回领取标志或已移除的旧收据随下一笔落账退役。
                if projecting:
                    d.setdefault(receipt_key, {})[owner] = sorted(projecting)
                elif pending:
                    receipts = d.get(receipt_key) or {}
                    if owner in receipts:
                        del receipts[owner]
                        if not receipts:
                            d.pop(receipt_key, None)
                state.save(d, note)
            if changed:
                _settle_seven_login_now(issue=False)
            if changed or stale or repaired or projecting:
                _save_mails()
            if projecting and not committed_mail:
                # 补写成功后退役收据；正常重读已领取行不需要另写 L1。
                receipts = d.get(receipt_key) or {}
                if owner in receipts:
                    del receipts[owner]
                    if not receipts:
                        d.pop(receipt_key, None)
                state.save(d, "mail attachment projection reconciled")
            if package["career_mail_ids"]:
                _career_save_mails(d, list(mails_content(for_update=True)), paid_only=True)
        finally:
            # 删信只是一份投影。回滚或写入中断后重新从磁盘取得真实的邮箱。
            with _lock:
                _cache.pop("mails", None)
        result = _mail_result(state.load())
        if package["career_mail_ids"]:
            if mid is None:
                result.update(package)
            else:
                # 单领从邮件本身建包，保留服务器生成的实例和生涯收据。
                for k in ("career_mail_ids", "gun_id", "guns", "equips", "fairys", "sangvis_list"):
                    if k in package:
                        result[k] = package[k]
        if added:
            from .common import _package_gun
            _merge_package(result, {"gun_id": [int(g["gun_id"]) for g in added],
                                    "guns": [_package_gun(g) for g in added]})
        committed = bool(changed or package["career_mail_ids"])
        result = _achievement_reply(result, committed)
        if committed and isinstance(result, dict):
            result.achievement_inventory_changed = True
        return changed, removed, result


class _MailClaimReply(dict):
    """标记确已领取；不把成就后置的内部信号序列化给客户端。"""


@handler("Index/getMailResource")
@handler("Index/getResourceInMail")
def get_mail_resource(uid, req):
    """领取单封邮件奖励；兼容安卓实际路由名与字段名。

    安卓客户端实抓走 Index/getResourceInMail，body 的邮件 id 键叫
    mail_with_user_id。与旧版 mail_id 共用同一领取和幂等路径。
    """
    mid = str(req.get("mail_id") or req.get("mail_with_user_id")
              or req.get("id") or "")

    granted = False

    def apply(_d):
        nonlocal granted
        mails = mails_content()
        changed = repaired = False
        removed = 0
        for m in list(mails):
            if str(m.get("id")) != mid:
                continue
            if str(m.get("type")) == "2" and not _achievement_owner(m, _achievement_player(_d)):
                continue
            if str(m.get("if_received")) != "1":
                claim = _grant_mail(_d, m)
                if claim is None:
                    repaired = True
                    continue
                if not claim:
                    continue
                changed = granted = True
            # 成就奖励邮件 (type 2)：Index/home 每次都把 mail.json 全量下发。
            # 若领取过的成就邮件仍留在表里，客户端每次回首页都会重新把它当成
            # 待领取奖励，再次弹 ShowAchieveReward 并请求 getResourceInMail。
            # 2026-12-20 真机：解锁成就 自律作战重复弹多次；只设 if_read=1
            # 不够，领取后把该邮件从列表移除，同一路径才不再请求/弹窗。
            if str(m.get("type")) == "2":
                mails.remove(m)
                removed += 1
                changed = True
        return changed, removed, repaired

    _, removed, result = _claim_mails(apply, "Index/getMailResource id=%s" % mid, mid)
    if removed:
        state.log_note("Index/getMailResource 移除已领取成就邮件 id=%s" % mid)
    if granted or result.get("career_mail_ids"):
        result.achievement_inventory_changed = True
    return result


@handler("Index/quickGetResourceInMails")
def quick_get_resource_in_mails(uid, req):
    """一键领取全部可领邮件。"""
    receipts = []

    def apply(_d):
        mails = mails_content()
        n = 0
        removed = 0
        repaired = False
        for m in list(mails):
            if str(m.get("if_received")) != "1" and str(m.get("if_locked")) != "1":
                receipt = {}
                claim = _grant_mail(_d, m, receipt=receipt)
                if claim is None:
                    repaired = True
                    continue
                if not claim:
                    continue
                receipts.append(receipt)
                n += 1
                # 同 get_mail_resource：已领取的 type=2 成就邮件不再保留，
                # 否则首页全量邮件列表会把它重新注入并反复弹成就。
                if str(m.get("type")) == "2":
                    mails.remove(m)
                    removed += 1
        return n, removed, repaired

    n, removed, result = _claim_mails(apply, "Index/quickGetResourceInMails")
    # 根层是本次新增量。生涯包已提交并投影一次，不能再从钱包或整份邮箱回算。
    for key in ("mp", "ammo", "mre", "part", "gem", "gem_pay", "core", "user_exp"):
        result.setdefault(key, 0)
    for receipt in receipts:
        _merge_package(result, receipt)
        if receipt.get("fairys"):
            result.setdefault("fairys", []).extend(receipt["fairys"])
    for key in ("item_ids", "gift", "coins"):
        if result.get(key):
            amounts = {}
            for item, count in _item_chunks(result[key]):
                amounts[item] = amounts.get(item, 0) + count
            result[key] = ",".join("%d-%d" % pair for pair in amounts.items())
    if n:
        state.log_note("quickGetResourceInMails -> %s mails" % n)
    if removed:
        state.log_note("Index/quickGetResourceInMails 移除已领取成就邮件 %s 封" % removed)
    if n or result.get("career_mail_ids"):
        result.achievement_inventory_changed = True
    return result


@handler("Index/deleteMails")
def delete_mails(uid, req):
    """删除邮件（{mail_ids:[...]}）。"""
    ids = req.get("mail_ids") or []
    if not isinstance(ids, list):
        ids = [ids]
    ids = {str(i) for i in ids}

    def apply(_d):
        _deliver_chapter_mail(_d)
        all_mails = mails_content()
        player, paid = _achievement_paid(all_mails, _d)
        keep = []
        for mail in all_mails:
            if str(mail.get("id")) not in ids:
                keep.append(mail)
            elif str(mail.get("type")) == "2":
                if not _achievement_owner(mail, player):
                    keep.append(mail)
                elif str(mail.get("sub_id")) in paid:
                    _record_achievement_claim(_d, mail)
        all_mails[:] = keep
        return True

    with state._lock:
        try:
            state.mutate(apply, "Index/deleteMails ids=%s" % sorted(ids))
            _save_mails()
        finally:
            # L1 替换前失败时，旧信上的已领凭据仍在磁盘，不能沿用试删过的缓存。
            with _lock:
                _cache.pop("mails", None)
    d = state.load()
    return _mail_result(d)


@handler("Index/lockMail")
def lock_mail(uid, req):
    """锁定/解锁邮件（{mail_id}）。"""
    mid = str(req.get("mail_id") or "")

    def apply(_d):
        for m in mails_content():
            if str(m.get("id")) == mid:
                m["if_locked"] = 0 if str(m.get("if_locked")) == "1" else 1
        return True

    with state._lock:
        state.mutate(apply, "Index/lockMail id=%s" % mid)
        _save_mails()
    d = state.load()
    return _mail_result(d)


@handler("Index/getOneMail")
def get_one_mail(uid, req):
    """读一封邮件（标记已读）。"""
    mid = str(req.get("mail_id") or req.get("id") or "")

    def apply(_d):
        for m in mails_content():
            if str(m.get("id")) == mid:
                m["if_read"] = "1"
        return True

    with state._lock:
        state.mutate(apply, "Index/getOneMail id=%s" % mid)
        _save_mails()
    d = state.load()
    return _mail_result(d)


def _win_type_id_for_spot_type(spot_type):
    """5073 里「所有 type=N 点位归我方」（1102: N）对应的条件 id；没有回空串。"""
    global _WIN_TYPE_INDEX, _WIN_TYPE_INDEX_SRC
    if int(spot_type or 0) <= 0:
        return ""
    src = stc("5073")
    if src is not _WIN_TYPE_INDEX_SRC:
        _WIN_TYPE_INDEX = _file_table_index("5073")
        _WIN_TYPE_INDEX_SRC = src
    for cid, row in (_WIN_TYPE_INDEX or {}).items():
        try:
            if _mi_int(row, "type") != 1102:
                continue
            if _first_int(_mi_str(row, "arguments")) == int(spot_type):
                return str(cid)
        except (TypeError, ValueError):
            continue
    return ""


def _synthesize_win_type(mid, win_spot):
    """「只有 win_spot_id、没有 win_type」的关卡 → 补一个 1102 条件 id。

    **为什么必须补**（2026-11-21 反汇编手机版确认）：
      · `DeploymentUIController::CheckAllWinType`(0x22b5ecc, PC 0x181F7CCF0)
        只判三件事：`useWinStep` → CheckWinStep、`win_type` → CheckWinTypeOr、
        `lose_type` → CheckWinTypeOr。**没有 win_spot 分支**。
      · `winSpotId` 只在 `DeploymentUIController::RefreshUI`(0x181F97930)
        → `CheckWinTarget` → `DeploymentSpotController::CheckWinTarget`
        (0x1824EC270) 里被遍历，用途是**画目标点标记**，不判胜。
      · 1-1（mission 5）的 `win_type` / `win_step` / `lose_type` **全是空串**
        ⇒ 客户端对这张图什么都不判，永远不会自己认为胜利，也就不会弹结算。
      · 而 `RequestMoveTeamHandle` 只读 `type5_score` / `after_energy` / `ap`
        （keyscan 扫描 meta=69504 实证），服务端塞进 teamMove 响应的
        `mission_win_result` **客户端一个字节都不读**。

    所以对这类"纯 win_spot 关"必须由服务端把条件翻译成客户端认识的
    win_type。1-1 的 `win_spot_id=91` 是 type=1 的敌方指挥部，5073 里
    `id=1` 恰好是 `type=1102, arguments='1'` =「所有 type=1 点位归我方」——
    语义与「占领敌方指挥部」完全一致。

    服务端自己的 `_mission_win_check3` 先判 win_spot、成立即返回，所以
    补这个串不会改变服务端的胜负口径，只是让客户端也能判。
    """
    mid = int(mid or 0)
    win_spot = int(win_spot or 0)
    if not mid or not win_spot:
        return ""
    for sid, _bel, typ, _route, _enemy, _pkg in _map_spots(mid):
        if int(sid) == win_spot:
            return _win_type_id_for_spot_type(int(typ or 0))
    return ""


@handler("Mission/combinationInfo")
@event_routes.serialized
@_zlsr_entry
def mission_combination_info(uid, req):
    """作战设置面板的组合/推荐信息。实抓请求 {"mission_id":151}（2026-10-03）。

    响应键是 **mission_combination_info**（不是 combination_info）——从客户端
    字面量表反查得到（metadata 里只有 `mission_combination_info`，没有
    `combination_info`）。

    **值必须是"装着 JSON 的字符串"**（嵌套 JSON），不能直接给对象/数组：
    `RequestMissionCombination::SuccessJsonHandleData`(0x2ea14c4) 会
    `json.get_Item('mission_combination_info').ToString()` → `Replace('\\\\','/')`
    → `JsonMapper.ToObject()` → `new MissionCombination(missionInfo, obj, flag)`，
    再把结果写进 `MissionInfo[0x440]`。给数组时 LitJson 的 ToString() 返回
    "JsonData"（不是 JSON），客户端抛
    `JsonException: Invalid character 'J' in input string`（2026-10-03 实证）。

    `MissionCombination`（fields_of 读出的字段）：+0x10 useMapSpecialType、
    +0x14 specialType(MapSpecialType)、+0x18 useSpotpackage、
    **+0x20 spotpackages(List<int>)**、+0x30 medal_type_silver、+0x40 win_step、
    +0x50 win_type、+0x58 lose_type、+0x60 dropmissionkey、+0x6c limitTeam …
    其中 specialType 决定"当前地图模式"（夜战图要 Night），而 spotpackages
    正是 DeploymentSpotController::get_packageIgnore(0x285c944) 里
    `mi[0x440][0x20].Contains(spotInfo[0x9c])` 读的那张表 —— 给对之后
    夜战图的点位才会被认为"未被包裹忽略"、才可点。"""
    mid = req.get("mission_id", 0)
    # 胜负条件来自服务端 STC 5016（不是客户端本地表）：MissionCombination::.ctor
    # (0x2f5ea98) 对 win_step/win_type/lose_type 逐键 Contains，**值非空字符串**
    # 才把 useWinStep/useWinType 标志置 1（IsNullOrEmpty 时清 0）。
    # 之前硬编码空串 = 关闭胜负判定，这就是 14-1 打满两回合不结算的根因
    # （docs/M5.5_spotaction_breakthrough.md 续九）。
    # 字段映射（_table_meta.json 5016.columns）：
    #   win_step=col79 / win_type=col72 / lose_type=col83 / medal_type_silver=col73。
    mrow = _mission_row(mid) or {}
    win_step = _mi_str(mrow, "win_step").strip()
    win_type = _mi_str(mrow, "win_type").strip()
    lose_type = _mi_str(mrow, "lose_type").strip()
    medal_silver = _mi_str(mrow, "medal_type_silver").strip()
    # 纯 win_spot 关（win_type 空串）→ 补一个客户端能求值的 1102 条件。
    # 客户端 `CheckAllWinType` 没有 win_spot 分支，不补的话这张图（1-1 等
    # 99 张主线）客户端永远不认为胜利，结算面板不弹；详见
    # `_synthesize_win_type` 的反汇编依据。
    if not win_type:
        win_type = _synthesize_win_type(mid, _mi_int_first(mrow, "win_spot_id"))
    comb = {
        "useMapSpecialType": True,
        # MapSpecialType.Normal(0)/Night(1)：**按任务真实值**（STC 5016 第 9 列）。
        # 报真值 ⇒ 客户端走 night_spots/night_enemy 分支，夜战敌队才建得出来
        # （2026-10-04 实机：startEnemyTurn 里 20 个敌队全部 CreateTeam）。
        # GF_DAY=1 强制报 Normal（旧绕过，排查用；代价=敌队建不出来）。
        "specialType": 0 if NIGHT_VISION_BYPASS else _mission_special_type(mid),
        "useSpotpackage": False,
        "spotpackages": [],
        # 银牌/金星条件 id 原样回字符串；5073 里再解析 type/arguments。
        "useMedalTypeSilver": bool(medal_silver),
        "medal_type_silver": medal_silver,
        "useWinStep": bool(win_step),
        "win_step": win_step,
        "useWinType": bool(win_type),
        "win_type": win_type,
        "lose_type": lose_type,
        # 胜利点位（1-1 mission 1 = 7、1-1(5) = 91）：MissionCombination 没有
        # 这个字段的读点，但按 45+10 计划要求一并下发；客户端忽略多余键。
        "win_spot_id": _mi_int_first(mrow, "win_spot_id"),
        "useWinSpot": bool(_mi_int_first(mrow, "win_spot_id")),
        "dropmissionkey": "",
        "uselimitTeam": False,
        "limitTeam": 0,
        "totalTeamLimit": 0,
        "squadCanTotalLimit": False,
        "uselimitSquad": False,
        "limitSquad": 0,
        "uselimitSangvis": False,
        "limitSangvis": 0,
        "uselimitVehicle": False,
        "limitVehicle": 0,
        "useForceType": False,
        "useOtherTeamTurn": False,
        "useDemoMission": False,
        "useRoundConfig": False,
        "playerMissionControllerId": 0,
        "enemyMissionControllerId": 0,
        "thirdMissionControllerId": 0,
    }
    event_routes.combination(_arg_int(mid), comb)
    if _arg_int(mid) in zlsr_event.MISSIONS:
        comb["dropmissionkey"] = mrow["drop_mission_key"]
    minigame_t2.combination(_arg_int(mid), comb)
    # 记住本次部署的任务 id：部署阶段发生在 startMission 之前，
    # _BATTLE["mission_id"] 还是空的；用它取当前图的 ally_team_id。
    try:
        _BATTLE["deploy_mission_id"] = int(mid or 0)
    except (TypeError, ValueError):
        _BATTLE["deploy_mission_id"] = 0
    _BATTLE.pop("deploy_epoch", None)
    if _BATTLE["deploy_mission_id"] in event_routes.CT or _BATTLE["deploy_mission_id"] in zlsr_event.MISSIONS:
        from .battle import _reset_epoch
        _BATTLE["deploy_epoch"] = _reset_epoch(state.load(), _BATTLE["deploy_mission_id"])
    # 新一次部署 = 新一局：上一局可能没走 finish/abort（直接返回选关），
    # support_limit/support_team_ids 不能带进本局的 allyMysideSet。
    # 置 -1 让 _apply_ally_set 按本次 deploy_mission_id 重新查 5016。
    _BATTLE["support_limit"] = -1
    _BATTLE["support_team_ids"] = []
    _BATTLE["support_result"] = {}
    # 部署任务 id 必须随 battle_state 落盘：服务端在 deploy 阶段重启后，
    # Friend/teamGuns 仍要按本次要打的图取预设友军（评审修复）。
    _save_battle_state()
    return {"mission_combination_info": json.dumps(comb, separators=(",", ":")),
            "mission_id": mid}


# ------------------------------------------------- 部署补给（梯队弹药/口粮）
# GFL 口径：梯队弹药/口粮挂在每把枪上（gun_with_user_info.ammo/mre，上限
# 10），battleFinish 每战 -2 弹药 -1 口粮（见 mission_battle_finish 的
# 消费块）。官服在**部署梯队时自动补满**（部署补给免费、不扣仓库）；
# 本地移植此前无人补给，枪一旦被战斗扣光（如 1-1 的 M327 ammo=0/mre=0），
# 客户端战斗模拟里弹药 0 的枪不能攻击 → 双方零伤害 → 战斗永不超时、
# battleFinish 永不发出（验收单 C2 死锁放大器，2026-11-22 实锤：
# l1.json team1 枪 ammo=0/mre=0 与「部署后弹药 0/10」完全吻合）。
# 2026-11-22 第 5 轮口径定案（验收线索②，5/5 样本跨 4 轮实测回归）：
# 客户端部署面板的梯队弹药显示 = L1 枪行 ammo × **2**（12/6、20/10、16/8、
# 20/10 四轮样本全成立），口粮显示 = L1 枪行 mre **原值**（20/10、16/9 等
# 全成立）。因此「面板 10/10」的账本口径是 **ammo=5 / mre=10**；「每战
# 显示 -2 弹药 -1 口粮」（验收 C3）对应 **账本 -1 ammo / -1 mre**。第 1-4
# 轮的「补满 10/10、扣 -2/-1」是错误口径（显示 20/10、每战显示 -4/-1，
# 与 C1/C3 判据恒差一个 ×2）。
# 2026-12-14 规格 B 节定案（撤销第 53 轮的 20/20 绕法，回到真实容量 5/10）：
#   · 官方帮助文本（本仓库 server/data/cdn/ResConfigLocal.full.bak 的 UTF-8
#     段，2026-12-14 字节检索命中）：
#       「梯队每回合消耗10%口粮，每次战斗将消耗20%弹药和10%口粮」
#       「满补给梯队，中途不经过补给只能连续进行五场战斗，之后会处于弹药
#        耗尽状态无法射击」
#     ⇒ 满弹药 = 5 格 × 20% = 5 战；满口粮 = 10 格 × 10% = 10 战。
#   · 显示层历史 4 轮样本：弹药 = L1 ammo × 2、口粮 = L1 mre 原值；
#     5/10 对应面板 10/10，每战账本 -1/-1 对应面板 -2/-1（-20%/-10%）。
#   · 「弹药耗尽」拦截阈值复核（2026-12-14，客户端反汇编）：
#       - DeploymentAllyTeamFloatingInfo::ShowAmmoMreMessage(VA 0x21ec490)
#         对普通梯队累加每把枪的 fakeAmmo/fakeMre，只在**总值为 0** 时追加
#         Data.GetLang(30032)/GetLang(30033)（按调用顺序对应「弹药耗尽/口粮
#         耗尽」）；没有「本次需要 ≥2 格」这类判断。
#       - DeploymentUIController 出击按钮路径(VA 0x22b1a0c) 只检查梯队数量/
#         受损，不检查弹药；DeploymentController::RequestStartMission
#         (VA 0x20973a4) 也不检查弹药。
#       ⇒ 静态证据不支持「账本 4 就拦」的 4 格阈值；历史现象更可能是客户端
#         本地梯队弹药已为 0（客户端 L1 与服务端账本不同步，见下方第 11 轮
#         定案）或只是浮动提示。仍需 P0 受控实测：改 L1 → 进关看面板 → 打
#         一局 → 再看出击是否被拦。本轮无 adb/设备，P0 未跑。
#   · 1-1(mission 5) 主路线只需 88→89→90→91 三战，5/10 足够；官方五战上限
#     之外还有 battle.py::_auto_supply_on_supply_spots（停在己方机场/指挥部
#     回合结束补满）兜底。
GUN_SUPPLY_AMMO = 5
GUN_SUPPLY_MRE = 10
# 每战账本消耗（本 ask 未改；历史口径见下方注释）
BATTLE_AMMO_COST = 1
BATTLE_MRE_COST = 1
# 历史口径（已作废，仅留档）：
#   · 2026-12-01 第 53 轮曾把 ammo/mre 抬到 20/20，绕开当时观察到的「弹药
#     耗尽」拦门；代价是弹药显示 40/10 恒满，用户看到「不消耗弹药」。
#   · 第 52 轮曾记录「L1 4/8（cap=6 打完 2 战）时客户端弹『弹药耗尽』并
#     拒绝出战」。本轮按规格撤销 20/20，并把该现象的静态复核结论写在上面
#     常量注释里（客户端只在弹药代价 == 0 时提示；无 4 格阈值证据）。
#   · 手工改 content/player/l1.json 无效：`_supply_deployed_teams` 会按常量
#     无条件归位（`if cur != cap: gun[k] = str(cap)`），唯一旋钮是常量。
#   · 客户端部署面板弹药数字读客户端本地值，与服务端 L1 没有实时同步
#     （第 11 轮实机定案），因此不能用面板数字反推 L1 口径。
# 通用性：按 team_id 匹配枪行，对任意关卡/任意梯队生效；不写死 mid/点位；
# 每战消耗常量 BATTLE_AMMO_COST=1 / BATTLE_MRE_COST=1 不变（显示 -2/-1）。


def _deployed_gun_rows(d, team_ids):
    from .factory import _gun_rows_read

    return [gun for gun in _gun_rows_read(d)
            if _battle_formation_id(gun.get("team_id")) in team_ids]


def _has_deployed_formation(guns):
    return any(_battle_formation_id(g.get("id")) and _battle_formation_id(g.get("gun_id")) for g in guns)


def _deployment_supply_updates(guns):
    """部署是无消耗归满；不可解释的旧弹粮也按非满值归位，不依赖旧值算差额。"""
    updates = []
    for gun in guns:
        fields = {}
        for key, cap in (("ammo", GUN_SUPPLY_AMMO), ("mre", GUN_SUPPLY_MRE)):
            value = gun.get(key)
            if state._int_or_zero(value) != cap or (isinstance(value, float) and value != cap):
                fields[key] = str(cap)
        if fields:
            updates.append((gun, fields))
    return updates


def _supply_deployed_teams(team_ids, *, draft=None):
    """部署梯队补给：队内每把枪 ammo 归位到 GUN_SUPPLY_AMMO=5、
    mre 归位到 GUN_SUPPLY_MRE=10（2026-12-14 规格 B 节真实容量）。

    依据：官方帮助文本「每次战斗消耗20%弹药和10%口粮」「满补给梯队只能
    连续进行五场战斗」⇒ 满弹药 5 格、满口粮 10 格；每战账本 -1/-1 对应
    显示 -20%/-10%。客户端面板的弹药/口粮数字读客户端本地值，与服务端
    L1 无实时同步（第 11 轮实机定案），所以这里只负责把服务端账本归位到
    与显示口径一致的容量，不依赖响应下发。

    通用机制：按 gun_with_user_info.team_id 匹配请求 spots 里出现的梯队 id，
    对任意关卡/任意梯队生效；不写死 mid、不预设点位。不扣仓库（官服部署
    补给免费）。**只落 L1，不下发响应**——历史第 2 轮取证定案：下发与显示
    零耦合，补给只需让账本与客户端显示口径对齐。
    """
    want = {_battle_formation_id(t) for t in (team_ids or [])} - {0}
    if not want:
        return []
    team_names = ",".join(map(str, sorted(want)))

    def apply(d):
        updates = _deployment_supply_updates(_deployed_gun_rows(d, want))
        for gun, fields in updates:
            gun.update(fields)
        return [gun for gun, _ in updates]

    if draft is not None:
        hit = apply(draft)
    else:
        with state._lock:
            d = state.load()
            hit = apply(d)
            # 满补给或没有命中时零写；定位与落盘用同一份 L1 的原行。
            if not hit:
                return []
            state.save(d, "battle: deploy supply teams=%s" % team_names)
    if hit:
        print("[battle] deploy supply: %d guns refilled "
              "(ammo=%d, mre=%d, teams=%s)"
              % (len(hit), GUN_SUPPLY_AMMO, GUN_SUPPLY_MRE, team_names), flush=True)
    return hit


def _startup_supply_all_teams():
    """服务启动时把全部梯队枪 ammo/mre 归位到 5/10（2026-12-14 第 3 轮）。

    为什么需要：客户端部署面板的梯队弹药/口粮读的是**登录时 Index/index
    下发的 L1 本地副本**；上一局战斗后 L1 是 4/9，下一次登录面板就显示
    48/60、54/60（未满格）。Mission/startMission 的部署补给发生在面板之后，
    救不了已经渲染的面板（第 3 轮实机：部署面板 ammoOk=false，进图后按
    「补给」才同步到 60/60）。服务启动时先把 L1 归位，下一次登录的 L1 原文
    就是 5/10，面板直接满格。

    只写 L1 的 gun_with_user_info.ammo/mre，不扣仓库、不改游戏规则；L1
    已经是 5/10 时不调用 mutate（不产生无谓的整文件写和 changes.log）。
    由 `python gfserver.py` 启动时触发；测试/工具进程（argv[0] 不是
    gfserver.py）不执行。GF_STARTUP_SUPPLY=0 可显式关闭。
    """
    from .battle import _load_battle_state

    if getattr(_load_battle_state, 'l1_deferred', False):
        return  # 即使 L1 已恢复可读，也不能在原局核对前改写弹粮。
    try:
        d = state.load()
        teams = sorted({str(g.get("team_id") or "0")
                        for g in (d.get("gun_with_user_info") or [])
                        if str(g.get("team_id") or "0") not in ("", "0")})
        if not teams:
            return
        want = set(teams)
        need = False
        for g in d.get("gun_with_user_info") or []:
            if str(g.get("team_id") or "0") not in want:
                continue
            if (str(g.get("ammo")) != str(GUN_SUPPLY_AMMO)
                    or str(g.get("mre")) != str(GUN_SUPPLY_MRE)):
                need = True
                break
        if not need:
            return
        hit = _supply_deployed_teams(teams)
        print("[battle] startup supply: %d guns refilled to ammo=%d/mre=%d"
              % (len(hit), GUN_SUPPLY_AMMO, GUN_SUPPLY_MRE), flush=True)
    except Exception as _e:  # noqa: BLE001 —— 启动补给失败不阻断服务
        print("[battle] startup supply skipped: %s" % _e, flush=True)


def _rotate_battle_evidence_logs():
    """每局出击时把证据日志切到本局（2026-12-14 第 4 轮）。

    tools/battle_evidence.py 的 H2/H4/H5 是**全域扫描**；设备日志跨局
    累积后，12-05/12-06 的历史条目会把本局判红（r3 实机：9 条历史
    startEnemyTurn 带 mission_win_result、1 条历史 abortMission、2 条
    startEnemyTurn event=win）。这里在 Mission/startMission 入口把
    battle_settle.log / endturn_diag.log 清空，并只保留 mission_bodies.log
    里**最后一条 startMission 请求块及其后的内容**（本轮请求/响应）。
    只动证据日志，不碰战斗账本/响应；任何失败只打印一行诊断，不阻断出击。
    """
    log_dir = "logs"
    for name in ("battle_settle.log", "endturn_diag.log"):
        path = os.path.join(log_dir, name)
        try:
            with open(path, "w", encoding="utf-8", newline=""):
                pass
        except OSError as exc:
            print("[battle] rotate evidence log %s failed: %s"
                  % (path, exc), flush=True)
    path = os.path.join(log_dir, "mission_bodies.log")
    try:
        with open(path, "r", encoding="utf-8", errors="replace",
                  newline="") as fh:
            raw = fh.read()
        last = None
        # 只认**请求**块（排除 [resp ...] 头）；保留该块到文件末尾。
        for last in re.finditer(
                r"(?m)^\[(?!resp\s)[^\]\r\n]+\]\s+Mission/startMission\b", raw):
            pass
        keep = raw[last.start():] if last is not None else ""
        with open(path, "w", encoding="utf-8", newline="") as fh:
            fh.write(keep)
    except OSError as exc:
        print("[battle] rotate evidence log %s failed: %s"
              % (path, exc), flush=True)


def _chapter_story(uid, req, mid, mission, d):
    """506 GotoDeployment 直接消费 startMission 的胜利对象，之后才播放 AVG。"""
    import achievement_system
    import event_control

    stamp = req.get("ally_id", 0)
    if (_BATTLE.get("mission_id") or not _uint(stamp)
            or any(req.get(k, []) != [] for k in ("spots", "squad_spots", "vehicle_spots",
                                                  "sangvis_spots", "ally_spots", "mission_ally_spots"))):
        return {"__raw_text__": "error:202|剧情出击参数无效。"}
    _deliver_chapter_mail(d)
    row = _ensure_open(d, mid)
    meta = d.setdefault("_achievement_meta", {})
    stamps = meta.setdefault("story_start", {})
    first_win = not _mi_int(row, "win_counter")
    # 506 发送的 ally_id 是该次出击时间。无时间的旧客户端只能确认首次，不重复结算。
    replay = not first_win and stamp <= _mi_int(stamps, str(mid))
    if not replay:
        row.update(counter=str(_mi_int(row, "counter") + 1),
                   win_counter=str(_mi_int(row, "win_counter") + 1),
                   bestrank=str(max(1, _mi_int(row, "bestrank"))))
        stamps[str(mid)] = stamp
        if first_win:
            _grant_mission_rewards(d, mid, state.now())
            for iid, qty in _guaranteed_items(mission).items():
                state.add_item(d, iid, qty)
        for iid, qty in event_control.stage_clear_tokens(mission["campaign"]):
            state.add_item(d, iid, qty)
        _quest_tick(d, "mission")
        achievement_system.record_mission(d, uid, "c_mission", mid)
    delta, targets = _event_progress(d, mid)
    targets = {t for t in targets if not _mission_row(t).get("open_mission_items")}
    if not replay:
        _apply_event_progress(d, delta, targets)
        state.save(d, "Mission/startMission story mid=%d" % mid)
        _deliver_chapter_mail(d)
    payload = _mission_payload(mid, "win", {})
    targets.add(mid)
    payload["gf_story_rows"] = _story_result_rows(
        r for r in d["mission_with_user_info"] if _mi_int(r, "mission_id") in targets and _available(r))
    return dict(mission_id=mid, result=True, mission_win_result=payload, win_type_ids=[], guns=[])


def _simulation_mid(mid):
    return SIMULATION_MISSION_MIN <= (mid or 0) <= SIMULATION_MISSION_MAX


def _simulation_phase():
    return [_BATTLE.get(k) for k in ("uid", "mission_id", "seed", "battle_started_ns")]


def _simulation_run(d):
    """只保留当前局。和章节回执一样留在不投影到登录的 L1 私有区。"""
    phase = _simulation_phase()
    run = d.get("_achievement_meta", {}).get("simulation")
    if not all(phase) or str(state.ui(d).get("id")) != phase[0]:
        return None
    if run is not None:
        return run if run.get("phase") == phase else None
    # 升级前的在局记录没有入场回执。只承认带原版开局标记的战局。
    if ("simulation_start" not in _BATTLE and _BATTLE.get("simulation_reward_mid") == phase[1]
            and type(_BATTLE.get("simulation_rewarded")) is bool):
        return {"phase": phase}
    return None


def _simulation_deployed(mid, req, player):
    """通用开局还容许空占位行。收费前确认本图有实际出击单位。"""
    sites = {r[0] for r in _map_spots(mid)}
    deployed = False
    for key, actor in (("spots", "team_id"), ("vehicle_spots", "vehicle_with_user_id"),
                       ("sangvis_spots", "sangvis_team_id")):
        spots = req.get(key) or []
        if not isinstance(spots, list):
            return False
        for row in spots:
            if _develop_number(row, "spot_id", minimum=1) not in sites:
                return False
            field_name = "team_id" if key == "sangvis_spots" and actor not in row else actor
            tid = _develop_number(row, field_name, default=0)
            if tid is None or (tid and not battle._defense_members(player, actor, tid)):
                return False
            deployed = deployed or bool(tid)
    return deployed


def _simulation_step(*, opening=False):
    """在 _contact_stage 锁内，复用接战的暂存、L1 替换与中断恢复。"""
    def decorate(fn):
        @wraps(fn)
        def checked(uid, req):
            active = _mi_int(_BATTLE, "mission_id")
            requested = _mi_int(req, "mission_id")
            mid = requested if opening else active
            if not _simulation_mid(mid):
                if not opening and _simulation_mid(requested) and (
                        active or not _cached_mission_result(requested, uid)):
                    return _CONTACT_ERROR
                return fn(uid, req)
            from .defense import _simulation_order, _trial_pay_bp
            player = state.load()
            if str(state.ui(player).get("id")) != str(uid):
                return _CONTACT_ERROR
            if opening:
                if (_develop_number(req, "mission_id") != mid
                        or _develop_number(req.get("daily_param") or {}, "spot_id", default=0) != 0):
                    return _CONTACT_ERROR
                digest = field.digest(req)
                if active == mid:
                    previous = _BATTLE.get("simulation_start") or {}
                    run = _simulation_run(player)
                    if run and not run.get("payload") and previous.get("digest") == digest:
                        return deepcopy(previous["reply"])
                    return _CONTACT_ERROR
                order = _simulation_order(mid)
                if not order:
                    return _develop_reject("模拟作战配置无效。")
                if _trial_pay_bp(player, order[0]) is None:
                    return _develop_reject("模拟作战动能不足。")
                if not _simulation_deployed(mid, req, player):
                    return _develop_reject("模拟作战部署无效。")
            else:
                run = _simulation_run(player)
                if (not run or _develop_number(req, "mission_id", default=mid) not in (0, mid)
                        or any(str(req[k]) != str(_BATTLE.get(k)) for k in ("seed", "battle_started_ns") if k in req)):
                    return _CONTACT_ERROR
                if run.get("payload"):
                    # L1 已提交但战场仍是旧快照，先恢复最终回执，不能再打一局。
                    _remember_mission_result(mid, run["kind"], deepcopy(run["payload"]))
                    _finish_battle(mid, cleared=True)
                    return fn(uid, req)
            before, last = deepcopy(_BATTLE), deepcopy(_LAST_MISSION_RESULT)
            committed = False
            try:
                reply = fn(uid, req, simulation=player)
                if "__raw_text__" in reply:
                    return reply
                if opening:
                    if not reply.get("result") or not _BATTLE.get("started") or not _BATTLE.get("spot_id"):
                        return _develop_reject("模拟作战部署无效。")
                    player.setdefault("_achievement_meta", {})["simulation"] = {"phase": _simulation_phase()}
                    _BATTLE["simulation_start"] = dict(digest=digest, reply=deepcopy(reply))
                origin = before if before.get("uid") else None
                battle._commit_contact(player, kind="combat", origin=origin)
                committed = True
                return reply
            except _NoAction as rejected:
                return rejected.args[0]
            except (OSError, ValueError):
                return _develop_reject("模拟作战保存失败，请重试。")
            finally:
                if not committed:
                    _BATTLE.clear()
                    _BATTLE.update(before)
                    _LAST_MISSION_RESULT.clear()
                    _LAST_MISSION_RESULT.update(last)
        return checked
    return decorate


@handler("Mission/startMission")
@_contact_stage("start")
@event_routes.serialized
@_zlsr_start
@_simulation_step(opening=True)
def mission_start(uid, req, *, simulation=None):
    """出击。实机真包（2026-10-03 实抓）：

      {"mission_id":151,"spots":[{"spot_id":97253,"team_id":1}],
       "squad_spots":[],"sangvis_spots":[],"vehicle_spots":[],
       "ally_spots":[],"mission_ally_spots":[],"ally_id":<ts>}

    响应键来自 StartMissionHandle(0x209b32c) 反汇编 + 运行时字面量解析：
    building_info / squad_info / vehicle_info / night_spots / spot_id / seed /
    spot_act_info / new_spot_change / enemy_instance_info / ally_instance_info /
    daily_info。spot_act_info 条目字段（SpotAction::UpdateInfo(0x337b5e0) 实证）：
    spot_id / team_id / sangvis_team_id / vehicle_with_user_id / enemy_team_id /
    enemy_instance_id / belong / supply_count / fix_count / hostage_* / seed /
    ally_instance_ids / squad_instance_ids。
    白天图（special_type==0）的 spot_act_info 现在是**全图每个点位一行**
    （见 _spot_act_rows：我方梯队/机甲覆盖到对应点位，敌行内嵌 enemy_team_id），
    客户端 CheckStartMissionEnemyData 据此建敌队、DeploymentSpotController 据此
    建每个点位的 SpotAction；夜战仍走 night_spots/night_enemy（_enemy_spot_rows）。
    """
    # 在任何部署、补给或战斗缓存写入之前检查 5016 前置钥匙。
    mid = _mi_int(req, "mission_id")
    if _chapter_mission(mid):
        import event_control
        with event_control._lock:
            mission = _mission_row(mid)
            d = state.load()
            owned = next((r for r in d.get("mission_with_user_info") or []
                          if _mi_int(r, "mission_id") == mid), None)
            if (not _uint(req["mission_id"], positive=True) or str(state.ui(d).get("id")) != str(uid)
                    or _closed(owned) or _event_closed(mid)
                    or (mission.get("open_mission_keys") and mid not in _event_progress(d)[1])):
                return {"__raw_text__": "error:202|该关卡尚未开放。"}
            if _mi_int(mission, "special_type") == 9:
                try:
                    return _chapter_story(uid, req, mid, mission, d)
                except (OSError, ValueError):
                    return {"__raw_text__": "error:202|剧情结算失败，请重试。"}
    # 证据日志按局切分（H2/H4/H5 全域扫描不能被上一局历史污染）。
    deployed = req.get("spots") or []
    vehicle_spots = req.get("vehicle_spots") or []
    sangvis_spots = req.get("sangvis_spots") or []
    squad_spots = req.get("squad_spots") or []
    first = next(iter(deployed or vehicle_spots or sangvis_spots or squad_spots), {})
    spot_id = int(first.get("spot_id") or 0)
    mid = int(req.get("mission_id") or 0)
    if _event_closed(mid):
        return {"__raw_text__": "error:202|活动尚未开启。"}
    if mid in breakout.ENTRIES:
        return {"__raw_text__": "error:202|请从突围入口开始作战。"}
    mission = _mission_row(mid) or {}
    snapshot = None
    if _mi_int(mission, "campaign") < 0 and mid in _event_graph()[0]:
        snapshot = state.load()
        owned = next((r for r in snapshot.get("mission_with_user_info") or []
                      if isinstance(r, dict) and _mi_int(r, "mission_id") == mid), None)
        if _special_locked(mid, owned):
            return {"__raw_text__": "error:202|前置关卡尚未完成。"}
        if (_closed(owned) or (mission.get("open_mission_items") and not _available(owned))
                or not event_routes.can_start(snapshot, mid, owned)):
            return {"__raw_text__": "error:202|该关卡尚未开放。"}
    # team_id→spot_id 记进 _BATTLE["team_spots"]（teamMove/battleFinish/
    # 结算按 person_id 精确定位，避免同点多队时误删）。
    teams = []
    team_spots = {}
    for sp in deployed:
        sid = int(sp.get("spot_id") or 0)
        tid = int(sp.get("team_id") or 0)
        if sid and tid:
            teams.append((tid, sid))
            team_spots[str(tid)] = sid
        elif sid:
            # 无 team_id 的落位行仍要建（机甲/友军部署由对应行承载）
            teams.append((0, sid))
    vehicles = []
    for vp in vehicle_spots:
        sid = int(vp.get("spot_id") or 0)
        vid = int(vp.get("vehicle_with_user_id") or 0)
        if sid and vid:
            vehicles.append((vid, sid))
    # 友军（mission_ally_spots / ally_spots）：实测 mission 11482 =
    # [{"spot_id":68797,"ally_team_id":6000035,"mission_myside_data":{...}}]。
    # ally_team_id 是 5061 StcAlly_team 的配置 id；ally_instance_id 取 spot_id。
    # 两种键都接受（计划 3.2）：客户端不同入口分别填 ally_spots /
    # mission_ally_spots，漏掉任一个都会在部署后没有友军。
    mission_ally_spots = list(req.get("mission_ally_spots") or [])
    mission_ally_spots += list(req.get("ally_spots") or [])
    # 5002 静态友军（ally_team_id）：请求没带时由服务端补齐，否则客户端按
    # 本地表建 AllyTeam 时拿不到实例数据 → CreateTeam NRE / 部署卡死
    # （见 _static_ally_spots 的 crashlog 证据）。
    mission_ally_spots += _static_ally_spots(mid, mission_ally_spots)
    # 支援梯队落位（真包键 ally_spots / mission_ally_spots）：
    # 本图 5002 静态友军与 5061 预设友军不受限；其余 = 好友支援队。
    # 0 = 该关不开放（默认也拦）；1/2/3 的数量上限语义未证实（契约 §8.2），
    # 默认不截断，仅 GF_SUPPORT_LIMIT_STRICT=1 时按 limit 硬截断
    # （见 _split_support_spots / SUPPORT_LIMIT_STRICT 注释）。
    support_limit = _mission_support_available(mid)
    mission_ally_spots, dropped_support, support_ids = _split_support_spots(
        mid, mission_ally_spots, support_limit)
    # **先过滤支援、再补 5002 静态友军**（评审修复）：_static_ally_spots
    # 用请求行里的 spot_id 去重；被限流丢弃的支援行不能把同点位的静态友军
    # 压掉，否则该点位最终没有任何 AllyTeam。
    mission_ally_spots += _static_ally_spots(mid, mission_ally_spots)
    if mid == 10081:
        mission_ally_spots = [a for a in mission_ally_spots if _mi_int(a, "spot_id") != 6157]
    # 同一个索引校验首发、活动遭遇和 NPC，再扣灰域票、轮换日志或改上一局。
    index = battle._boss_index()
    plan = event_routes.spawn_plan(mid, teams)
    for team in {s[4] for s in _map_spots(mid) if s[4]} | set(plan.values()):
        battle._initial_boss_hp(team, index=index)
    ally_state, ally_instances = _build_ally_state(mission_ally_spots, index=index)
    _rotate_battle_evidence_logs()
    # ---- 灰域探查（Daily）分支：daily_param 存在才进入 ----
    # 客户端 RequestStartMission 在 isDailyExploreMission 时追加
    # {"spot_id": 灰域点, "ticket_type": 1|2}（DAILY_CONTRACT §3.1）。
    # 每次出击先清掉上一场的灰域战斗标记（普通关卡不受影响）。
    _BATTLE["daily_spot_id"] = 0
    _BATTLE["daily_mission_id"] = 0
    _BATTLE["daily_state_type"] = 0
    _BATTLE["daily_cycle"] = 0
    daily_charge = None
    daily_param = req.get("daily_param")
    if isinstance(daily_param, dict) and daily_data.enabled():
        daily_spot = _daily_int(daily_param, "spot_id", 0)
        ticket_type = _daily_int(daily_param, "ticket_type", 0)
        if daily_spot:
            daily_charge = daily_data.start_battle(
                daily_spot, mid, ticket_type=ticket_type,
                vehicle_count=len(vehicle_spots), now=state.now())
            if not daily_charge.get("ok"):
                print("[daily] startMission reject spot=%s mid=%s: %s"
                      % (daily_spot, mid, daily_charge.get("reason")),
                      flush=True)
                return {"result": False,
                        "error": daily_charge.get("reason") or "灰域校验失败",
                        "mission_id": mid, "spot_id": spot_id,
                        "daily_info": {"ticket_info": {
                            "item_list": {},
                            "rs": {"mp": 0, "ammo": 0, "mre": 0, "part": 0}},
                            "fight_environment_skill_info": []}}
            _BATTLE["daily_spot_id"] = daily_spot
            _BATTLE["daily_mission_id"] = mid
            _BATTLE["daily_state_type"] = int(
                daily_charge.get("state_type") or 1)
            _BATTLE["daily_cycle"] = int(daily_charge.get("cycle") or 0)
            print("[daily] startMission spot=%s mid=%s mode=%s replay=%s"
                  % (daily_spot, mid, daily_charge.get("mode"),
                     daily_charge.get("replay")), flush=True)

    _BATTLE["support_limit"] = support_limit
    _BATTLE["support_team_ids"] = sorted(support_ids)
    _BATTLE["support_result"] = {
        "limit": support_limit,
        # 1/2/3 的数量上限语义未证实：默认 strict=False 时只拦 0，
        # strict=True 才按 limit 截断（GF_SUPPORT_LIMIT_STRICT=1）。
        "strict": SUPPORT_LIMIT_STRICT,
        "accepted": sorted(support_ids),
        "dropped": sorted({_fi_int(a.get("ally_team_id"), 0)
                           for a in dropped_support
                           if _fi_int(a.get("ally_team_id"), 0)}),
        # ok/reason 给客户端/工具一个明确信号，不再“静默继续”。
        "ok": not dropped_support,
        "reason": ("" if not dropped_support
                   else ("support_disabled" if support_limit <= 0
                         else "support_limit")),
    }
    # 空编队（格纳库装甲靶场 11480-11487 等只带 mission_ally 机甲的关卡）：
    # 请求 spots 为空时**绝不能**回一行 spot_id=0。客户端
    # RequestStartMissionHandle(0x209b32c) 的 spot_act_info 分支逐行拿 spot_id
    # 去点位字典查表，查不到就打印
    # `spotaction未找到spot点清检查最新表或者清楚战斗缓存0` 然后 NRE，
    # 部署界面直接失效（按钮永远「点击指挥部进行部署」）。
    # 2026-10-17 实机 crashlog 实证（mission 11482）。
    # 随机种子：每局新取（随机地格结果由服务端按 seed 派生，客户端只做表现）。
    # 必须在下方的 spot_act_info 行构造之前赋值，行内 seed 与随机事件同源。
    _BATTLE["seed"] = secrets.randbelow(2 ** 31 - 1) or 1
    # A2.1/A2.2：构造本局初始行前必须让上一局（可能同 mid）的运行时账本
    # 失效，否则夜战分支的 _enemy_spot_rows(mid) 会把上一局移动后的位置当
    # 新局初始行（此时 mission_id/spot_act_info 尚未写入新值）。
    _BATTLE["mission_id"] = 0
    _BATTLE["spot_act_info"] = []
    _BATTLE["enemy_turn_moves"] = {}
    _BATTLE["enemy_patrol_goals"] = {}
    _BATTLE["enemy_patrol_progress"] = {}
    _BATTLE.pop("npc_patrol", None)
    _BATTLE["guard_home"] = {}
    _BATTLE["enemy_turn_cache"] = None
    for key in ("enemy_contact", "enemy_contacts", "enemy_receipt", "enemy_receipts",
                "combat_receipts", "range_pending", "range_receipt",
                "contact_tx", "field_state", "move_steps", "transfers"):
        _BATTLE.pop(key, None)
    if str(uid) != str(_BATTLE.get("uid")):
        _BATTLE.pop("enemy_seen", None)
    _BATTLE["battle_started_ns"] = time.time_ns()
    _BATTLE["encounter_teams"] = {}
    _BATTLE["defeated_encounters"] = {}
    _BATTLE.pop("terminal_defeat", None)
    stype = _mission_special_type(mid)
    day = stype == 0
    if stype == 9:
        # special_type=9 剧情点：**不复用夜战空模板**。
        # 5002 对全部 822 个 special_type=9 任务都是 0 个 spot；客户端
        # RequestStartMissionHandle(0x209b32c) 对 specialType 既非 0 也非 1
        # 的分支（0x209be74）走 spot_teleport_result / spot_trans /
        # ally1_add / spot_trans_buiding，**不建** spot_act_info/night_spots。
        # 这里给空点位表，避免把剧情点当成夜战图下 night_spots/night_enemy。
        rows = []
    elif day:
        # 白天路径：全图点位 + 部署行覆盖（CBT-07）。夜战保持旧的
        # _enemy_spot_rows（夜战由 night_spots/night_enemy 建 SpotAction，
        # 本批不动夜战路径）。
        rows = _spot_act_rows(mid, teams=teams, vehicles=vehicles, index=index)
    else:
        rows = []
        for tid, sid in teams:
            rows.append({"spot_id": sid, "team_id": tid, "sangvis_team_id": 0,
                         "vehicle_with_user_id": 0, "enemy_team_id": 0,
                         "enemy_instance_id": 0, "boss_hp": 0,
                         "enemy_hp_percent": 0.0, "enemy_ai": 0,
                         "enemy_ai_para": "",
                         **_spot_hostage_fields(mid, sid),
                         "supply_count": 0, "fix_count": 0,
                         "if_random": _spot_if_random(mid, sid),
                         # belong 必填：SpotAction::UpdateInfo(0x337b5e0) 会
                         # jsonData['belong'].ToEnum<Belong>() 写回点位归属；缺键时
                         # get_Int 得 0，而 0 在 DeploymentSpotController::UpdateColor
                         # (0x2861524) 的跳转表里 = get_thirdMissionControllerInfo()
                         # ⇒ 我方梯队所在格被画成第三方势力的黄色（2026-10-17 实机）。
                         # 1=friendly（玩家蓝）、2=enemy（红）、3=neutral（白）。
                         "belong": 1,
                         "ally_instance_ids": [], "squad_instance_ids": []})
        for vid, sid in vehicles:
            rows.append({"spot_id": sid, "team_id": 0, "sangvis_team_id": 0,
                         "vehicle_with_user_id": vid, "enemy_team_id": 0,
                         "enemy_instance_id": 0, "boss_hp": 0,
                         "enemy_hp_percent": 0.0, "enemy_ai": 0,
                         "enemy_ai_para": "",
                         **_spot_hostage_fields(mid, sid),
                         "supply_count": 0, "fix_count": 0,
                         "if_random": _spot_if_random(mid, sid),
                         "belong": 1,
                         "ally_instance_ids": [], "squad_instance_ids": []})
        # 敌方单位：地图点位表里带 enemy_team_id 的点位各起一行（见 _enemy_spot_rows）。
        # 客户端 CheckStartMissionEnemyData 从**行内**建 EnemyTeam 并挂到点位上。
        rows += _enemy_spot_rows(mid, index=index)
        # 夜战计划模式也要求每个点位有 spot_act_info 行（不能只靠 night_spots）；
        # 补齐空行，敌队行已在上一步生成，不会重复。
        _fill_missing_spot_rows(rows, mid)
    # 友军行：把 ally_instance_ids 写进对应点位（缺行补一行），
    # 计划模式/InitTeamSpots 依赖这个列表才建得出友军 SpotAction。
    # 必须先写入 _BATTLE（_attach_ally_spot_rows 从那里读本次友军列表）。
    event_routes.spawn(mid, rows, teams, index=index, plan=plan)
    _BATTLE["mission_ally_spots"] = ally_state
    _BATTLE["ally_instances"] = ally_instances
    _attach_ally_spot_rows(rows, mid)
    # 铁血队 / 机甲小队落位：以前请求里的这两个数组被整段丢弃，行上永远没有
    # sangvis_team_id / squad_instance_ids，占领判定与计划模式都看不到它们。
    _attach_squad_sangvis_rows(rows, sangvis_spots, squad_spots, mid)
    _BATTLE["sangvis_spots"] = sangvis_spots
    _BATTLE["vehicle_spots"] = deepcopy(vehicle_spots)
    _BATTLE["squad_spots"] = squad_spots
    _BATTLE["mission_id"] = mid
    # 部署补给（官服口径）：部署梯队枪 ammo/mre 归位到 5/10（见
    # _supply_deployed_teams docstring——这是 C2 战斗死锁的放大器修复，任何
    # 关卡任何梯队通用）。必须在 _persist_battle() 之前：mutate 落 L1；
    # startMission 响应不含 gun_with_user_info（官方键集），客户端本地显示
    # 另行同步（第 11 轮定案：下发与显示零耦合）。
    supplied_guns = _supply_deployed_teams([tid for tid, _sid in teams if tid], draft=simulation)
    # 结算结果缓存按 uid 校验（多账号共用进程时避免把 A 的结果回放给 B）。
    _BATTLE["uid"] = str(uid or "")
    _BATTLE["spot_id"] = spot_id
    _BATTLE["team_spots"] = team_spots
    _BATTLE["spot_act_info"] = rows
    _BATTLE["guard_home"] = {
        str(r["enemy_instance_id"]): int(r["spot_id"]) for r in rows
        if r.get("enemy_ai") in (102, 202) and r.get("enemy_team_id")
        and r.get("enemy_instance_id")
    }
    _BATTLE["ally_instances"] = ally_instances
    # 续战移动轨迹（target_moved_step 的数据源），每场新战斗复位。
    _BATTLE["move_log"] = []
    _BATTLE.pop("roast", None)
    # 新战斗 = 回合 1、归属表按本图静态表重建、AP = 上限（账本口径见上方注释）
    _BATTLE["belong"] = None
    _BATTLE["turn"] = 1
    _BATTLE["ap"] = _battle_ap_max()
    # 结算账本复位（每场新战斗）
    _BATTLE.update({
        "withdrawn_team_ids": [], "lost_team_ids": [], "hostages": [],
        # borrowed_friend_teams：本局已经计入「本日已使用支援次数」的好友队
        # （mission_id:friend_team_id），防止客户端重发增援请求重复计数。
        "borrowed_friend_teams": [],
        # hostage_reported：是否收到过 Mission/saveHostage 上报。未上报前
        # 1404 返回 None（未知），不能按「人质 0 个」判负（12-3 胜利判负）。
        "hostage_reported": False,
        "enemy_kills": 0, "killed_enemy_teams": [], "captured_spots": [],
        "ach_killed_enemy_iids": [], "squad_daily_kills": 0,
        # 未下发的占领变化：新一局必须从空开始（见 _settle_spot_capture）。
        "pending_spot_change": [],
        # 规格 A2：敌方回合移动 from/to 映射（仅本回合敌回合响应判读用）。
        "enemy_turn_moves": {},
        # 101/201 巡逻待追 waypoint / 路线进度账本（新一局从空开始，2026-12-21 复核修复）。
        "enemy_patrol_goals": {},
        "enemy_patrol_progress": {},
        # 规格 C：endTurn 已结算的回合号（迟到 teamMove 兜底用，新局清零）。
        "turn_ended": 0,
        # 友军 101/103 走过的点（只用于归属/日志，不参与 win_spot 判定）。
        "ally_captured_spots": [],
        # 初始就站在 win_spot 上的关卡不能靠 startTurn 直接判胜。
        "win_spot_start_occupied": bool(
            _mi_int_first(_mission_row(mid) or {}, "win_spot_id")
            and any(int(r.get("spot_id") or 0)
                    == _mi_int_first(_mission_row(mid) or {}, "win_spot_id")
                    and int(r.get("team_id") or 0) for r in rows)),
        "win_spot_left": False,
        "gundie_num": 0,
        "mysquad_die_num": 0,
        "sangvisdie_num": 0, "battle_gun_ids": [], "type5_score": 0,
        # started/had_teams：空编队关卡（只带 mission_ally 机甲）不能因为
        # 「spot_act_info 没有 team 行」被误判成全队阵亡；只要本场有友军
        # （mission_ally_spots 非空）也算已开战，否则 _mission_result 永远
        # 返回 None，11482 这类 1402/1303 可判定关卡赢不了。
        "started": bool(teams or vehicles or ally_state or (simulation is not None and sangvis_spots)),
        "had_teams": any(tid for tid, _sid in teams),
        "result_sent": False, "win_settled": False, "req_win_type_ids": [],
        # 夜战视野（照明技能记录）/ 妖精技能冷却（mission_skill_config_id → 回合）
        "night_vision_spots": [], "fairy_cd": {},
        # 随机地格资源事件的幂等键（mission:spot:team），每场新战斗复位。
        "random_events_done": {},
    })
    event_routes.begin(mid, snapshot)
    zlsr_event.begin(mid)
    _BATTLE.pop("reset_empty", None)
    if mid in zlsr_event.MISSIONS:
        _BATTLE.setdefault("zlsr", {})["epoch"] = ((snapshot or {}).get("gf_zlsr") or {}).get("epoch", 0)
    minigame_t2.begin(mid)
    rogue_card.begin(mid, snapshot)
    # 部署时即记录参战枪（第 4 轮，验收线索②）：battle_gun_ids 账本此前只在
    # battleFinish（guns[] 上报）时写入（battle_settle.py battleFinish 分支），
    # 夜战/无 battleFinish 场景（直接 abort、超时撤退）abortMission 响应顶层
    # guns 键会缺输入（Gun::set_life 链空转）。部署梯队的枪 id 从 L1 按
    # team_id 反查（与部署补给同源）；battleFinish 的 merge 逻辑不受影响。
    # 必须放在上方账本复位块之后，否则会被 "battle_gun_ids": [] 覆盖。
    _deploy_gun_ids = []
    _deploy_team_want = {str(t) for t, _s in teams if t}
    if _deploy_team_want:
        for _g in (state.load().get("gun_with_user_info") or []):
            if str(_g.get("team_id") or "0") in _deploy_team_want:
                try:
                    _deploy_gun_ids.append(int(_g.get("id")))
                except (TypeError, ValueError):
                    continue
        _BATTLE["battle_gun_ids"] = sorted(set(_deploy_gun_ids))
    # 仅保留旧战局识别字段。新局回执与扣费、判胜分别在同一份 L1 草稿提交。
    _BATTLE.pop("simulation_start", None)
    _BATTLE["simulation_rewarded"] = False
    _BATTLE["simulation_reward_mid"] = (
        mid if SIMULATION_MISSION_MIN <= mid <= SIMULATION_MISSION_MAX else 0)
    _LAST_MISSION_RESULT.update({"uid": str(uid or ""), "mission_id": 0,
                                 "kind": "", "payload": None})
    # 上一场的结果快照随战斗态一起落盘（见 _save_battle_state），
    # 服务端重启后 abortMission 仍能回放，不会退化成 lose。
    _BATTLE["last_result"] = None
    field.current(mid)
    if simulation is not None:
        simulation["mission_act_info"] = None
    _persist_battle(draft=simulation)
    # building_info：MissionAction::ReadBuildingAction(0x2965DDC) 的输入。
    # 客户端 `RequestStartMissionHandle` 在 0x209b760 `Contains('building_info')`
    # → 0x209b7d8 调 ReadBuildingAction；值对象交给 BuildingAction::SetData
    # (0x2901F90) 读 building_id/spot/belong/defender 四个 int。
    # 数据 = 官方 5002.building_id + 5015（tools/gen_mission_buildings.py
    # 预生成到 server/data/map_buildings.json）；building_id 全部能在 5015
    # 找到，避免 `未找到BuildInfo0` → NRE（2026-10-03 实证）。
    # GF_BUILDING_INFO=0 可一键关闭；无建筑行的图（如 13-1 mission 151）
    # 返回 {}，行为与旧版一致。
    buildings = _mission_buildings(mid)
    # 客户端对这两个键的解析方式不同（2026-10-28 两次实机 logcat 定案）：
    #   building_info      按**字典**消费（IsObject/indexer）；
    #   spot_trans_buiding 走 `JsonMapper.ToObject(value.ToString())`。
    # 所以 spot_trans_buiding **必须永远是 JSON 字符串**：传对象时
    # ToString() 得到类型名 "JsonData" → `JsonException: Invalid character
    # 'J' in input string`（灰域 16:31:26，零态潮汐活动关 13:33:42 同一栈
    # MissionAction.ReadBuildingAction ← DeploymentController.
    # RequestStartMissionHandle）；反过来把 building_info 也改成字符串会报
    # "Instance of JsonData is not a dictionary"（16:46:28）。
    # 此前只有 daily_charge 分支发字符串，活动关（specialType 非 0/1 的
    # 分支）仍发对象 → 活动图「开始作战」必炸、部署 UI 全暗。现在统一发字符串，
    # 白天/夜战分支不读该键，无副作用。
    buildings_kv = json.dumps(buildings, ensure_ascii=False)
    # 诊断日志（一次性取证用，2026-11-22）：战斗死锁排查需要知道 startMission
    # 实际下发的敌队行（enemy_ai/enemy_hp_percent/enemy_instance_id）与部署
    # 梯队枪的弹药状态。只打关键行，不打全量。
    try:
        _diag_enemy = [{"spot_id": r.get("spot_id"),
                        "enemy_team_id": r.get("enemy_team_id"),
                        "enemy_instance_id": r.get("enemy_instance_id"),
                        "enemy_hp_percent": r.get("enemy_hp_percent"),
                        "enemy_ai": r.get("enemy_ai"),
                        "belong": r.get("belong")}
                       for r in rows if int(r.get("enemy_team_id") or 0)]
        _diag_teams = [{"team_id": t, "spot_id": s} for t, s in teams]
        _diag_guns = []
        if supplied_guns:
            _diag_guns = [{"id": g.get("id"), "gun_id": g.get("gun_id"),
                           "team_id": g.get("team_id"),
                           "ammo": g.get("ammo"), "mre": g.get("mre")}
                          for g in supplied_guns]
        print("[battle] startMission diag mid=%s stype=%s teams=%s enemy_rows=%s supplied=%s"
              % (mid, stype, json.dumps(_diag_teams),
                 json.dumps(_diag_enemy), json.dumps(_diag_guns)),
              flush=True)
    except Exception as _e:  # 诊断日志绝不能打断业务
        print("[battle] startMission diag error: %s" % _e, flush=True)
    # T0 可观测性：进关一行（endpoint 固定 Mission/startMission，spots=本图
    # 实际下发的点位行；不改变响应内容）。
    _battle_settle_log("start", mid, "Mission/startMission",
                       [r.get("spot_id") for r in rows], "-")
    # night_spots：**special_type==1 任务的唯一 SpotAction 来源**（见 _night_spots）。
    # 夜战（specialType==1）即使没有己方梯队也必须给全图点位；白天图客户端忽略；
    # special_type=9 剧情点**绝不能**套夜战模板（否则就是空夜战图）。
    night = _night_spots(mid, spot_id) if stype == 1 else []
    # spot_trans_buiding（原文如此，游戏自己的拼写）：客户端
    # RequestStartMissionHandle 的 specialType 既非 0/1 分支（0x297a418 尾部）
    # 再调 MissionAction::ReadBuildingAction(..., bool=1)，形状与 building_info
    # 相同（外层键=实例 id，值含 building_id/spot/belong/defender）。
    # 对 9 类剧情图/传送图一并下发；白天/夜战路径不读它，多余键无副作用。
    _career_deployed(mid, rows, start=True, draft=simulation)
    return {
        "mission_id": mid,
        "spot_id": spot_id,
        "seed": _battle_seed(),
        # ap：行动点数。RequestStartMissionHandle(0x209b32c) 里就是
        # `MissionAction.ap = json['ap'].ToInt()`（0x209dd98 处字面量 'ap'，
        # 落在 MissionAction+0x3c；回合号 turn 是硬编码 1，落在 +0x38）。
        # 不给 ⇒ 行动点数恒 00，妖精/设施技能都放不出来。
        "ap": _BATTLE["ap"],
        "building_info": buildings,
        **field.wire(mid),
        "spot_trans_buiding": buildings_kv,
        "squad_info": [],
        "vehicle_info": [],
        "night_spots": night,
        # night_enemy：夜战（specialType==1）的敌队来源，客户端 AnalysisNightEnemy
        # 按 from_spot_id 建队并 CreateTeam（见 _night_enemy_rows）。
        # 9 类剧情图/白天图一律空数组，避免残留上一场夜战敌队。
        "night_enemy": _night_enemy_rows(mid) if stype == 1 else [],
        "night_ally": minigame_t2.night_ally(mid),
        # fairy_effect：MissionAction 解析字面量；缺键会留下上一场妖精效果。
        "fairy_effect": [],
        "spot_act_info": _guard_wire_rows(rows),
        
        # 敌/友实例列表：计划模式 CanShowEnemyUI/CanShowSpecialSpotEffect 依赖
        # SpotAction.enemyInstanceId/recordenemyTeamInfo；这里与 spot_act_info 同源。
        "enemy_instance_info": _enemy_instance_map(mid),
        "ally_instance_info": _ally_instance_rows(),
        # 灰域：daily_info 只在灰域战斗下发（ticket_info + 环境技能）。
        # daily_status/daily_pt_item 让 GameData::ReadUserInfo 在
        # Mission/startMission 响应里同步灰域点数/状态（DAILY_CONTRACT §7.1）。
        "daily_info": _daily_info(daily_charge),
        **(_daily_sync_keys() if daily_charge else {}),
        # type5_score：可选键（客户端 Contains 保护）。RequestStartMissionHandle
        # 不读它，但 MissionAction 构造后地图 UI（DeploymentController.Start →
        # get_ShowScore 链）需要积分显示有一个初始值锚点；mission_start 时刚
        # 复位为 0（_BATTLE["type5_score"]=0，见上方账本复位块）。
        "type5_score": _BATTLE.get("type5_score") or 0,
        # support_info：支援限流的显式结果（accepted/dropped）。客户端 C# 契约
        # 不读它，但可以据此提示“支援队被禁用/超限”，而不是静默丢行。
        # result/error 是顶层通用信号：只要有支援行被丢弃就明确失败，避免
        # 客户端带着已选支援队进图却拿不到对应梯队（评审修复）。
        "support_info": dict(_BATTLE.get("support_result") or {}),
        # 2026-11-22 第 2 轮：gun_with_user_info 下发已回滚——官方
        # StartMissionHandle(0x209b32c) 响应键集不含该键，客户端梯队弹药显示
        # 走本地存档轨迹（与响应无关），第 1 轮全量 361 行下发无消费证据且有
        # 叠加嫌疑（C1 验收 16=8+8）。部署补给只落 L1（_supply_deployed_teams），
        # 客户端战斗/显示自洽性由客户端本地维护（详见 _supply_deployed_teams
        # docstring 的取证定案）。
        "result": not bool(dropped_support),
        "error": ("" if not dropped_support
                  else ("support_disabled" if support_limit <= 0
                        else "support_limit")),
    }


@handler("Mission/startTurn")
@_chapter_action
@_zlsr_replay
@_normalize_simulation_replay
@_contact_stage("next")
@_simulation_step()
def mission_start_turn(uid, req, *, simulation=None):
    """我方回合开始（实抓 2026-10-03：空 body，只带 signcode）。
    响应键来自 RequestStartTurnHandle(0x20c63c0)：spot_act_info /
    new_spot_change / ally_duration_end_turn / type5_score。
    另有 'ap'：0x20c6de4 处 `if (json.Contains('ap')) MissionAction.ap = json['ap'].ToInt()`，
    每回合都要重发，否则第二回合起行动点数会被写回 0。

    账本：新回合 = 回合号 +1、AP 重置为上限 = 己方机场 + 指挥部 + 梯队
    （口径见上方 BATTLE_AP_SPOT_TYPES 注释；本回合内的占领下回合才计入）。"""
    turn = _battle_turn() + int(not minigame_t2.waiting())
    extra = event_routes.turn_enemies(_BATTLE.get("mission_id"), turn)
    index = battle._boss_index() if extra else None
    for team in extra.values():
        battle._initial_boss_hp(team, index=index)
    _BATTLE["turn"] = turn
    _BATTLE["ap"] = _battle_ap_max()
    # 新回合开始：上一轮的 endTurn 标记作废（迟到 teamMove 只可能发生在
    # 同一 turn 的 endTurn 之后；跨回合的移动等本回合 endTurn 再结算）。
    _BATTLE["turn_ended"] = 0
    # 2026-12-14 规格 C 节：梯队占领的**唯一**结算点是 Mission/endTurn
    # （_settle_spot_capture）。startTurn 不再重复结算占领，只 flush
    # endTurn 攒下的 pending（见下方 `pend` 块）并做合围。
    # 白天 endTurn 的 change_belong1 走梯队占领队列，startTurn 的
    # change_belong 走合围队列。这里再结算会混淆两次演出的时机。
    # 迟到 teamMove（endTurn 之后才补报的移动）由 mission_team_move 的
    # late-move 兜底落到 belong/pending；本函数只消费，不再改写归属。
    mid = int(_BATTLE.get("mission_id") or 0)
    # 回合开始合围结算（GFL 规则「合围=回合开始全邻易手（敌优先）」）；
    # 我方合围可夺取敌方据点（2→1 包围占领）。易手结果随 change_belong
    # 下发（RequestStartTurnHandle 0x20c6c34 → AnalysisDaySpot），
    # 我方占领另写 captured_spots 供判胜。
    _enemy_hit, _friendly_hit = _settle_surround(mid, "Mission/startTurn")
    # 对账 battleFinish 的 pending_surround 快照（只读）：快照是 battleFinish
    # 时点的投影，玩家之后可能移动；仅当与本次真正结算不同才打诊断，可信
    # 结论以 _settle_surround 为准。
    _pending_surround = _BATTLE.pop("pending_surround", None)
    _actual_surround = sorted(set(_enemy_hit) | set(_friendly_hit))
    if _pending_surround is not None and set(_pending_surround) != set(_actual_surround):
        print("[battle] pending surround snapshot changed by moves mid=%s "
              "snapshot=%s actual=%s"
              % (mid, _pending_surround, _actual_surround), flush=True)
    if _friendly_hit:
        _cap3 = _BATTLE.setdefault("captured_spots", [])
        for _sid3 in _friendly_hit:
            if _sid3 not in _cap3:
                _cap3.append(_sid3)
    # 积分关每回合重算 type5_score（RequestStartTurnHandle 是
    # CheckEndlessScore 的消费端之一，客户端按分数刷新积分 UI）。
    event_routes.start_turn(mid, index=index)
    minigame_t2.switch_side(mid)
    t5 = _refresh_type5_score(mid)
    # 下发 pending：endTurn 的梯队占领已用 change_belong1 当场下发，**不进**
    # pending（见 mission_end_turn 的 queue_pending=False）；这里只 flush
    # 迟到 teamMove（endTurn 之后才补报、其响应客户端不读归属）攒下的点位，
    # 再并入本回合合围的 friendly_hit。`ReadChangeSpot` 是 startTurn 的增量
    # 消费入口，见 _settle_spot_capture 的 queue_pending 注释。下发后清空。
    pend = list(_BATTLE.get("pending_spot_change") or [])
    # 保留已有我方记录。ReadChangeSpot 读起止回合、使用次数等，
    # 不负责按 change_belong 的阵营分派合围演出。
    pend.extend(_friendly_hit)
    _BATTLE["pending_spot_change"] = []
    trial = rogue_card.draft(mid)
    if simulation is not None:
        _persist_battle(draft=simulation)
    elif trial is not None:
        _persist_battle(draft=trial.player)
    elif not _BATTLE.get("enemy_receipt") or "next" in _BATTLE["enemy_receipt"]:
        _persist_battle()
    resp = {"spot_act_info": _guard_wire_rows(_battle_spot_act()),
            "ally_duration_end_turn": [], "type5_score": t5,
            "ap": _BATTLE["ap"]}
    if _BATTLE.get("field_state"):
        resp.update(field.wire(mid))
    _put_spot_change(resp, pend)
    if mid in minigame_t2.ISOMER:
        resp["ally_instance_info"] = _ally_instance_rows()
        resp["enemy_instance_info"] = _enemy_instance_map(mid)
    if mid == 10087 and _battle_turn() == 6:
        resp["enemy_instance_info"] = _enemy_instance_map(mid)
    _cb = {}
    for _sid in pend:
        _cb[str(_sid)] = 1
    for _sid in _enemy_hit:
        _cb[str(_sid)] = 2
    if _cb:
        resp["change_belong"] = _cb
    # ReadChangeSpot 在昼夜分支前处理特殊点位。夜战的归属重画由
    # AnalysisNightSpots（0x20c85c0）读取全量 night_spots，保留所有已占点。
    special_type = _mission_special_type(mid)
    if special_type == 1:
        resp["night_spots"] = _night_spots_state(mid)
    elif special_type == 0 and _enemy_hit:
        # 3.0600_506 白天 AnalysisDaySpot(..., 1, true) 会写入敌方归属，
        # 但演出分支只给我方入队。3060 回调仅重绘本次敌方合围点。
        resp["gf_enemy_surround"] = _enemy_hit
    # 合围夺 HQ 判胜：被合围占下 win_spot（如 1-1 的 HQ 91）时在回合开始
    # 当场判胜，结果随本响应的 mission_win_result 下发。
    _win3, _win_reason = _mission_win_check3(mid)
    if _win3 is True and not _BATTLE.get("win_settled"):
        _BATTLE["win_settled"] = True
        if simulation is None and not _chapter_mission(mid):
            _remember_mission_result(mid, "win", _battle_ctx(mid, _win_reason))
        print("[battle] startTurn 当场判胜 mid=%s reason=%s"
              % (mid, _win_reason), flush=True)
    # 回合推进到 N 即触发 keepTurn/turn_limit 类胜利（14-1 的 13501=1402:2）。
    resp = _attach_mission_result(resp, endpoint="Mission/startTurn", draft=simulation)
    if simulation is not None:
        if _BATTLE.get("last_result"):
            _BATTLE["last_result"]["consumed"] = True
        return resp
    # battleFinish 当场结算后的回放（第 23 轮）：RequestBattleFinishHandle 不调
    # AnalysisMissionResult（battle_research §1.1），判胜/判负块要等下一帧
    # startTurn 才被消费——mid 已清场时从这里补挂（详见 helper docstring）。
    return _replay_pending_result(resp, uid, "startTurn")


def _battle_achievement(d, uid, name, increments):
    """以服务端局标识和真实实例/事件为准。战局文件晚于 L1，重启后不能重复入账。"""
    phase = _enemy_phase()[:2]
    meta = d.setdefault("_achievement_meta", {})
    if (meta.get("battle_events") or {}).get("phase") != phase:
        meta["battle_events"] = {"phase": phase}
    seen = meta["battle_events"].setdefault(name, [])
    fresh = [key for key in increments if key not in seen]
    if not fresh:
        return False
    _achievement_tick(d, name, sum(increments[key] for key in fresh), uid=uid)
    seen.extend(fresh)
    return True


def _commit_battle_action(apply, note, before):
    """提交失败时，不能让内存中已消耗的事件或已清除的敌人挡住重试。"""
    committed = False
    try:
        result = state.mutate(apply, note)
        committed = True
        return result
    finally:
        if not committed and before is not None:
            _BATTLE.clear()
            _BATTLE.update(before)


@handler("Mission/teamMove")
@_zlsr_action
@_contact_stage("player")
def mission_team_move(uid, req):
    """队伍移动。实机真包（2026-10-03 实抓，14-1 夜战，队伍从机场 97253 走到 97255）：

      {"person_type":1,"person_id":1,"from_spot_id":97253,"to_spot_id":97255,"move_type":1}

    请求体由 RequestTeamMove..ctor(0x26413cc) 拼：person_type（1=普通梯队）、
    person_id（梯队号）、from_spot_id（= team.currentSpot.spotAction.spotInfo.id）、
    to_spot_id（= targetSpot.spotAction.spotInfo.id）、move_type。
    **注意**：ctor 会硬读 targetSpot[0x118]（spotAction）→ 目标点位没有 SpotAction
    就是 NRE（这就是之前"点相邻点位没反应"的真根因：night_spots 只发了一个点位）。

    响应：**必须带 `ap`**。`DeploymentController::RequestMoveTeamHandle`(0x20bb104)
    在 0x20bc394 处就是 `MissionAction.ap = json['ap'].ToInt()` —— 缺键时 LitJson 给 0，
    屏幕立刻变「行动点数 00」（2026-10-03 实测踩过）。这里按账本扣
    `BATTLE_MOVE_COST`（= `BaseMoveNeedCostAp`，普通梯队 1）后回剩余值。
    另外顺手把战斗态里的队伍点位改掉（重登/续战用）。"""
    if not isinstance(req, dict) or any(
            type(req[k]) is not int and not (isinstance(req[k], str) and req[k].isdecimal())
            for k in ("from_spot_id", "to_spot_id", "person_id", "person_type", "move_type") if k in req):
        return {"result": False, "error": "队伍或位置无效", "ap": int(_BATTLE.get("ap") or 0)}
    frm = int(req.get("from_spot_id") or 0)
    to = int(req.get("to_spot_id") or 0)
    pid = int(req.get("person_id") or 0)
    ptype = int(req.get("person_type", 1))
    person_key = {1: "team_id", 2: "sangvis_team_id", 8: "sangvis_team_id",
                  3: "vehicle_with_user_id", 10: "vehicle_with_user_id", 7: "squad_instance_id"}.get(ptype)
    mid = int(_BATTLE.get("mission_id") or 0)
    ap = int(_BATTLE.get("ap") or 0)
    # 模拟作战（5016.if_emergency==2）：AP 耗尽也照常执行移动/占领/随机事件，
    # 只把账本 AP 钳到 0；普通关卡保持闸门，并把当前 ap 回给客户端刷新显示。
    sim_mode = _mi_int(_mission_row(mid) or {}, "if_emergency") == 2
    rows = _battle_spot_act()
    swap = int(req.get("move_type") or 1)==2 and person_key=="team_id" and frm!=to
    if swap:
        src = next((r for r in rows if _mi_int(r, "spot_id", 0) == frm
                    and _mi_int(r, "team_id", 0) == pid), None)
        dst = next((r for r in rows if _mi_int(r, "spot_id", 0) == to
                    and _mi_int(r, "team_id", 0)), None)
        other = int((dst or {}).get("team_id") or 0)
        if not pid or not other or not src or int(src.get("team_id") or 0)!=pid or other==pid:
            return {"result": False, "error":"换位目标已变化", "ap":ap}
    move_cost = 0 if swap else BATTLE_MOVE_COST
    if ap < move_cost and not sim_mode:
        return {"result": False, "error": "行动点数不足", "ap": ap}
    from . import battle
    if (not person_key or not frm or not to or not pid
            or (_BATTLE.get("uid") and str(uid) != str(_BATTLE["uid"]))):
        return {"result": False, "error": "队伍或位置无效", "ap": ap}
    if frm != to:
        # 兼容测试对 battle 或 battle_settle 任一模块路由函数的替换。
        routes = battle._map_spot_routes(mid)
        if _map_spot_routes is not _DEFAULT_MAP_SPOT_ROUTES:
            routes = _map_spot_routes(mid)
        allowed = battle._guard_routes(mid, routes, set(routes), field._PERSON[person_key])
        if (to not in allowed.get(frm, ()) or (swap and frm not in allowed.get(to, ()))):
            return {"result": False, "error": "无法到达目标", "ap": ap}
    transfers = []
    before = deepcopy(_BATTLE) if not swap and to and (_spot_if_random(mid, to)
                                                       or field._auto(field.current(mid), to, 1)) else None
    if to:
        # 只移动指定单位；同点其它队伍、守军及地格信息不随行。
        if swap:
            _swap_spot_teams(src, dst)
            _BATTLE.setdefault("team_spots", {})[str(other)] = frm
            if any(_mi_int(r, "spot_id", 0) == frm and _spot_has_enemy_units(r) for r in rows):
                _BATTLE.setdefault("encounter_teams", {})[str(frm)] = other
            moved = True
        elif person_key == "squad_instance_id":
            moved = field._vacant(to) and field.relocate(person_key, pid, frm, to)
        else:
            moved = _move_person_spot(rows, person_key, pid, frm, to)
        if not moved:
            return {"result": False, "error": "梯队位置已变化", "ap": ap}
        if moved and pid and person_key == "team_id":
            _BATTLE.setdefault("team_spots", {})[str(pid)] = to
            contacts = _BATTLE.setdefault("encounter_teams", {})
            if _mi_int(contacts, str(frm), 0) == pid:
                contacts.pop(str(frm), None)
            if any(isinstance(r, dict) and _mi_int(r, "spot_id", 0) == to
                   and _spot_has_enemy_units(r) for r in _battle_spot_act()):
                contacts[str(to)] = pid
            if not swap:
                event_routes.moved(mid, pid, to)
                minigame_t2.moved(mid, to)
                rogue_card.move(mid, to)
            log = _BATTLE.setdefault("move_log", [])
            log.append({"team_id": pid, "from_spot_id": frm,
                        "to_spot_id": to,
                        "move_type": int(req.get("move_type") or 1),
                        "step": len(log) + 1})
        # 多梯队时 spot_id 只保留第一队的兼容值；单队仍随移动更新。
        ts = _BATTLE.get("team_spots") or {}
        first_tid = next(iter(ts), "")
        if swap and str(other) == first_tid:
            _BATTLE["spot_id"] = frm
        elif not ts or (person_key == "team_id" and str(pid) == first_tid):
            _BATTLE["spot_id"] = to
        if not swap and frm != to:
            field.tick(to, person_key, pid, "move_count")
            transfers = field.auto_move(mid, to, person_key, pid)
        # 占领延后到 Mission/endTurn 结算（用户口径 2026-11-22：驻守≠占领，回合结束才归属易手）。
        # 守点图（初始就站在 win_spot）：记录「队伍已经离开」，回来时再判胜。
        win_spot = _mi_int_first(_mission_row(mid) or {}, "win_spot_id")
        if win_spot and _BATTLE.get("win_spot_start_occupied"):
            if not any(int(r.get("spot_id") or 0) == win_spot
                       and int(r.get("team_id") or 0)
                       for r in _BATTLE.get("spot_act_info") or []):
                _BATTLE["win_spot_left"] = True
    # 随机地格：结果由服务端下发（客户端不掷骰），资源增减在这里落 L1。
    # 必须在 _persist_battle() 之前取——资源事件的幂等键要随战斗态一起落盘，
    # 否则服务端重启后同一 teamMove 重放会再扣一次。
    ev_key, ev = (None, None) if swap or not to or not moved else _random_event_for_move(mid, frm, to, pid)
    # 规格 C：梯队占领唯一结算点是 endTurn。正常回合内的移动不在这里结算
    # （驻守≠占领）；但客户端可能在 endTurn 之后才补报移动（历史兜底场景）。
    # 判定：turn 未推进（turn_ended == turn）说明本轮 endTurn 已结算，
    # 本次是迟到上报 —— 立即把新落点归位并攒进 pending，否则下一次
    # startTurn 的合围/判胜会漏掉这一格（startTurn 已不再重复 capture）。
    if to and int(_BATTLE.get("turn_ended") or 0) == int(
            _BATTLE.get("turn") or 0):
        _late_spots = _settle_spot_capture(mid, "Mission/teamMove(late)")
        if _late_spots:
            print("[battle] teamMove late capture mid=%s spots=%s"
                  % (mid, _late_spots), flush=True)
    _BATTLE["ap"] = max(0, ap - move_cost)
    # 积分关：占领/移动可能改变计分（RequestMoveTeamHandle 也是
    # CheckEndlessScore 的消费端），带上最新 type5_score。
    t5 = _refresh_type5_score(mid)
    credited = False
    if ev:
        from . import battle
        # 资源格沿用服务端既有的每局/点/队标记。战斗格允许败退后重新走入。
        if "enemy_team_id" in ev:
            ev_key += ":%d:%d" % (_battle_turn(), len(_BATTLE.get("move_log") or []))

        def apply(d):
            _persist_battle(draft=d)
            if not battle.RESUME_ENABLED:
                d["mission_act_info"] = None
            if _battle_achievement(d, uid, "teammove_random", {ev_key: 1}):
                return True, _apply_random_event_wallet(mid, to, pid, ev, d=d)
            return False, {}

        credited, kv = _commit_battle_action(apply, "battle: random event " + ev_key, before)
        _save_battle_state()
    elif transfers:
        try:
            battle._commit_contact()
        except Exception:
            _BATTLE.clear()
            _BATTLE.update(before)
            raise
    else:
        _persist_battle()
    # 没有占领变化时不发 new_spot_change（旧版成功响应就是纯 {"ap":N}）。
    # 实机 2026-10-24（mission 31 spot 448）：随机点响应带 new_spot_change
    # 与随机事件键共存时面板照常弹出（先前"两键互斥"假设证伪），
    # 随机点照常占领、响应照常带 new_spot_change（用户口径）。
    # （2026-11-22 v3 起正常回合内的 teamMove 不结算占领；2026-12-14 规格 C
    # 节起只有 endTurn 之后的迟到上报走上方的 late capture，随机点的占领与
    # new_spot_change 仍延后到 Mission/endTurn 结算，见上）
    # spot_act_info 一并下发：`RequestMoveTeamHandle`(0x181DD0257) 本身只读
    # type5_score/after_energy/ap，但它在尾部会调
    # `DeploymentUIController::RefreshUI`(0x181F97930)，而 RefreshUI 里跑
    # `CheckAllWinType` → `CheckSpotsType`；把全量点位状态给全，至少保证
    # UI 层拿到的是移动后的真值（旧实现只回两个键）。
    resp = {"ap": _BATTLE["ap"], "type5_score": t5,
            "spot_act_info": _guard_wire_rows(_battle_spot_act())}
    if transfers:
        resp["spot_teleport_result"] = transfers
    # 夜战（special_type==1）的**唯一重画通道**是 night_spots →
    # AnalysisNightSpots（set_belong + UpdateColor，见 battle.py::_night_spots
    # 的 0x20c85c0 实证）。startTurn / startEnemyTurn / endTurn 三个回合态端点
    # 都已全量下发（见各自 docstring），但 **teamMove 此前漏了**：
    # 第 10 轮实机（验收员 .tmp/r10）观察到「服务端 captured/belong 都对、
    # 客户端点位不变色」且「梯队小人渲染到雷达设施位置」——移动响应只带
    # spot_act_info（夜战路径下 AnalysisNightSpots 不读它），客户端拿不到
    # 移动后的归属/位置真值，只能按上一帧或静态表画。
    # 这里补全量 night_spots（幂等：set_belong 覆盖 + UpdateColor 重画，
    # 重复下发安全，与三个回合端点同源同形）。白天图不受影响（不发该键）。
    # 通用：任何夜战图的任意一次移动都走这里，不针对 90001。
    if _mission_special_type(mid) == 1:
        resp["night_spots"] = _night_spots_state(mid)
    # 诊断日志（2026-11-22 死锁取证）：走上敌点触发遭遇战时，打印目标点的
    # 敌队行关键字段——客户端进战斗用这些字段建 EnemyTeam，任何缺失/异常
    # 都可能让战斗模拟卡住（敌方不开火不移动）。
    try:
        for _r in resp["spot_act_info"] or []:
            if (int(_r.get("spot_id") or 0) == to
                    and int(_r.get("enemy_team_id") or 0)):
                print("[battle] teamMove encounter diag spot=%s row=%s"
                      % (to, json.dumps({k: _r.get(k) for k in (
                          "spot_id", "enemy_team_id", "enemy_instance_id",
                          "enemy_hp_percent", "enemy_ai", "enemy_ai_para",
                          "belong", "seed")}, ensure_ascii=False)),
                      flush=True)
                break
    except Exception as _e:
        print("[battle] teamMove diag error: %s" % _e, flush=True)
    if ev:
        if "enemy_team_id" in ev:
            print("[randomEvent] battle mid=%s spot=%s team=%s "
                  "enemy_team_id=%s" % (mid, to, pid, ev["enemy_team_id"]),
                  flush=True)
        else:
            print("[randomEvent] mid=%s spot=%s team=%s %s key=%s"
                  % (mid, to, pid,
                     json.dumps(kv, ensure_ascii=False, sort_keys=True),
                     ev_key), flush=True)
        # 根对象键（与 ap 同级）：AddPlayRendomPerformance 只读根对象。
        # 实机 2026-10-23 crashlog：int 值在 DeploymentController 内被
        # (string) 强转 → InvalidCastException（战斗点）；资源点同路径无面板。
        # 客户端全按字符串读，这里统一下发字符串形态。
        resp.update({k: str(v) for k, v in ev.items()})
    # ===== 第 4 轮 T4：teamMove 不再投递整关结果（R3）=====
    # 判胜/判负只在 Mission/startTurn（先合围、后判胜）落账并下发；移动是
    # 回合中途动作，若在这里挂 mission_win_result，客户端会在回合内提前弹
    # 结算面板。battleFinish 的即时胜利结果存 last_result，由下一次
    # startTurn 的 _replay_pending_result 消费。
    return _achievement_reply(resp, credited)


def _battle_finish_should_settle_win(mid, win3):
    """R3/T4：battleFinish 是否允许**当场**结算这次胜利。

    只有「任务没有 win_spot_id（纯消灭/回合类胜利）」才允许立即结算；
    只要有 win_spot（HQ/合围类），哪怕 `_mission_win_check3` 此刻因
    captured / owned+on_spot 返回 True，也必须等下一次 Mission/startTurn。
    """
    if win3 is not True:
        return False
    return mid in minigame_t2.KITCHEN or _mi_int_first(_mission_row(mid) or {}, "win_spot_id") == 0


def _contact_result(req, field):
    """入口已校验类型。防守接战还必须报告时间和完整阵容。"""
    name = _FIGHTERS[field]
    rows = [req[name]] if name == "vehicle" and name in req else req.get(name)
    if not rows or "current_time" not in req:
        return None
    members = sorted([row["id"], row["life"]] for row in rows)
    return [req["spot_id"], req["if_enemy_die"], req.get("mvp", 0), members,
            str(req["current_time"]), req.get("boss_hp"), field,
            req.get("enemy_hp_percent"), [req.get(k) for k in _TARGET_KEYS]]


class _BattleFinishReply(dict):
    """成就增量随本次响应跨过清局，实例属性不会成为 JSON 字段。"""


def _recover_defeat(*, finish=False):
    """先核对推迟加载的战局，再补齐已扣弹粮但未写完的退场。"""
    from .battle import _load_battle_state

    if getattr(_load_battle_state, 'l1_deferred', False):
        _load_battle_state(defer_l1=False)
    if finish:
        # battleFinish 须先核对请求归属，再由原流程消费退场凭据。
        return
    pending = _BATTLE.get('defeat_pending')
    if not pending:
        return
    spot = pending['spot']
    receipt = _BATTLE['defeated_encounters'][str(spot)][-1]
    data = receipt['credit']
    fairy = {'id': data['fairy_id']} if data['fairy_id'] else None
    _BATTLE.pop('defeat_pending')
    try:
        _save_battle_state(strict=True)
        if data['fairy_exp'] or data['free_exp']:
            applied = _credit_battle_exp(_BATTLE['mission_id'], data, (), fairy, spot, False,
                                         't%d' % receipt['team_id'], turn=receipt['turn'])
            return spot, receipt, applied
        state.mutate(lambda d: d.pop('battle_defeat_pending', None), 'battle: complete retreat')
    except Exception:
        _BATTLE['defeat_pending'] = pending
        raise


def _bind_defense(contact, result, player):
    field = contact["field"]
    ids = {str(i): life for i, life in result[3]}
    if contact["members"].keys() != ids.keys():
        return False
    rows = [r for r in _battle_spot_act() if _mi_int(r, "spot_id") == contact["spot_id"]
            and all(_fi_int(r.get(k)) == contact[k] for k in ("enemy_instance_id", "enemy_team_id", field))]
    if len(rows) != 1:
        return False
    if field == "vehicle_with_user_id":
        pool = (player.get("vehicle_with_user_info") or {}).values()
    else:
        pool = player.get("gun_with_user_info" if field == "team_id" else "sangvis_with_user_info") or []
    members = [r for r in pool if str(r.get("id")) in ids]
    if (len(members) != len(ids) or {str(m["id"]) for m in members} != ids.keys()
            or any(cap > 0 and ids[k] > cap for k, cap in contact["members"].items())):
        return False
    if field != "team_id":
        config = "sangvis_attack_cost" if field == "sangvis_team_id" else "vehicle_battle_attack_cost"
        costs = [int(n) for n in _game_config_str(config).split(",") if n.isdecimal()]
        for member in members:
            member["life"] = str(ids[str(member["id"])])
            for name, cost in zip(("ammo", "mre"), costs):
                if name in member:
                    member[name] = str(max(0, _fi_int(member[name]) - cost))
    return True


def _legacy_team_actor(req, spot):
    """旧版主动/被动败场没有显式 team_id：按接敌账与上报枪号确定参战队。"""
    rows = _BATTLE.get("spot_act_info") or []
    teams = [r for r in rows if _mi_int(r, "spot_id", 0) == spot
             and _mi_int(r, "team_id", 0) > 0]
    if not teams:
        return None
    participant = 0
    contacts = _BATTLE.get("encounter_teams")
    if isinstance(contacts, dict):
        participant = _mi_int(contacts, str(spot), 0)
    raw_guns = req.get("guns")
    guns = [g for g in raw_guns if isinstance(g, dict)] if isinstance(raw_guns, list) else []
    if not participant and len(teams) > 1:
        # Enemy movement can put enemy fields on an arbitrary same-spot row.
        # Only the reported gun instances can identify the defender there.
        reported = {str(g.get("id")) for g in guns if g.get("id")}
        if reported:
            from .factory import _gun_rows_read
            present = {_mi_int(r, "team_id", 0) for r in teams}
            matching = {_mi_int(g, "team_id", 0) for g in _gun_rows_read(state.load())
                        if str(g.get("id")) in reported} & present
            if len(matching) == 1:
                participant = next(iter(matching))
    if participant:
        picked = next((r for r in teams if _mi_int(r, "team_id", 0) == participant), None)
        if picked is not None:
            return picked, participant
    if len(teams) == 1:
        tid = _mi_int(teams[0], "team_id", 0)
        return teams[0], tid
    return None


def _reported_gun_team(req):
    """请求上报的 guns 在 L1 中归属的唯一梯队号；无歧义时用于重放核对。"""
    raw_guns = req.get("guns")
    if not isinstance(raw_guns, list):
        return 0
    ids = {str(g.get("id")) for g in raw_guns if isinstance(g, dict) and g.get("id")}
    if not ids:
        return 0
    from .factory import _gun_rows_read
    teams = {_mi_int(g, "team_id", 0) for g in _gun_rows_read(state.load())
             if str(g.get("id")) in ids}
    teams.discard(0)
    return next(iter(teams)) if len(teams) == 1 else 0


def _legacy_clear_request(req, kind):
    """旧版清敌请求：不带有效成员名单、时间与目标实例，只报点位与胜负。"""
    def has_members(key):
        if key not in req:
            return False
        value = req.get(key)
        return bool(value) if isinstance(value, (list, dict)) else value is not None

    return bool(kind == "team_id" and req.get("if_enemy_die")
                and not any(k in req for k in ("current_time", "target_type",
                                               "person_id", *_TARGET_KEYS))
                and not any(has_members(k) for k in _FIGHTERS.values()))


def _legacy_targetless(spot):
    """清敌点位确实没有任何敌/NPC 实例时，旧版请求可按空胜场处理。"""
    for row in _battle_spot_act():
        if _fi_int(row.get("spot_id")) != spot:
            continue
        if (_fi_int(row.get("enemy_team_id")) > 0
                or _fi_int(row.get("enemy_instance_id")) > 0
                or row.get("ally_instance_ids")):
            return False
    return not any(_fi_int(a.get("spot_id")) == spot
                   for a in _BATTLE.get("ally_instances") or [])


def _player_finish(fn, uid, req, kind):
    """先区分上一次动作的重发与下一支队伍再战，再处理玩家主动接战。"""
    spot = req["spot_id"]
    owner = _BATTLE.get("uid")
    if owner and str(uid) != str(owner):
        return _CONTACT_ERROR
    trial = rogue_card.draft()
    if trial is not None:
        return fn(uid, req, kind=kind)
    phase = _enemy_phase()
    book = _BATTLE.get("combat_receipts") or {}
    key = "%s:%d" % (kind, spot)
    previous = book.get(key)
    digest = field.digest(req)
    units = _unit_at(req, kind)
    legacy_team = bool(kind == "team_id" and not req["if_enemy_die"]
                       and "boss_hp" not in req and kind not in req
                       and "person_id" not in req)
    legacy_clear = _legacy_clear_request(req, kind)
    if (legacy_clear and kind not in req and "person_id" not in req
            and len(units) > 1):
        units = []
    if legacy_team:
        picked = _legacy_team_actor(req, spot)
        if picked is not None:
            units = [picked]
        if not req["if_enemy_die"]:
            # 败退已提交后原参战行的 team_id 会清零/移除；回执重放按枪号所属
            # 梯队识别原退款/经验单位，不能误认同行留守队。
            owner_team = _reported_gun_team(req)
            if owner_team:
                current_team = units[0][1] if units else 0
                if current_team != owner_team:
                    name = _FIGHTERS[kind]
                    raw = req.get(name)
                    if isinstance(raw, dict):
                        members = [raw]
                    elif isinstance(raw, list):
                        members = [m for m in raw if isinstance(m, dict)]
                    else:
                        members = []
                    owned = (battle._defense_members(state.load(), kind, current_team)
                             if current_team else {})
                    if members and any(str(m.get("id")) not in owned for m in members):
                        units = [({}, owner_team)]
    if len(units) > 1:
        return _CONTACT_ERROR
    actor = units[0][1] if units else 0
    if previous and (not phase[0] or previous["phase"] == phase):
        if previous["digest"] == digest and (
                not actor or actor == previous["identity"][0]
                or _reported_gun_team(req) == previous["identity"][0]):
            if (not _BATTLE.get("mission_id")
                    and not _simulation_mid(previous["phase"][0])
                    and isinstance(previous.get("reply"), dict)
                    and "mission_win_result" in previous["reply"]):
                # 已清局的胜利结算只能经 abort/startTurn 回放；battleFinish 重发
                # 只回安全战场态，不能再次下发首通结果。败场回执保留原响应，
                # 以便已提交但战局替换中断时重发可恢复血量与结算面板。
                return _combat_state(0)
            return deepcopy(previous["reply"])
        if not actor:
            return _CONTACT_ERROR
    if not _combat_phase(uid, req) or event_routes.stale(uid, req):
        return _CONTACT_ERROR
    if not actor and (kind in req or "person_id" in req or
                      (not (legacy_team or legacy_clear)
                       and phase[0] not in minigame_t2.GROUP
                       and phase[0] not in zlsr_event.MISSIONS)):
        return _CONTACT_ERROR
    target = _battle_target(req)
    if not target:
        if (_battle_target_present(spot) or "target_type" in req
                or any(k in req for k in _TARGET_KEYS)
                or not (legacy_team or (legacy_clear and _legacy_targetless(spot)))):
            return _CONTACT_ERROR
    identity = ([actor, target["type"], target["iid"], target["team"]]
                if target else [actor, 0, 0, 0])
    if previous and previous["phase"] == phase and previous["identity"] == identity:
        return _CONTACT_ERROR
    name = _FIGHTERS[kind]
    if actor and req.get(name):
        members = [req[name]] if name == "vehicle" else req[name]
        owned = battle._defense_members(state.load(), kind, actor)
        if any(str(m["id"]) not in owned for m in members):
            return _CONTACT_ERROR
    before, last = deepcopy(_BATTLE), deepcopy(_LAST_MISSION_RESULT)
    if 'move_log' in _BATTLE:
        # 战斗失败回滚不改历史移动；保留盘载对象引用，避免已核实的来源快照失效。
        before['move_log'] = _BATTLE['move_log']
    # 模拟作战最后一击、整关经验、奖包与回执也必须在同一份草稿提交。
    simulation = _simulation_mid(phase[0])
    draft = state.load() if simulation or (not req["if_enemy_die"] and not zlsr_event.low_finish(phase[0])) else None
    if simulation:
        run = _simulation_run(draft)
        if not run or run.get("payload"):
            return _CONTACT_ERROR
    original = field.digest(draft) if draft is not None else None
    committed = False
    try:
        reply = fn(uid, req, kind=kind, draft=draft, target=target)
        if "__raw_text__" in reply:
            return reply
        cached = deepcopy(dict(reply))
        if not req["if_enemy_die"]:
            cached.pop("fairy_exp", None)
        book[key] = dict(phase=phase, identity=identity, digest=digest, reply=cached)
        _BATTLE["combat_receipts"] = book
        if draft is not None and original != field.digest(draft):
            battle._commit_contact(draft, kind="combat", origin=before)
        else:
            battle._commit_contact()
        committed = True
        return reply
    except _NoAction as rejected:
        return rejected.args[0]
    except (OSError, ValueError):
        if not simulation:
            raise
        return _develop_reject("模拟作战保存失败，请重试。")
    finally:
        if not committed:
            _BATTLE.clear()
            _BATTLE.update(before)
            _LAST_MISSION_RESULT.clear()
            _LAST_MISSION_RESULT.update(last)


def _enemy_contact_finish(fn):
    @wraps(fn)
    def checked(uid, req, *, field="team_id"):
        from hashlib import sha256
        from . import battle

        with state._lock:
            battle._recover_contact()
            req = _melee_request(req, field)
            if req is None or _BATTLE.get("range_pending"):
                return _CONTACT_ERROR
            pending = battle._active_contacts()
            last = _BATTLE.get("enemy_receipt")
            receipts = _BATTLE.get("enemy_receipts") or {}
            seen = _BATTLE.get("enemy_seen") or []
            if not pending and not last and not seen:
                last_result = _BATTLE.get("last_result")
                if (not req.get("if_enemy_die") and not _BATTLE.get("mission_id")
                        and isinstance(last_result, dict)
                        and isinstance(last_result.get("terminal_defeat"), dict)):
                    return fn(uid, req, kind=field)
                return _player_finish(fn, uid, req, field)
            result = _contact_result(req, field)
            spot = _fi_int(req.get("spot_id")) if isinstance(req, dict) else 0
            contact = next((x for x in pending.values() if x["spot_id"] == spot), None)
            if (not result and contact and _legacy_clear_request(req, field)
                    and contact["field"] == field):
                # 旧版清敌请求不带完整防守阵容；仍在当前回合且目标匹配时
                # 走主动清敌结算，并移除该点待处理接战避免残留。
                if contact["phase"] != _enemy_phase() or not _contact_matches(uid, req, contact):
                    return _CONTACT_ERROR
                for pending_key, item in list(pending.items()):
                    if item is contact:
                        pending.pop(pending_key, None)
                _BATTLE.pop("enemy_receipt", None)
                before_legacy = deepcopy(_BATTLE)
                try:
                    reply = _player_finish(fn, uid, req, field)
                except Exception:
                    _BATTLE.clear()
                    _BATTLE.update(before_legacy)
                    raise
                if reply is _CONTACT_ERROR or (isinstance(reply, dict)
                                               and reply.get("__raw_text__") == _CONTACT_ERROR):
                    _BATTLE.clear()
                    _BATTLE.update(before_legacy)
                return reply
            if result:
                fingerprint = sha256(json.dumps(result, separators=(",", ":")).encode()).hexdigest()
                for receipt in receipts.values():
                    if (not contact and result == receipt["result"]
                            and _contact_matches(uid, req, receipt)):
                        return deepcopy(receipt["reply"])
                if fingerprint in seen:
                    return _CONTACT_ERROR
            if not contact:
                if pending or (last and ("next" not in last or not _BATTLE.get("mission_id"))):
                    return _CONTACT_ERROR
                if (any(x["spot_id"] == spot for x in receipts.values())
                        and "%s:%d" % (field, spot) not in (_BATTLE.get("combat_receipts") or {})
                        and (not _unit_at(req, field) or not _battle_target(req))):
                    return _CONTACT_ERROR
                return _player_finish(fn, uid, req, field)
            if (not result or contact["phase"] != _enemy_phase() or contact["field"] != field
                    or not _contact_matches(uid, req, contact)):
                return _CONTACT_ERROR
            draft = state.load()
            if not _bind_defense(contact, result, draft):
                return _CONTACT_ERROR
            before = deepcopy(_BATTLE)
            committed = False
            try:
                reply = fn(uid, req, defense=draft, contact=contact, kind=field)
                if "key" not in contact:
                    return reply if "__raw_text__" in reply else _CONTACT_ERROR
                key = battle._contact_key(spot, contact["enemy_instance_id"])
                pending.pop(key)
                _BATTLE["enemy_seen"] = (seen + [fingerprint])[-200:]
                contact.update(result=result, reply=deepcopy(dict(reply)))
                # 完整回执以本场流水为键。另一回合回到同一点、甚至复用敌号也不能覆盖。
                receipts[contact["key"]] = contact
                while len(receipts) > 200:
                    receipts.pop(next(iter(receipts)))
                _BATTLE["enemy_receipts"] = receipts
                _BATTLE["enemy_receipt"] = {k: contact[k] for k in
                                            ("phase", "seed", "enemy_instance_id", "enemy_team_id", field)}
                battle._commit_contact(draft, result_key=contact["key"])
                committed = True
                return reply
            finally:
                if not committed:
                    _BATTLE.clear()
                    _BATTLE.update(before)
    return checked


@_normalize_simulation_replay
@_enemy_contact_finish
def _resolve_battle_finish(uid, req, *, defense=None, contact=None, kind="team_id", draft=None, target=None):
    """战斗结算。实抓请求体（2026-10-05，14-1 夜战 teamMove 撞敌 ~15s 后，672B）：

      {"spot_id":97238,"if_enemy_die":false,"current_time":...,"boss_hp":0,
       "mvp":419284751,"last_battle_info":"","use_skill_squads":[],
       "use_skill_ally_spots":[],"use_skill_vehicle_spots":[],
       "guns":[{"id":419284751,"life":2}],"user_rec":"{...}",
       "1000":{"10":136,"11":98,"18":33,"19":10,...},"1001":{}...,"1009":{},
       "battle_damage":{},"micalog":{"user_device":...,"user_ip":...}}

    全链定案（2026-10-05 反汇编 + 实机）：
    - **整场战斗是客户端本地模拟**（全程没有 battleStart 请求）：撞敌后客户端
      用 startMission 下发的 night_enemy 自建敌队、切战斗场景打完后，把结果
      经本请求报给服务端记账。服务端唯一能左右胜负的杠杆是下发的 hp 系数
      （见 _night_enemy_rows 的 GF_WEAK_ENEMY）。
    - 发送者=GF.Battle.BattleController::RequestBattleFinish(0x2155a64)（Lua 热修
      委托已装但 CDN Lua 无覆盖，桥回落到原 C#），路由表在 RequestUrls::.cctor；
      结果 JSON 由 CreateBattleResultJS(0x2160f7c) 拼（键序与上方实抓一致）。
    - 空响应（gfserver_unhandled）下客户端不崩：本地已把结算 UI 走完并回到
      地图（2026-10-05 实测），if_enemy_die=false 时本地把梯队撤掉。

    服务端记账（GFL 口径，见记忆 gf-gfl-gameplay-basics / gf-gfl-night-and-failure）：
    - if_enemy_die=true：该点位敌行清零（敌队移除），我方梯队留在点上。
    - if_enemy_die=false：仅撤我方对应单位，保留点位与目标的独立残血；只摘除参战的败退梯队及其坐标，
      同行守军、未参战单位、点位归属继续保留。仅当该行没有任何剩余单位时才移除。
    - 每战账本 -1 弹药 -1 口粮（显示 -2/-1）：按 guns[] 的枪实例扣 L1
      （下限 0，字符串口径；补给容量弹药 5 / 口粮 10，见
      GUN_SUPPLY_AMMO/GUN_SUPPLY_MRE 常量注释）。
    响应与 startTurn 同口径（spot_act_info/new_spot_change/ap）——客户端若按
    Contains 读则拿到真值，不读也无害（实测空响应可跑完）。"""
    _recover_defeat(finish=True)
    spot = int(req.get("spot_id") or 0)
    enemy_died_req = bool(req.get("if_enemy_die"))
    raw_guns = req.get("guns")
    guns = [g for g in raw_guns if isinstance(g, dict)] if isinstance(raw_guns, list) else []
    reported_gids = sorted({str(gid) for g in guns if (gid := _battle_formation_id(g.get("id")))})
    account = str(uid or "")
    if not enemy_died_req and account:
        early_mid = int(_BATTLE.get("mission_id") or 0)
        if early_mid:
            owner = str(_BATTLE.get("uid") or "")
            if owner and owner != account:
                return {"__raw_text__": "error:202|该战斗不属于当前玩家。"}
        else:
            # 无在战记录并不等于重放；只认刚结算的同一局末队败退收据。
            last = _BATTLE.get("last_result") or {}
            final = last.get("terminal_defeat") if isinstance(last, dict) else None
            if (isinstance(final, dict) and last.get("kind") == "lose"
                    and final.get("spot") == spot and final.get("guns") == reported_gids
                    and ("mission_id" not in req
                         or _battle_formation_id(req["mission_id"]) == last.get("mission_id"))):
                # 其他账号不能回放或更改仍挂载的原玩家账本。
                if str(state.ui(state.load()).get("id") or "") != account:
                    return {"__raw_text__": "error:202|该战斗不属于当前玩家。"}
                if last.get("uid") == account:
                    payload = deepcopy(last["payload"])
                    return {"spot_act_info": [], "type5_score": payload["type5_score"],
                            "ap": _BATTLE.get("ap", BATTLE_AP_PER_TURN),
                            "seed": final["seed"], "battle_rank": 1,
                            "mission_lose_result": payload,
                            **_abort_top_level_keys(payload, reported_gids)}
    if _BATTLE.get("reset_empty") and not _BATTLE.get("mission_id"):
        return event_routes.ERROR
    if event_routes.stale(uid, req):
        return event_routes.ERROR
    mid = int(_BATTLE.get("mission_id") or 0)
    trial = rogue_card.draft(mid)
    if target is None:
        target = _battle_target(req, contact)
    legacy_defeat = bool(
        contact is None and kind == "team_id" and not enemy_died_req
        and "boss_hp" not in req
        and mid not in rogue_card.MISSIONS and mid not in minigame_t2.GROUP
        and not _simulation_mid(mid))
    legacy_clear = bool(contact is None and _legacy_clear_request(req, kind))
    if target is None:
        if (not (legacy_defeat or legacy_clear) or _battle_target_present(spot)
                or (legacy_clear and not _legacy_targetless(spot))):
            return _CONTACT_ERROR
    if legacy_defeat:
        draft = None
    player = None if legacy_defeat else (
        trial.player if trial is not None else defense if contact else draft)
    before = deepcopy(_BATTLE) if req["if_enemy_die"] and player is None else None
    if mid in rogue_card.MISSIONS:
        if trial is None or not trial.enemy:
            return rogue_card.ERROR
        enemy_died = trial.won
    elif mid in minigame_t2.GROUP:
        enemy_died = minigame_t2.combat(mid, req, target)
        if enemy_died is None:
            return minigame_t2.ERROR
    else:
        enemy_died = req["if_enemy_die"]
    rows = _BATTLE.get("spot_act_info") or []
    actors = _unit_at(req, kind)
    if (legacy_clear and kind not in req and "person_id" not in req
            and len(actors) > 1):
        actors = []
    team_row = None
    participant = 0
    if legacy_defeat and not enemy_died:
        teams = [r for r in rows if _mi_int(r, "spot_id", 0) == spot and _mi_int(r, "team_id", 0) > 0]
        contacts = _BATTLE.get("encounter_teams")
        if isinstance(contacts, dict):
            participant = _mi_int(contacts, str(spot), 0)
        if not participant and len(teams) > 1 and kind not in req and "person_id" not in req:
            reported = {str(g.get("id")) for g in guns if g.get("id")}
            if reported:
                from .factory import _gun_rows_read
                present = {_mi_int(r, "team_id", 0) for r in teams}
                matching = {_mi_int(g, "team_id", 0) for g in _gun_rows_read(state.load())
                            if str(g.get("id")) in reported} & present
                if len(matching) == 1:
                    participant = next(iter(matching))
        if kind not in req and "person_id" not in req and teams:
            if participant:
                picked = next((r for r in teams if _mi_int(r, "team_id", 0) == participant), None)
                if picked is not None:
                    actors = [(picked, participant)]
            elif len(teams) == 1:
                actors = [(teams[0], _mi_int(teams[0], "team_id", 0))]
    if len(actors) > 1:
        return _CONTACT_ERROR
    unit_row = actors[0][0] if actors else None
    team_row = unit_row if kind == "team_id" else None
    if team_row is not None and legacy_defeat and not enemy_died:
        participant = _mi_int(team_row, "team_id", 0) or participant
    contacts_map = _BATTLE.get("encounter_teams")
    defeat_key = str(spot)
    recovered = None
    if legacy_defeat and not enemy_died:
        recovered = _recover_defeat()
        defeated = _BATTLE.get("defeated_encounters") or {}
        # 重放败退不能令当前同点留守队成为新的参战队。退场回执随局落盘，
        # 同点可记录多队；只有无枪号时才让已确认的接敌队覆盖含糊的回执命中。
        if reported_gids or not participant:
            for receipt in defeated.get(defeat_key, ()):
                if receipt['guns'] != reported_gids or (not reported_gids and receipt['turn'] != _battle_turn()):
                    continue
                response = _combat_state(mid)
                response["battle_rank"] = 1
                credit = receipt.get('credit')
                recovered_here = bool(recovered and recovered[1] is receipt)
                if recovered_here:
                    response['free_exp'] = recovered[2]['free']
                    if credit and credit.get('fairy_id'):
                        response['fairy_exp'] = credit['fairy_exp']
                    _put_spot_change(response, [spot])
                terminal = _BATTLE.get('terminal_defeat')
                if (recovered_here
                        or (terminal and terminal['spot'] == spot
                            and terminal['team_id'] == receipt['team_id']
                            and terminal['turn'] == receipt['turn']
                            and terminal['guns'] == reported_gids)):
                    result = _mission_result(mid)
                    if result and result[0] == 'lose':
                        return _attach_mission_result(response, endpoint='Mission/battleFinish')
                if recovered_here:
                    return response
                if credit and any(credit.get(key) for key in ('fairy_exp', 'free_exp')):
                    unit_key = 't%d' % receipt['team_id']
                    turn = receipt['turn']
                    stamp = '%d:%d:%d:%s' % (mid, int(_BATTLE.get('seed') or 0), turn, unit_key)
                    ledger = state.load().get('battle_exp_log')
                    if not isinstance(ledger, dict) or stamp not in ledger:
                        # 败退已落盘但 L1 经验替换失败：补原参战者，不能再扣弹粮或用留守队。
                        fairy = {'id': credit['fairy_id']} if credit['fairy_id'] else None
                        exp = {'fairy_exp': credit['fairy_exp'], 'free_exp': credit['free_exp']}
                        applied = _credit_battle_exp(mid, exp, (), fairy, spot, False, unit_key, turn=turn)
                        response['free_exp'] = applied['free']
                        if fairy is not None:
                            response['fairy_exp'] = credit['fairy_exp']
                return response
    if contact is None:
        _absorb_request_stats(req, endpoint="Mission/battleFinish")
    if isinstance(contacts_map, dict):
        contacts_map.pop(str(spot), None)
    if legacy_defeat and not enemy_died and team_row is not None:
        _defeat_fairy = next(iter(_participating_fairy_rows(state.load(), {str(int(team_row['team_id']))})), None)
    else:
        _defeat_fairy = None
    defeat_receipt = None
    before_defeat = deepcopy(_BATTLE) if (legacy_defeat and not enemy_died and team_row is not None) else None
    if before_defeat is not None and 'move_log' in before_defeat:
        # 败退不改历史移动；回滚须恢复同一对象，不能丢掉已经核实的盘载来源。
        before_defeat['move_log'] = _BATTLE['move_log']
    changed = []          # 本次需要在 new_spot_change 里下发的 spot_id
    night_changed = []    # 夜战 night_spots 只发占领（belong 1）
    # 2026-11-22 v3 起击破处不再 _settle_spot_capture（占领统一延后到
    # Mission/endTurn 结算，用户口径：驻守≠占领）；night_changed 因此恒空，
    # 夜战击破点的 night_spots 改由 endTurn 的 changed 分支下发。
    ach_kills = {}
    ach_enemy_die = 0
    credited = False
    if enemy_died:
        if target is not None:
            from achievement_system import _enemy_team_unit_count

            iid, eteam = target["iid"], target["team"]
            npc = target["type"] != 4
            # 两类实例可以共用同一个点号，死亡和成就均按各自身份登记。
            kill_id = "ally:%d" % iid if npc else iid
            if kill_id in (_BATTLE.get("ach_killed_enemy_iids") or []):
                return _CONTACT_ERROR
            try:
                units = _enemy_team_unit_count(eteam)
            except ValueError:
                return {"__raw_text__": "error:202|敌军编制数据不可用，请稍后重试。"}
            if npc:
                field.note_death(2, target["row"]["ally_team_id"], iid)
                for key in ("ally_instances", "mission_ally_spots"):
                    _BATTLE[key] = [a for a in _BATTLE.get(key) or [] if _fi_int(a.get("ally_instance_id")) != iid]
                for row in rows:
                    if iid in (row.get("ally_instance_ids") or []):
                        row["ally_instance_ids"].remove(iid)
            else:
                event_routes.killed(mid, req, team_row, iid, eteam)
                field.note_death(1, eteam, iid)
                _forget_enemy_instance(iid)
                battle._clear_enemy_fields(target["row"])
            _BATTLE.setdefault("ach_killed_enemy_iids", []).append(kill_id)
            if unit_row is not None and units > 0:
                ach_kills[str(kill_id)] = units
            if mid > 0 and spot > 0 and iid > 0 and eteam > 0:
                ach_enemy_die += int(units or 0)
            _BATTLE["squad_daily_kills"] = _mi_int(_BATTLE, "squad_daily_kills") + units
            killed_teams = _BATTLE.setdefault("killed_enemy_teams", [])
            if eteam not in killed_teams:
                killed_teams.append(eteam)
            _BATTLE["enemy_kills"] = _battle_enemy_kills() + 1
            changed = list(night_changed)
    else:
        if legacy_defeat:
            if target is not None:
                _remaining_health(target, req)
            if team_row is not None:
                # 经验账仍应识别实际参战梯队，不能被同行留守单位替代。
                retired = team_row
                tid = int(retired['team_id'])
                team_row = {"team_id": tid}
                unit_row = team_row
                defeat_receipt = {'turn': _battle_turn(), 'team_id': tid, 'guns': reported_gids}
                health = _unit_spot_health(retired)
                health.pop('team_id', None)
                retired['team_id'] = 0
                if _spot_has_enemy_units(retired) or _spot_has_friendly_residents(retired):
                    _project_unit_spot_health(retired, health, shared=retired.get('hp_percent'))
                else:
                    rows.remove(retired)
                spots = _BATTLE.get('team_spots')
                if isinstance(spots, dict):
                    spots.pop(str(tid), None)
                    spots.pop(tid, None)
                lost = _BATTLE.setdefault('lost_team_ids', [])
                if tid not in lost:
                    lost.append(tid)
                changed = [spot]
            print("[battle] battleFinish spot=%s enemy_died=false team %s"
                  % (spot, "withdrawn" if team_row else "missing"), flush=True)
        else:
            if target is not None:
                _remaining_health(target, req)
            if unit_row is not None:
                _remove_unit(unit_row, kind, _fi_int(unit_row[kind]), lost=True)
                if contact is None:
                    changed = [spot]
    if contact:
        field.tick(spot, contact["field"], contact[contact["field"]], "battle_count")
    if trial is not None:
        rogue_card.record_result(spot)
    # 弹药/口粮账本：每战 -2 弹药 -1 口粮（下限 0）。L1 数值全字符串口径。
    # guns[] 同时是「本场参战枪」的唯一可靠来源，记进账本供结算发枪经验。
    gids = []
    died_guns = 0
    for g in guns:
        try:
            gid = int(g.get("id"))
            gids.append(str(gid))
            if int(g.get("life") or 0) <= 0:
                died_guns += 1
        except (TypeError, ValueError, OverflowError):
            continue
    if gids:
        known = set(str(x) for x in (_BATTLE.get("battle_gun_ids") or []))
        known.update(gids)
        _BATTLE["battle_gun_ids"] = sorted(known, key=lambda x: int(x))
    if died_guns:
        _BATTLE["gundie_num"] = max(0, _mi_int(_BATTLE, "gundie_num")) + died_guns
    # A1：battleFinish 的 mvp 是官方单场 MVP 标记（实抓 28/28 都带且命中
    # guns[]）；队长字段实抓不存在（只有 location/position，未证实），
    # 这里只在请求显式带 leader* 时记录，否则队长加成保持 1（见
    # _battle_leader_gun_id docstring，P0 完成前不臆造）。
    _req_mvp = req.get("mvp", 0)
    _req_leader = 0
    for _lk in ("leader_gun_id", "leader", "leader_with_user_id"):
        _lv = req.get(_lk, 0)
        if _lv:
            _req_leader = _lv
            break
    if gids:
        # 每场战斗都重置为本请求的值（客户端不带时清空，避免沿用上一场）。
        _BATTLE["last_mvp"] = str(_req_mvp) if str(_req_mvp) in gids else ""
        _BATTLE["leader_gun_id"] = (
            str(_req_leader) if str(_req_leader) in gids else "")
    if gids or ach_kills:
        # 枪生命持久化（第 6 轮）：客户端 battleFinish 上报的 guns[] 带
        # 战斗结束时的 life（重创/受损值，第 5 轮验收实锤：战败重创 2/35
        # 而 L1 恒 35——客户端显示层走本地消耗轨迹、与 L1 脱钩）。防守路径
        # 已验证开战名单和 Int32 范围，零血照存。主动出击沿用原来的下限。
        life_by_id = {}
        for g in guns:
            try:
                life_by_id[str(int(g.get("id")))] = int(g.get("life") or 0)
            except (TypeError, ValueError, OverflowError):
                continue

        def apply(l1):
            nonlocal credited
            n = 0
            for gun in l1.get("gun_with_user_info") or []:
                if str(gun.get("id")) in gids:
                    try:
                        # 第 5 轮历史口径：账本 -1/-1 = 显示层 -2/-1；当前
                        # 补给容量弹药 5 / 口粮 10，见 GUN_SUPPLY_AMMO/
                        # GUN_SUPPLY_MRE 常量注释（2026-12-14 规格 B 节）。
                        ammo = max(0, int(gun.get("ammo") or 0) - BATTLE_AMMO_COST)
                        mre = max(0, int(gun.get("mre") or 0) - BATTLE_MRE_COST)
                    except ValueError:
                        continue
                    gun["ammo"] = str(ammo)
                    gun["mre"] = str(mre)
                    new_life = life_by_id.get(str(gun.get("id")))
                    if new_life is not None and (new_life >= 1 or defense is not None):
                        gun["life"] = str(new_life)
                    n += 1
            if ach_kills:
                credited = _battle_achievement(l1, uid, "enemy_die", ach_kills)
            return n

        if legacy_defeat:
            if defeat_receipt is None:
                n = state.mutate(apply, "battle: spot %s finish -%dammo/-%dmre x%s" % (
                    spot, BATTLE_AMMO_COST, BATTLE_MRE_COST, len(gids)))
                print("[battle] battleFinish consumed ammo/mre for %s guns" % n, flush=True)
        elif player is None:
            n = _commit_battle_action(apply, "battle: spot %s finish -%dammo/-%dmre x%s" % (
                spot, BATTLE_AMMO_COST, BATTLE_MRE_COST, len(gids)), before)
            print("[battle] battleFinish consumed ammo/mre for %s guns" % n, flush=True)
        else:
            n = apply(player)
            print("[battle] battleFinish consumed ammo/mre for %s guns" % n, flush=True)
    # spot,mission) 重放不重复发奖）。胜=击破敌人；失败不推进。
    daily_res = None
    daily_spot = int(_BATTLE.get("daily_spot_id") or 0)
    if daily_spot and daily_data.enabled():
        daily_res = daily_data.apply_battle_result(
            enemy_died, daily_spot,
            int(_BATTLE.get("daily_mission_id") or mid),
            now=state.now(), grant_prize=_daily_grant_prize,
            grant_gun=_daily_grant_gun,
            grant_component=_daily_grant_component,
            turn=int(_BATTLE.get("turn") or 0))
        if daily_res.get("ok"):
            print("[daily] battleFinish spot=%s mid=%s pt=+%s first=%s "
                  "drop=%s replay=%s"
                  % (daily_spot, daily_res.get("mission_id"),
                     daily_res.get("pt_added"), daily_res.get("first_clear"),
                     json.dumps(daily_res.get("drop") or {}, ensure_ascii=False),
                     daily_res.get("replay")), flush=True)
            # 任务进度：灰域占领点位（5189 map_capture「在灰域探查中累计占领
            # 3 个点位」/bingo 同文案）。只认非重放（replay=False）的结算：
            # 同一 (cycle,map,spot,mission) 重放会回 replay=True，重记会重复
            # 计数；"spot 已完成" 的失败分支 daily_res.ok=False，也进不来。
            # apply_battle_result 自己已经 mutate 过一次（拿不到它的可写 d），
            # 所以这里单独走一次 mutate。
            if not daily_res.get("replay"):
                state.mutate(lambda dd: _quest_tick(dd, "map_capture"),
                             "quest: map_capture spot=%s" % daily_spot)
        else:
            print("[daily] battleFinish spot=%s skip: %s"
                  % (daily_spot, daily_res.get("reason")), flush=True)
    # 积分关：击杀/损员记账后重算（下方响应带最新分）。
    _refresh_type5_score(mid)
    _refresh_combat_cache(mid)
    if legacy_defeat:
        if defeat_receipt is None:
            _persist_battle()
    elif player is None:
        _persist_battle()
    else:
        _persist_battle(draft=player)
    resp = _combat_state(mid)
    # 单场结算面板（BATTLE SETTLEMENT）的「作战评级」图标由响应根键
    # `battle_rank` 驱动（2026-12-14 settle_probe 实抓 + 反汇编）：
    #   · BattleResultController::Init(0x233d080) 在 0x233d2b4
    #     `get_Item('battle_rank')` → `get_Int`（tools/_bri_full.txt:142），
    #     0x2340808 起 `sub #2 / cmp #3 / bhi 默认`，rank 2..5 各走一个
    #     `Image::set_sprite` 分支，其余值落 0x2340b6c 默认图。
    #   · 本 handler 旧响应 keys=['ap','seed','spot_act_info','type5_score',
    #     'user_exp','free_exp','gun_exp','fairy_exp']（r1 logcat 实抓）没有
    #     该键 → 每场都落默认图（截图 34_rank_icon_crop_2x 的捂脸占位）。
    # 数值口径与整关 rank 同源同标度：5=S / 4=A / 3=B / 2=C / 1=失败
    # （`_mission_rank` docstring；settle_probe 实抓 missionResult.rank=A: 4）。
    # 败场固定 1，客户端走默认失败图；胜场用 `_mission_rank` 的同一阈值公式
    # 按本场累计战况取值（1-1：零阵亡 + 回合 2 + 击杀 1 → 5）。
    resp["battle_rank"] = (
        int(_mission_rank(mid, _battle_ctx(mid, "battle_result")))
        if enemy_died else 1)
    # ===== 第 10 轮：V6-A 经验账本考古（第 5 轮据此补显示键；账本改为逐场入账）=====
    # 【A. 响应体确实被交给单场结算面板 Init】
    #   静态可复核（python tools/dis_va.py apk_cn/lib/arm64-v8a/libil2cpp.so 0x0 <地址> <条数>）：
    #     RequestBattleFinishHandle 里 0x216808c mov x21,x1（x1 = 响应对象），
    #       0x2168154 str x21,[x20,#0x18]（存进闭包字段 +0x18）；
    #     <>c__DisplayClass353_0::<RequestBattleFinishHandle>b__0 里
    #       0x25ad550 ldr x20,[x19,#0x18]（取回该字段）、0x25ad564 mov x1,x20、
    #       0x25ad56c bl 0x233d080 -> BattleResultController::Init。
    #   即：Init 的第 2 个实参就是 battleFinish 响应对象（本条只证数据流，不证它等于
    #   客户端本地 JSON——那一点本轮未取得证据，不作结论）。
    #
    # 【B. 单场面板的入账块是**有门控**的，不是无条件入账】
    #   入账块的正常入口只有一条：0x233dae8 b 0x233de4c
    #     （x21 = UserInfo::get_Exp 返回值，来自 0x233dadc bl 0x37807bc；
    #       x20 = ldr w20,[x28,#0xe0]，来自 0x233dae0）。
    #   0x233de4c add w1,w21,w20 / 0x233de58 bl 0x377e394 UserInfo::set_Exp。
    #   面板显示值 = ceil([+0xe0] / 50)：
    #     0x233de5c ldr s0,[x28,#0xe0] / 0x233de70 fdiv s0,s0,s1 /
    #     0x233de74 bl 0x3a5551c Mathf::CeilToInt / 0x233de78 str w0,[x28,#0xf0]。
    #     s1 来自 0x233de64 ldr s1,[x8,#0xfb4]（adrp 0x6127000），
    #     实测该 4 字节 = 0x00004842 = 50.0f。
    #   ★ 门控（这就是「不是无条件」的原因）：
    #     0x233da90 ldrb w9,[x28,#0x114] → 0x233daa8 cbz w9,#0x233daec
    #     ⇒ [+0x114]==0 时整块跳过，连 0x233de78 的显示值都不写。
    #     [+0x114] 的赋值在 0x233d504 strb w8,[x28,#0x114]，w8 来自
    #     0x233d4fc cmp w8,#0 / 0x233d500 cset w8,ne，而 0x233d4f4 是 ldrb w8,[x8,#0xe1]；
    #     另有 0x233d394 cbz w9,#0x233d4d8（w9 = byte[+0xe3]）在 0x233d398 直接置 w8=1。
    #     ⇒ [+0x114] = (byte[+0xe3] != 0) || (byte[+0xe1] != 0)。
    #     **该字段是 BattleResultController.sucess（本场胜利标志）**：
    #       typed_inventory 的字段序 + 类型大小（bool 1 / ref 8 / int 4），以
    #       battleController（0x233d220 str x0,[x28,#0x90]）校准后，
    #       sucess@0x114、draw@0x115，与所有已用偏移（userCurrentLevel@0xdc /
    #       userToAddExp@0xe0 / userBattleExp@0xe4）逐一吻合；而 0x233d4f4 的
    #       byte[+0xe1] 来自本场结果对象的胜负位（与 +0xe3 同一双标志）。
    #     语义由控制流定死：sucess=0 分支在 0x233de0c 置 w8=0xad4 后
    #       b 0x233f6b4 → 0x233f7a4 加载 'UGUIPrefabs/ArtTextAni/ResultLossText'
    #       （失败标题）；sucess=1 分支直接 b 0x233de4c 做 UserInfo.Exp 累加。
    #     ⇒ 胜场（enemy_died）门控必为 1，客户端会按响应 user_exp 逐场加；
    #       败场门控为 0，客户端不加 user_exp（与服务端只给胜场入账一致）。
    #
    # 【B2. 0x233de28 是空引用的抛异常路径，不是顺延入口】
    #   0x233dad0 cbz x22,#0x233de28（x22 = [[+0xb8]+0x398]，即 UserInfo 引用）。
    #   0x233de28 mov x0,xzr / 0x233de2c bl 0x1d37280；
    #   0x1d37298 处 adrp/add 出 0x5eb8b7f="System"、0x625e15f="NullReferenceException"
    #   ⇒ 0x1d37280 是 NRE 抛出辅助。0x233de30 起的 get_Exp/set_Exp 是编译器给
    #   「空接收者」续写的块（0x233de34 mov x1,xzr，0x233de30 mov x0,xzr），不可达为正常入口。
    #   ⇒ 结论：0x233de4c 这一处 NRE 的空对象是 **UserInfo（[[+0xb8]+0x398]）为空**。
    #
    # 【C. 整关面板也入账 user_exp（静态 find_callers 不可靠，以运行期转储为准）】
    #   python tools/find_callers.py 0x377e394 … 只报 7 处，但这个工具读的是磁盘
    #   so；AnalysisMissionResult 所在页在磁盘上是加密体（dis_va 输出为空），
    #   枚举并不完整。运行期转储 tools/_amr_dis2.txt（va=0x2120f18）:327 有
    #   `0x0212142c bl 0x377e394 UserInfo::set_Exp`，前置是
    #   user_exp get_Int(0x212136c) / store missionResult+0x48(0x2121400)；
    #   :1163 还有第二处（0x212213c）；键名以运行期静态槽 0x7b1ae60 读出为
    #   "user_exp"。
    #   ⇒ 整关面板确实把 mission_win_result.user_exp 加进 UserInfo.Exp，
    #     服务端必须在整关入账 user_exp 一次；单场那一次由本 handler 的
    #     逐场入账负责（见 _credit_battle_exp），两层各加一次。
    #
    # 【D. user_exp 的取值来源】
    #   0x233d9b4 stp w0,w0,[x28,#0xe0]，w0 来自 0x233d9b0 bl 0x4d45368 System.Convert::ToInt32，
    #   其入参来自 0x233d974 LitJson.JsonData::get_Item（0x233d97c op_Explicit）。
    #   键名字符串无法从静态 so 解析（槽位 0x7b1ae60 指向元数据用法表，不是字符串本体）；
    #   运行期内存转储 tools/_bri_full.txt:541 对该行标注 `; 'user_exp'`。
    #   ⇒ 「[+0xe0] = 响应里的 user_exp」这条**只有运行期转储支持**，标注为待实测确认。
    #
    # 【E. 账本等式（第 8 轮：单场与整关两层都按客户端实际累加入账）】
    #   ● 胜场：BattleResultController::Init 逐场加 user_exp（门控=sucess，见 B；
    #     0x233de4c add / 0x233de58 set_Exp）、gun_exp(0x233de94)、
    #     fairy_exp(0x233f8e4)、free_exp(0x233fbcc → set_globalFreeExp
    #     0x377fc88)。
    #     整关面板 GameData::AnalysisMissionResult(0x2120f18) 在 0x212142c
    #     **无条件** UserInfo::set_Exp(missionResult+0x48 = user_exp)，再在
    #     0x2123460 加一次 free_exp。
    #     ⇒ 客户端胜场 = 每场 user/gun/fairy/free + 整关 user/free 各一次；
    #       服务端同口径（本 handler 逐场入账，_settle_mission_win 整关再入账
    #       user/free 各一次），两边层数一致。
    #   ● 败场：Init 0x233de08 → 0x233f6b4（ResultLossText），跳过
    #     set_Exp/gun_exp/battle_get_fairy，只跑 fairy_exp/free_exp
    #     （tools/_bri_full.txt:874/884/902）。
    #   ● 整关面板还会在 0x212338c Contains(free_exp) → 0x2123400 存
    #     missionResult+0x60 → 0x2123460 set_globalFreeExp 加一遍 free_exp
    #     （运行期转储 .tmp/r4_victory/pg_0x2123000.bin 逐条反汇编；键名以
    #     运行期静态槽 0x7b343e0 读出为 "free_exp"；
    #     tools/_amr_dis2.txt 只到 0x21221d4，后半段被截断）。
    #   ⇒ 服务端：单场入账 user/gun/fairy/free（胜场）与 fairy/free（败场）；
    #     整关入账 user_exp + free_exp 各一次；整关结果里的枪/妖精来自
    #     L1 battle_exp_log 的汇总（不再整关重复入账）。
    #   _mission_exp 与场次无关（实测 enemydie 0/1/2/3 都返回 user_exp=120）。
    #
    # 【F. 全局经验（free_exp）链路：只有运行期转储，静态页不可解】
    #   0x233fbcc / 0x233fbe0 / 0x233fc14 / 0x233fc80 / 0x233fd10 在静态 so 上 dis_va 输出为空；
    #   0x233f000 整页静态可解码率实测 0.0%（capstone 无 skipdata）。
    #   ⇒ 只能引 tools/_bri_full.txt（运行期转储）：
    #     :2772 ldr x19,[x19,#0x3e0] ; 'free_exp' / :2785 Contains / :2795 get_Int /
    #     :2796 str w0,[x28,#0xd4]（free_exp 入 [+0xd4]）；
    #     :2802 get_globalFreeExp → [+0xcc]；:2810 get_globalFreeExp + [+0xd4] → [+0xec]；
    #     :2814 Data::GetMaxGlobalExp → [+0xc8]；:2825 Mathf::Min → :2828 UserInfo::set_globalFreeExp；
    #     :2835 fdiv 50.0 / :2836 CeilToInt → [+0xf4]。
    #   这些行号是运行期转储，不是静态反汇编，未在本轮用静态手段复核。
    #
    # 【第 8 轮账本落地】本响应下发客户端单场面板会处理/显示的键：
    #   胜场：user_exp / gun_exp[{gun_with_user_id,exp}] / fairy_exp / free_exp
    #   败场：fairy_exp / free_exp
    #   user_exp 在胜场下发，与服务端逐场入账一一对应（门控=sucess，见 B 段）；
    #   整关面板 0x212142c 会再加一次，服务端在 _settle_mission_win 也再入账
    #   一次，两边层数相同（见 E 段）。
    #   不下发 battle_get_fairy：它是「战斗获得妖精」掉落族（与 battle_get_gun/
    #   battle_get_equip/battle_get_prize 同段，tools/_bri_lit.txt:20/23/25），
    #   客户端会新建妖精写入 GameData.listFairy 并排演出（_bri_full.txt:1568
    #   [x8,#0x7c0]），而服务端不新增妖精行；妖精经验只走 fairy_exp。
    #   · free_exp 下发的是 _add_free_exp 的**实加值**（设施 204 上限后），
    #     不显示未入账的数值；重发同一场返回首次记账的实加值。
    #   · 主动键包括回合、单位、点位和目标种类/实例，防守键沿用接战回执。
    #     标记与入账在同一次 L1 写盘里完成
    #     （battle_exp_log），不依赖 battle_state.json。
    #   · 面板原本就按 Contains 读这些键（缺键 → +0）。
    #   · battle_gun_ids 在下方 _attach_mission_result 里会被 _finish_battle 清空，
    #     所以快照必须在此处取（同 _guns_before_settle 先例）。
    _disp_d = state.load() if player is None else player
    # 本场参战枪：本请求 guns[] 优先（gids 就是这一场），缺省才回退累计账本。
    _disp_gids = set(gids)
    if not _disp_gids and contact is None and kind == "team_id":
        _disp_gids = {str(x) for x in (_BATTLE.get("battle_gun_ids") or [])}
    # A1/A2：逐把枪算本场经验与全局经验（MVP 来自本请求 mvp）。
    _disp_exp = _mission_exp(mid, _battle_ctx(mid, "battle_result"),
                             mvp=_req_mvp, gun_ids=sorted(_disp_gids),
                             d=_disp_d)
    _disp_per_gun = _disp_exp.get("per_gun") or {}
    _disp_per_gun_exp = {
        str(gid): int(v.get("exp") or 0)
        for gid, v in _disp_per_gun.items() if isinstance(v, dict)}
    _exp_meta = _disp_exp.get("meta") or {}
    if _exp_meta:
        print("[battle] battleFinish gun exp mid=%s base=%s D=%s(%s) "
              "leader=%s mvp=%s guns=%s free_planned=%s"
              % (mid, _exp_meta.get("base"), _exp_meta.get("decay_level"),
                 _exp_meta.get("decay_col"), _exp_meta.get("leader") or "-",
                 _exp_meta.get("mvp") or "-", _exp_meta.get("count"),
                 _disp_exp.get("free_exp")), flush=True)
    _disp_gun_rows = []
    _disp_team_ids = set()
    for _g in (_disp_d.get("gun_with_user_info") or []):
        if str(_g.get("id")) not in _disp_gids:
            continue
        _disp_team_ids.add(str(_g.get("team_id") or 0))
        _pg = _disp_per_gun.get(str(_g.get("id"))) or {}
        _disp_gun_rows.append({
            # 【第 2 轮 T6：类型必须是字符串】BattleResultController::Init
            # 对 gun_exp 每一行是
            #   get_Item("gun_with_user_id") → JsonData::op_Explicit(转 string)
            #     → Convert::ToInt64            （_bri_full.txt:1004-1021）
            #   get_Item("exp") → op_Explicit → Convert::ToInt32
            #                                    （_bri_full.txt:1095-1140）
            # op_Explicit 对 int 会抛
            # `InvalidCastException: Instance of JsonData doesn't hold a string`
            # —— Init 在解析第一行就中断，后面的 user_exp / free_exp
            # 面板行（指挥官经验 / 全局经验）也就全没渲染。这正对应验收员
            # r1_m5 的 n25/n39：单场面板缺这两行、只剩一堆 0 值占位。
            # 客户端另一种读法 get_Int 也接受字符串数字，故改字符串双向安全。
            # A1：exp 改成**该枪自己的本场经验**（不再所有枪同一个值）。
            "gun_id": str(int(_g.get("id") or 0)),
            "gun_with_user_id": str(int(_g.get("id") or 0)),
            "exp": str(int(_pg.get("exp", _disp_exp.get("gun_exp") or 0))),
        })
    # 打这一场的梯队：team_row（spot+team 行）优先，其次参战枪的 team_id。
    if team_row is not None and int(team_row.get("team_id") or 0):
        _disp_team_ids.add(str(int(team_row.get("team_id") or 0)))
    # 该梯队的妖精：team_id 命中优先；只有一只候选时直接用（通用：不写死梯队号）。
    if legacy_defeat:
        _disp_fairy = _defeat_fairy
    else:
        _disp_fairy = None
        _disp_fairy_cand = [f for f in _participating_fairy_rows(_disp_d)
                            if isinstance(f, dict) and kind == "team_id"]
        for _f in _disp_fairy_cand:
            if str(_f.get("team_id")) in _disp_team_ids:
                _disp_fairy = _f
                break
        if not contact and _disp_fairy is None and len(_disp_fairy_cand) == 1:
            _disp_fairy = _disp_fairy_cand[0]
    # 同点可以同时存在多种单位，入账键必须使用本次路由实际选中的单位。
    _disp_unit_key = _battle_unit_key({kind: actors[0][1]}) if actors else ""
    if legacy_defeat and defeat_receipt is not None:
        defeat_receipt['credit'] = {
            'fairy_id': str(_disp_fairy.get('id') or '') if _disp_fairy is not None else '',
            'fairy_exp': int(_disp_exp.get('fairy_exp') or 0),
            'free_exp': int(_disp_exp.get('free_exp') or 0),
        }
        _BATTLE.setdefault('defeated_encounters', {}).setdefault(defeat_key, []).append(defeat_receipt)
        _BATTLE['defeat_pending'] = {'spot': spot}
        tid = int(defeat_receipt['team_id'])
        if (mid and account and str(_BATTLE.get('uid') or '') == account
                and _BATTLE.get('started') and _BATTLE.get('had_teams')
                and not any(_mi_int(row, 'team_id', 0) for row in rows)):
            # 随退场快照提交，清场前若中断，仍可继续原局的判负事务。
            _BATTLE['terminal_defeat'] = {
                'spot': spot, 'team_id': tid, 'guns': reported_gids, 'turn': defeat_receipt['turn'],
                'seed': _BATTLE.get('seed') or 1, 'started_ns': _BATTLE.get('battle_started_ns') or 0,
            }

        def commit_defeat(d):
            if gids:
                apply(d)
            d['mission_act_info'] = _battle_l1_record()
            d['battle_defeat_pending'] = _BATTLE

        try:
            commit = getattr(state, "mutate_strict_audit", state.mutate)
            commit(commit_defeat, 'battle: retreat spot=%s team=%s' % (spot, tid))
        except state.CommittedAuditError:
            # 扣费已经生效，保留待完成状态，重试时只能补退场与经验。
            raise
        except Exception:
            if before_defeat is not None:
                _BATTLE.clear()
                _BATTLE.update(before_defeat)
            raise
        recovered = _recover_defeat()
    # 逐场入账（第 8 轮裁定）：胜场入账 user/gun/fairy/free，败场 fairy/free；
    # 整关面板的 user_exp 由 _settle_mission_win 另入账一次（客户端
    # AnalysisMissionResult 也会再加一遍）。幂等键与入账在同一次 L1 写盘里完成
    # （battle_exp_log），不依赖 battle_state.json。返回 {"free","user"}；
    # None = 无作战单位、不入账。
    _disp_credit = None
    if defense is not None:
        kind = contact["field"]
        _disp_unit_key = "defend:%d:%s:%d:%d:%d" % (
            contact["phase"][1], kind, contact[kind], spot, contact["enemy_instance_id"])
    if legacy_defeat and defeat_receipt is not None and recovered:
        _disp_credit = recovered[2]
    elif (defense is not None
          or (_disp_unit_key and any(int(_disp_exp.get(_k) or 0) for _k in
                                     ("free_exp", "gun_exp", "fairy_exp", "user_exp")))):
        _disp_credit = _credit_battle_exp(
            mid, _disp_exp, sorted(_disp_gids), _disp_fairy, spot,
            enemy_died, _disp_unit_key,
            gun_exp_by_id=_disp_per_gun_exp, draft=player, contact=contact,
            target=None if legacy_defeat else target)
    _disp_free = None if _disp_credit is None else _disp_credit["free"]
    _disp_user = 0 if _disp_credit is None else _disp_credit["user"]
    # 键名/类型按 BattleResultController::Init 的读法（_bri_full.txt:541/
    # :902/:952/:1055/:1477/:1499/:2586）。第 8 轮账本裁定：单场面板的
    # UserInfo/TextExp 行要求下发 user_exp，客户端在胜场按 0x233de4c..0x233de58
    # 逐场累加 UserInfo.Exp（门控=sucess，见 B 段证据），服务端同样逐场入账；
    # GlobalExp/TextFreeExp 行要求 free_exp = 实加值。
    # 两者只在胜场下发（败场客户端 0x233de08 → 0x233f6b4 跳过这些块）。
    # battle_get_fairy **不发**：它是「战斗获得妖精」掉落族（与 battle_get_gun/
    # battle_get_equip/battle_get_prize 同段，tools/_bri_lit.txt:20/23/25），
    # 客户端会把 Fairy::.ctor 的新妖精写进 GameData.listFairy 并排入
    # queuePerformance（_bri_full.txt:1568 [x8,#0x7c0]）——服务端并不新增妖精
    # 行，发了就是凭空多一只妖精/多一次演出（违反 R4）。妖精经验走
    # fairy_exp（0x233f8e4 块）。
    # 败场客户端 0x233de08 → 0x233f6b4 跳过 user/gun_exp，只跑 fairy_exp/free_exp
    # （tools/_bri_full.txt:874/884/902）。
    if _disp_free is not None:
        resp["free_exp"] = _disp_free
        # 既有取证行（**逐字、原位置不动**）：free_exp 的 response/实加/计划值。
        print("[battle] battleFinish free_exp resp=%s credit=%s planned=%s"
              % (resp["free_exp"], _disp_free,
                 _disp_exp.get("free_exp")), flush=True)
        if _disp_fairy is not None:
            resp["fairy_exp"] = int(_disp_exp.get("fairy_exp") or 0)
        _disp_user_planned = 0
        _disp_user_credit = 0
        if enemy_died:
            # 第 8 轮账本裁定：单场面板 UserInfo/TextExp 行读响应 user_exp，
            # 客户端在胜场（sucess=1）按 0x233de4c add / 0x233de58 set_Exp
            # 逐场累加；服务端由 _credit_battle_exp 逐场入账同一数值。
            _disp_user_planned = int(_disp_exp.get("user_exp") or 0)
            _disp_user_credit = int(_disp_user or 0)
            # 【第 2 轮 T6：类型必须是字符串】同一处 Init 对 user_exp 的读法：
            #   0x233d970 get_Item("user_exp") → 0x233d97c JsonData::op_Explicit
            #   → 0x233d9b0 System.Convert::ToInt32
            #   （运行期转储 tools/_bri_full.txt:536-560，键名标注 'user_exp'）
            # op_Explicit 对 int 抛 InvalidCastException（同 gun_exp 行）。
            # 旧实现给 int → Init 解析第一处就中断，单场面板从此不再渲染
            # 任何后续经验行（验收员 r1_m5 的 V6 现象）。改字符串；get_Int
            # 读法同样接受字符串数字。
            resp["user_exp"] = str(_disp_user_planned)
            resp["gun_exp"] = _disp_gun_rows
            # 新增独立取证行（只加不改）：user_exp 的 response/本次实加/计划值。
            # credit_user 是本次新入账值（重复请求为 0），planned 是上限前计划值。
            print("[battle] battleFinish user_exp resp=%s credit_user=%s"
                  " planned_user=%s"
                  % (_disp_user_planned, _disp_user_credit,
                     _disp_exp.get("user_exp")), flush=True)
    # 2026-11-22 第 2 轮：gun_with_user_info 下发已回滚（非官方响应键、无消费
    # 证据、客户端梯队弹药走本地存档轨迹——见 _supply_deployed_teams docstring）。
    # 客户端真实 battleFinish 请求 guns[] 只带 id/life（mission_bodies.log
    # 2026-11-22 16:38:46 实抓），不读响应枪行。
    if gids and player is None:
        _d3 = state.load()
        _g3 = [g for g in (_d3.get("gun_with_user_info") or [])
               if str(g.get("id")) in gids]
        print("[battle] battleFinish post-battle guns=%s"
              % json.dumps([{k: g.get(k) for k in
                             ("id", "gun_id", "team_id", "ammo", "mre", "life")}
                            for g in _g3], ensure_ascii=False),
              flush=True)
    _put_change_belong(resp, changed)
    _put_spot_change(resp, changed)
    if daily_res is not None and daily_res.get("ok"):
        # 灰域结算 UI 只认 mission_drop 的 gun/equip/component/v_component；
        # 点数/状态同步给下一次 ReadUserInfo（客户端本路径不强制解析）。
        resp["mission_drop"] = daily_res.get("drop") or daily_data.empty_drop()
        resp.update(_daily_sync_keys())
    # 整关结算：最后一队阵亡 → mission_lose_result；敌全灭/占点/回合条件 →
    # mission_win_result。单场记账仍只在本 handler 做。
    # ===== 第 4 轮 T4：battleFinish 不结算 win_spot（HQ/合围）胜利（R3）=====
    # T6a 取证快照：参战枪数必须在 _attach_mission_result 之前取 —— 它内部
    # （_settle_mission_* → _finish_battle）会把 battle_gun_ids 清空为 []，
    # 而带结算面板的那一场正是最需要它的时候（照搬 _attach_mission_result 里
    # 「参战枪 id 必须在结算清空前捕获」的先例）。只读，不改账本。
    _guns_before_settle = len(_BATTLE.get("battle_gun_ids") or [])
    if defense is not None:
        # 506 在战斗后继续本轮。等 endEnemyTurn 占点、startTurn 合围，再判断整关。
        if enemy_died:
            _note_pending_surround(mid)
    elif (enemy_died or zlsr_event.low_finish(mid)) and not _BATTLE.get("win_settled"):
        # 合围只登记、不在本回合应用：写入下一次 startTurn 会结算的投影快照。
        _note_pending_surround(mid)
        _win3, _win_reason = _mission_win_check3(mid)
        if _battle_finish_should_settle_win(mid, _win3):
            _BATTLE["win_settled"] = True
            if not _simulation_mid(mid) and not _chapter_mission(mid):
                _remember_mission_result(mid, "win", _battle_ctx(mid, _win_reason))
            print("[battle] battleFinish 当场判胜（无 win_spot） mid=%s reason=%s"
                  % (mid, _win_reason), flush=True)
        elif _win3 is True:
            print("[battle] battleFinish 暂缓 win_spot 胜利 mid=%s reason=%s"
                  "（等 startTurn）" % (mid, _win_reason), flush=True)
    if defense is not None:
        _out = resp
    elif _BATTLE.get("win_settled"):
        # 只有“无 win_spot 的即时胜利”才在此 attach/清场；有 win_spot 的
        # 胜利由下一次 Mission/startTurn 的 _attach（mission_win_result）落账。
        _out = _attach_mission_result(resp, endpoint="Mission/battleFinish", draft=draft)
        if trial is None and not _chapter_mission(mid) and not _simulation_mid(mid):
            _finish_battle(mid)
    else:
        # 失败（最后一队阵亡等）没有“下一次 startTurn”可等，仍在此投递
        # mission_lose_result；有 win_spot 的胜利一律跳过（上面的 R3 守卫）。
        _res = _mission_result(mid)
        if _res and _res[0] == "lose":
            _out = _attach_mission_result(resp, endpoint="Mission/battleFinish", draft=draft)
        else:
            _out = resp
    # T6a 取证：单场战斗结算面板（客户端 BattleResultController，由
    # PlaySquadBattleResult 在本地构建）读的是**本响应**里的经验/奖励字段。
    # mission_bodies.log 只落带 win_type_ids 的 Mission 响应，普通 battleFinish
    # 没有记录，验收员无法核对「指挥官经验+0 / 全局经验+0 / 改型3」来自哪里。
    # 这里把本响应的键集与经验相关字段打进 stdout（logcat python.stdout 可读）。
    # **只记日志，不改响应内容、不改控制流、不改返回值**（只许加事件，不许改语义）。
    #
    # 【第 3 轮 T0：既有取证行逐字不动，另起一条新取证行】
    # 既有行（"battleFinish resp mid=… keys=… exp_fields=…"）**完全保持原样**，
    # 不改它的字段与格式。另起一条**新的**取证行（前缀 "battleFinish detail"），
    # 记录 spot / enemy_died / result / guns：
    #   · 参战枪数用 _guns_before_settle（attach 清空前取的快照 —— _finish_battle
    #     会把 battle_gun_ids 清空为 []，带结算面板的那一场正是最需要它的时候）。
    try:
        _exp_keys = ("user_exp", "free_exp", "every_gun_addExp",
                     "after_duplicate1_gun_exp", "add_gun_exp", "add_fairy_exp",
                     "exp", "gun_exp", "user_current_exp", "user_max_exp")
        # 既有取证行（逐字不动）
        print("[battle] battleFinish resp mid=%s keys=%s exp_fields=%s"
              % (mid, sorted(_out.keys()),
                 json.dumps({k: _out.get(k) for k in _exp_keys if k in _out},
                            ensure_ascii=False)), flush=True)
        # 新增独立取证行（不改既有行的内容）
        _result_key = "-"
        if "mission_win_result" in _out:
            _result_key = "win"
        elif "mission_lose_result" in _out:
            _result_key = "lose"
        print("[battle] battleFinish detail mid=%s spot=%s enemy_died=%s "
              "result=%s guns=%d"
              % (mid, spot, enemy_died, _result_key, _guns_before_settle),
              flush=True)
    except Exception as _e:  # noqa: BLE001 —— 取证日志失败不阻断响应
        print("[battle] battleFinish resp log error: %s" % _e, flush=True)
    reply = _achievement_reply(_out, credited)
    if ach_enemy_die:
        wrapped = _BattleFinishReply(reply)
        if getattr(reply, "achievement_pending", False):
            wrapped.achievement_pending = True
        if getattr(reply, "achievement_inventory_changed", False):
            wrapped.achievement_inventory_changed = True
        wrapped.ach_enemy_die = ach_enemy_die
        return wrapped
    return reply


@handler("Mission/battleFinish")
@_chapter_action
@_zlsr_action
@_zlsr_mini_finish
@wraps(_resolve_battle_finish)
def mission_battle_finish(uid, req):
    return _resolve_battle_finish(uid, req)


def _ally_ai_move_codes():
    """允许主动移动的 5061 ai 首段码（逗号分隔，GF_ALLY_MOVE_AI）。

    5061 `ai` 用 `;` 拆三段 = friendAi / otherAi / enemyAi（skillmap §5.1），
    首段码表（AIBehavior）：0 Await / 1 KillEnemy / 2 CaptureHQ /
    101 Patrol / 102 Guard / 103 Expand / 201 Patrol1 / 202 Guard1。
    104/106/203 不在 AIBehavior 里（5061 分别 9/2/41 行），永不移动。

    默认 `"101,103"` = Patrol + Expand（覆盖 5061 首段 1101/2321 行），
    102 Guard 只在相邻有敌时移动、默认不启用；1/2/201/202 默认不启用；
    0 与未知码（含 104/106/203）一律不动。这是**实现建议**（inferred），
    不是官方下发配置：`GF_ALLY_MOVE_AI` 可覆盖。
    """
    raw = os.environ.get("GF_ALLY_MOVE_AI", "101,103")
    out = set()
    for part in raw.split(","):
        part = part.strip()
        if part.lstrip("-").isdigit():
            out.add(int(part))
    return out


def _ally_next_spot(mid, from_sid, friend_code=0):
    """按 5061 首段 AI 码沿 5002 route 选下一跳；无路/条件不满足回 0。

    · 101 Patrol：走向任一相邻的非敌占点（route 邻接；有多条时取最小 id，
      作为确定性的巡逻步）；
    · 102 Guard：仅当相邻点有敌时算路径，且不踏入敌占点（相邻敌 = 第一跳
      就是敌点 → 回 0，交给玩家接敌）；
    · 103 Expand：向最近的非己方占领点（belong != 1）BFS，避开敌占点；
    · 0 / 1 / 2 / 201 / 202 / 104 / 106 / 203 / 其它：不动。

    `friend_code` 决定目标选择；路径本身统一用 `_route_next_hop` 的 BFS。
    """
    try:
        from_sid = int(from_sid)
        friend_code = int(friend_code or 0)
    except (TypeError, ValueError):
        return 0
    from . import battle
    raw = _map_spot_routes(mid)
    routes = battle._guard_routes(mid, raw, set(raw), 3)
    neighbors = sorted(routes.get(from_sid) or [])
    if not neighbors:
        return 0
    # 敌占点以运行时 spot_act_info 为准（战斗后敌队可能已清空）；无账本时
    # 退回 5002 的 enemy_team_id 静态列。
    enemy_spots = set()
    rows = _BATTLE.get("spot_act_info") or []
    if rows:
        for r in rows:
            if int(r.get("enemy_team_id") or 0):
                enemy_spots.add(int(r.get("spot_id") or 0))
    else:
        for sid, _bel, _typ, _route, eteam, _pkg in _map_spots(mid):
            if int(eteam or 0):
                enemy_spots.add(int(sid))
    if friend_code == 101:
        for n in neighbors:
            if n not in enemy_spots:
                return n
        return 0
    if friend_code == 102:
        adjacent_enemy = [n for n in neighbors if n in enemy_spots]
        if not adjacent_enemy:
            return 0
        # 相邻敌的第一跳就是敌占点；服务端不把友军搬进敌点（接敌动作
        # 由客户端玩家发起）。因此 102 在服务端口径下保持不动。
        hop = _route_next_hop(routes, from_sid, adjacent_enemy)
        return 0 if hop in enemy_spots else hop
    if friend_code == 103:
        belong = _battle_belong()
        targets = [sid for sid in routes
                   if int(belong.get(sid, 0)) != 1
                   and sid != from_sid]
        return _route_next_hop(routes, from_sid, targets, blocked=enemy_spots)
    return 0


def _move_ally_spot_row(iid, frm, to, *, capture=True):
    """把 ally_instance_ids 从 frm 行搬到 to 行（缺行补一行）。"""
    rows = _BATTLE.get("spot_act_info") or []
    by_spot = {int(r.get("spot_id") or 0): r for r in rows}
    src = by_spot.get(int(frm))
    if src is not None:
        ids = [int(x) for x in (src.get("ally_instance_ids") or [])
               if int(x) != int(iid)]
        src["ally_instance_ids"] = ids
    dst = by_spot.get(int(to))
    if dst is None:
        dst = {"spot_id": int(to), "team_id": 0, "sangvis_team_id": 0,
               "vehicle_with_user_id": 0, "enemy_team_id": 0,
               "enemy_instance_id": 0, "boss_hp": 0,
               "enemy_hp_percent": 0.0, "enemy_ai": 0,
               "enemy_ai_para": "",
               **_spot_hostage_fields(_BATTLE.get("mission_id") or 0, to),
               "belong": 1, "supply_count": 0,
               "fix_count": 0,
               "if_random": _spot_if_random(_BATTLE.get("mission_id"), to),
               "ally_instance_ids": [],
               "squad_instance_ids": [], "seed": _battle_seed()}
        rows.append(dst)
    ids = list(dst.get("ally_instance_ids") or [])
    if int(iid) not in ids:
        ids.append(int(iid))
    dst["ally_instance_ids"] = ids
    if not capture:
        return
    dst["belong"] = 1
    # 友军走到该点即视为我方控制，同步运行时归属表。否则下一回合 103
    # Expand 仍用 _battle_belong() 把刚走过的点当「非己方」目标，形成
    # 2↔3 折返而不是持续扩张。
    bel = _battle_belong()
    if int(bel.get(int(to), 0)) != 1:
        bel[int(to)] = 1
        # 只记友军占领，不写 captured_spots：win_spot_id 判定只认玩家梯队
        # 自己走上的点，避免友军替玩家触发胜利。
        ally_captured = _BATTLE.setdefault("ally_captured_spots", [])
        if int(to) not in ally_captured:
            ally_captured.append(int(to))
        print("[battle] ally captured spot %s" % to, flush=True)


@handler("Mission/allyMySideMove")
@_zlsr_action
def mission_ally_my_side_move(uid, req):
    """友军（我方盟友）本回合移动。发送链（2026-10-05 反汇编定案）：
    Lua TriggerFriendAllyTeamTurnEvent（CDN assettextlpatch.ab 的 DeploymentController.lua，
    0.1s 定时）→ DeploymentController::RequestFriendAllyTeamTurn(0x20cc274，闸门=
    missionResult!=null 停 / CheckExpirationTime恒false) → 0.1s 后
    CheckRequestFriendAllyTeamTurn(0x20cc470) 发本路由 →
    RequestFriendAllyTeamTurnHandle(0x20cc588) 消费响应。

    响应 schema（0x20cc588 全链反汇编）：
    - target_moved_step  LoadMoveStepData(0x295ee70) —— **装 JSON 的字符串**
      （ctor 0x295d3fc 传 bool=1，走 get_String→ToObject；给数组会解析失败）
    - teleport/rangeattack/skill/battleenvironment/build 各子加载器（Contains 守卫）
    - specialType==1(夜战) 时 AnalysisNightEnemy(json,true) 后直接返回
    - ally_move          TeamMoveRecord[]：ally_instance_id(long)/from_spot_id/
                         to_spot_id(int)/hp_percent(float)/hostage_id/hostage_hp(int)
    - type5_score        get_Int → missionAction+0xc8（缺键 get_Item 抛错断链）
    - all_ally_team_moved get_Bool：true=盟军走完 → 排演出链 b__0/PlayTeamMove/
                         CheckBuildCastSkillOnDeath/CheckBattle + UI「ally友方移动完毕」
                         + CheckMissionTeamBuffStepMove(1)

    本地移植口径：按 5061 ai 首段判断是否允许移动（默认 101,103，见
    `_ally_ai_move_codes`）；无论是否移动都返回 all_ally_team_moved=True，
    避免客户端 0.1s 轮询空转（docs 11.6 的 4930 次死循环）。"""
    mid = int(_BATTLE.get("mission_id") or 0)
    if mid in minigame_t2.DJ or mid in minigame_t2.ISOMER:
        return minigame_t2.ally_move(mid)
    enabled = _ally_ai_move_codes()
    ally_move = []
    moved_any = False
    for a in _BATTLE.get("mission_ally_spots") or []:
        atid = int(a.get("ally_team_id") or 0)
        iid = int(a.get("ally_instance_id") or a.get("spot_id") or 0)
        frm = int(a.get("spot_id") or 0)
        cfg = _ally_team_cfg(atid) or {}
        if cfg.get("initial_type") == 2:
            continue
        ai = str(cfg.get("ai") or "")
        friend_code = _first_int(ai.split(";")[0] if ai else "", 0)
        if not enabled or friend_code not in enabled:
            continue
        to = _ally_next_spot(mid, frm, friend_code)
        if not to or to == frm:
            continue
        a["spot_id"] = to
        for inst in _BATTLE.get("ally_instances") or []:
            if int(inst.get("ally_instance_id") or 0) == iid:
                inst["spot_id"] = to
        _move_ally_spot_row(iid, frm, to)
        hf = _spot_hostage_fields(mid, to)
        ally_move.append({
            "ally_instance_id": iid,
            "from_spot_id": frm,
            "to_spot_id": to,
            "hp_percent": battle._percent(a, "hp_percent"),
            "hostage_id": hf["hostage_id"],
            "hostage_hp": hf["hostage_hp"],
        })
        moved_any = True
        print("[battle] ally %s move %s->%s (ai=%s)" % (iid, frm, to, ai),
              flush=True)
    if moved_any:
        _persist_battle()
    return {
        "ally_move": ally_move,
        "all_ally_team_moved": True,
        "type5_score": _BATTLE.get("type5_score") or 0,
        # 字符串（不是数组）：见上 LoadMoveStepData bool=1。
        "target_moved_step": "{}",
        "ally_instance_info": _ally_instance_rows(),
    }


def _abort_top_level_keys(payload, gun_ids=None, *, draft=None):
    """abortMission 响应顶层附加键（2026-11-22 第 3 轮，NRE 修复）。

    实机 logcat（.tmp/acc_r2_logcat.txt 17:58:29.006）实锤：
      RequestAbortMissionHandle → GameData.AnalysisMissionResult →
      MissionResult.LoadWinTypes 抛 NullReferenceException，异常冒泡后
      GameData::ClearMissionActionData(0x211fe24) 不执行 → 战役列表残留
      「作战中 回合1 梯队000」（acc_r2_ab2.png）。
    LoadWinTypes(0x2a71300) 的输入是 win_type_ids（int[]，round-0 反汇编
    定案）；RequestAbortMissionHandle 同函数内还有 Gun::set_life(0x2c284ec)
    链（0x2096b60）按数组逐项恢复枪生命（get_Count/get_Long/get_Int 序列，
    形状与 battleFinish 请求上报的 guns[] 一致）。此前这两块只存在于
    mission_lose_result/mission_win_result 对象内、响应**顶层缺失**；
    在顶层补齐同值键（客户端按 Contains 读，冗余无害——第 0 轮定案），
    让 AnalysisMissionResult 无论拿到哪一层都能完整解析。
    gun_ids 必须由调用方在 _BATTLE 清空前捕获（battle_gun_ids 账本）。
    """
    top = {}
    # payload 容错：缓存的 last_result 可能是旧版落盘的**字符串**（json.loads
    # 后再取），非 dict 时 win_type_ids 置空——顶层键缺失比响应 500 好。
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except ValueError:
            payload = {}
    if isinstance(payload, dict):
        top["win_type_ids"] = [int(x) for x in
                               (payload.get("win_type_ids") or [])]
        # 本次胜利解锁/翻转的主线关卡 id（int[]），顶层同值下发；非胜利/无
        # 解锁为 []。客户端 AnalysisMissionResult 不读未知键（忽略），供后续
        # 客户端即时刷新与回归判读使用。
        top["unlock_mission_ids"] = _int_id_list(
            payload.get("unlock_mission_ids"))
    else:
        top["unlock_mission_ids"] = []
    ids = [str(x) for x in (gun_ids or _BATTLE.get("battle_gun_ids") or [])]
    if ids:
        trial = rogue_card.draft()
        d = draft if draft is not None else state.load() if trial is None else trial.player
        rows = []
        guns = d.get("gun_with_user_info")
        if isinstance(guns, dict):
            guns = guns.values()
        elif not isinstance(guns, list):
            guns = ()
        for g in guns:
            if isinstance(g, dict) and str(g.get("id")) in ids:
                try:
                    rows.append({"id": int(g.get("id")),
                                 "life": int(g.get("life") or 0)})
                except (TypeError, ValueError, OverflowError):
                    continue
        if rows:
            top["guns"] = rows
    return top


@handler("Mission/abortMission")
@_chapter_action
@_contact_stage("abort")
@event_routes.serialized
@_zlsr_replay
@_simulation_step()
def mission_abort(uid, req, *, simulation=None):
    """终止作战（实抓：空 body，只带 signcode）。清掉战斗账本与 L1 里的进行中记录。

    **abortMission 是实机唯一消费整关结果的端点**（battle §1.3）：日志序列是
    battleFinish → combinationInfo → abortMission，`RequestBattleFinishHandle`
    不调用 AnalysisMissionResult（battle §1.1）。因此这里先判定战况：
      · 胜利 → 响应 `mission_win_result`，由 `_settle_mission_win` 结算一次；
      · 失败条件明确命中 → `mission_lose_result`（只 counter+1）；
      · 胜利条件「未知/无数据源」（5073 未知 type、缺行，或 1404 尚未收到
        saveHostage 上报、1405 无 defend_line_start_turn）→ **不默认判负**：
        不写 counter/win_counter/bestrank/medal/经验，回一个 win 形结果并留痕。
        **客户端可见效果（已知边界，2026-10-19 必须按此描述，不得称“中性”）**：
        RequestAbortMissionHandle 先试 lose 失败、再试 win 成功，因此客户端
        会把这次 abort 显示成一次**胜利结算**；手动撤退与真实获胜都走本支，
        且服务端不落账 —— 要减少误显示需要客户端上报可区分的战况，而
        battleFinish 请求体（spot_id/if_enemy_die/guns[]/统计）与
        accountMission（实机 0 次调用）都没有胜负判定字段，当前无法可靠判别。
        （回 lose 形对象就是 2026-10-19 上轮修掉的「胜利判负」，故不采用。）
      · 只有 `_mission_lose_check` 明确为 True 才走 `_settle_mission_lose`；
        其余明确没有胜利条件的正常撤退仍按手动失败结算。
    `RequestAbortMissionHandle(0x2096874)` 先调
    GameData::AnalysisMissionResult(json,false)(0x2120f18) 试 lose，失败才试 win；
    两个键都是**单个对象，非数组**，对
    `mission_lose_result`/`mission_win_result` 取 `turn`/`user_exp`/
    `type5_score`（get_Item），只有 get_Count>=1 且这些键可读时才建
    MissionResult 并返回 true；返回 true 后才会走到
    `GameData::ClearMissionActionData()`(0x211fe24)。
    回 `{}` 或数组都会让 AnalysisMissionResult 抛
    `Instance of JsonData is not a dictionary`（2026-10-17 实机 logcat
    两轮实证）→ 客户端内存里的 missionAction 不被清 → 退出地图后作战列表
    仍显示「作战中」、且不能开始新作战。行内其余字段客户端全按 Contains 读。
    `guns_in_coinMission` 是 RequestAbortMissionHandle 读的第二块，两种结果都带。
    """
    from . import battle
    pending = battle._pending_contacts()
    if pending:
        if not any(_contact_matches(uid, req, item) for item in pending.values()):
            return _CONTACT_ERROR
        mid = _BATTLE["mission_id"]
        deployed = list(_BATTLE.get("battle_gun_ids") or [])
        payload = _settle_mission_lose(mid, _battle_ctx(mid, "abort"), "Mission/abortMission", draft=simulation)
        return {"mission_lose_result": payload, "guns_in_coinMission": [],
                **_abort_top_level_keys(payload, deployed)}
    if event_routes.stale(uid, req):
        return event_routes.ERROR
    mid = int(_BATTLE.get("mission_id") or req.get("mission_id") or 0)
    # 参战枪 id 必须在后续任何 _BATTLE 清空/结算分支之前捕获（第 3 轮
    # abortMission 顶层 guns 键用，见 _abort_top_level_keys）。
    _abort_gun_ids = [str(x) for x in (_BATTLE.get("battle_gun_ids") or [])]

    def _abort_resp(kind, payload, gun_ids=None):
        """abortMission 统一响应出口：result 键 + guns_in_coinMission +
        顶层 win_type_ids/guns（LoadWinTypes NRE 修复，见
        _abort_top_level_keys docstring）。"""
        body = {"mission_%s_result" % kind: payload,
                "guns_in_coinMission": []}
        try:
            body.update(_abort_top_level_keys(payload,
                                              gun_ids or _abort_gun_ids))
        except Exception as _e:  # 顶层附加键失败不阻断主响应
            print("[battle] abortMission top-level keys error: %s" % _e,
                  flush=True)
        return body

    if simulation is not None:
        res = _mission_result(mid)
        if res and res[0] == "win":
            return _abort_resp("win", _settle_mission_win(mid, res[1], "Mission/abortMission", draft=simulation))
        return _abort_resp("lose", _settle_mission_lose(
            mid, _battle_ctx(mid, "abort"), "Mission/abortMission", draft=simulation))

    if not mid:
        # 实机序列 battleFinish/startEnemyTurn 可能已经结算并清空 _BATTLE，
        # 随后 abortMission 的请求体又是空的（mid=0）。此时必须回放刚结算的
        # 结果，否则会落到下面 mid=0 的 lose 分支，重新变成「胜利判负」。
        cached_mid = int(_LAST_MISSION_RESULT.get("mission_id") or 0)
        if not cached_mid:
            # 服务端重启后进程内缓存是空的，但 last_result 随 battle_state
            # 落盘；abortMission/accountMission 的请求体又没有 mission_id，
            # 必须从落盘快照取 mid，否则会落到 mid=0 的 lose 分支
            # （胜利判负 / 结算丢失）。
            cached_mid = int((_BATTLE.get("last_result") or {})
                             .get("mission_id") or 0)
        cached = _cached_mission_result(cached_mid, uid) if cached_mid else None
        if cached:
            kind, payload = cached
            payload = _normalize_mission_payload(
                payload, cached_mid, "lose" if kind == "lose" else "win")
            if kind == "lose":
                payload = payload or _mission_payload(
                    cached_mid, "lose", _battle_ctx(cached_mid, "abort"))
                return _abort_resp("lose", payload)
            if not payload:
                payload = _mission_payload(
                    cached_mid, "win", _battle_ctx(cached_mid, "abort"),
                    exp={}, rank=1)
            return _abort_resp("win", payload)
    # 手动失败结算：只 counter+1，不加经验/不加 win_counter。字段类型由
    # _mission_payload 统一按 AnalysisMissionResult 的 lose 分支给出：
    #   turn / enemydie_num / rank → op_Explicit(string) + Convert.ToInt32
    #   user_exp / type5_score / gundie_num / mysquad_die_num /
    #   sangvisdie_num           → JsonData::get_Int（必须是 int）
    # 给错类型会抛 "Instance of JsonData doesn't hold a string/int"
    # （2026-10-17 实机两轮实证）。
    if (mid in roast_event.MISSIONS or mid in rogue_card.MISSIONS) and _BATTLE.get("mission_id") == mid:
        if _BATTLE.get("uid") != str(uid) or str(req.get("mission_id", mid)) != str(mid):
            return {"__raw_text__": "error:202|当前战局不匹配。"}
        payload = _settle_mission_lose(mid, _battle_ctx(mid, "abort"), "Mission/abortMission")
        return _abort_resp("lose", payload)
    if mid:
        # 先按当前战况判定。abortMission 是客户端真正消费结果的端点，
        # 胜利必须回 mission_win_result（否则就是「胜利判负」）。
        if mid == _BATTLE.get("mission_id") and (mid in event_routes.TRACKED or mid in minigame_t2.GROUP):
            return _abort_resp("lose", _settle_mission_lose(
                mid, _battle_ctx(mid, "abort"), "Mission/abortMission"))
        res = _mission_result(mid)
        if res and res[0] == "win":
            payload = _settle_mission_win(mid, res[1], "Mission/abortMission")
            return _abort_resp("win", payload)
        if res and res[0] == "lose":
            payload = _settle_mission_lose(mid, res[1], "Mission/abortMission")
            return _abort_resp("lose", payload)
        # battleFinish 可能已经先结算过（实机序列 battleFinish →
        # combinationInfo → abortMission）：此时 _BATTLE 已清空，
        # _mission_result 返回 None。回放缓存对象，避免第二次结算把已清空的
        # 战斗态误判成「无梯队 = 失败」，也避免 counter 重复 +1。
        # 缓存按 uid+mission_id 校验；last_result 随 battle_state 落盘。
        cached = _cached_mission_result(mid, uid)
        if not res and cached:
            kind, payload = cached
            payload = _normalize_mission_payload(
                payload, mid, "lose" if kind == "lose" else "win")
            if kind == "lose":
                payload = payload or _mission_payload(
                    mid, "lose", _battle_ctx(mid, "abort"))
                return _abort_resp("lose", payload)
            # win / unknown 都是 win 形结果（unknown 不重复结算、不落账）；
            # 客户端会把 unknown 显示成胜利，见上方 docstring 的边界说明。
            if not payload:
                payload = _mission_payload(
                    mid, "win", _battle_ctx(mid, "abort"), exp={}, rank=1)
            return _abort_resp("win", payload)
        active = bool(_BATTLE.get("started") or _BATTLE.get("mission_ally_spots"))
        if not active:
            # 没有进行中的战斗（账本丢失/重启后无快照）：不猜胜负。客户端仍
            # 会把这个 win 形结果显示成胜利；服务端不落账（见 docstring）。
            payload = _mission_payload(mid, "win",
                                       _battle_ctx(mid, "abort_no_state"),
                                       exp={}, rank=1)
            _remember_mission_result(mid, "unknown", payload)
            state.log_note("Mission/abortMission mid=%s 无进行中战斗记录，"
                           "返回 win 形结果（客户端显示胜利，服务端不落账）"
                           % mid)
            _finish_battle(mid)
            return _abort_resp("win", payload)
        # 失败条件只有明确命中才落败（不把「未知」当失败）。
        lost_now, lost_reason = _mission_lose_check(mid)
        if lost_now:
            payload = _settle_mission_lose(
                mid, _battle_ctx(mid, lost_reason), "Mission/abortMission")
            return _abort_resp("lose", payload)
        # 区分「胜利条件明确未达成」与「未知/无数据源」。
        win3, win_reason = _mission_win_check3(mid)
        if win3 is True:
            payload = _settle_mission_win(
                mid, _battle_ctx(mid, win_reason), "Mission/abortMission")
            return _abort_resp("win", payload)
        if mid in zlsr_event.TRAINING:
            return _abort_resp("win", zlsr_event.quit_training(mid))
        if win3 is None:
            # 5073 未知 type / 缺行（或 1404 未上报、1405 无补给线计数器
            # 数据源）：不得默认判负。不 +counter、不发经验/medal；返回 win
            # 形结果供客户端 ClearMissionActionData。客户端可见效果是**胜利
            # 结算**（含手动撤退），服务端不落账——见 docstring 边界说明。
            payload = _mission_payload(mid, "win",
                                       _battle_ctx(mid, "abort_unknown"),
                                       exp={}, rank=1)
            _remember_mission_result(mid, "unknown", payload)
            state.log_note("Mission/abortMission mid=%s 胜利条件无法判定"
                           "（未知/无数据源），返回 win 形结果：客户端显示"
                           "胜利，服务端不落账" % mid)
            _finish_battle(mid)
            return _abort_resp("win", payload)
        # 到这里：失败条件未命中、胜利条件明确未达成 → 手动撤退，按失败结算
        # （只 counter+1，不加经验/不加 win_counter）。
        payload = _settle_mission_lose(mid, _battle_ctx(mid, "abort"),
                                       "Mission/abortMission")
    else:
        # 无条件清 L1：服务端重启后 _BATTLE 可能已丢（mid=0），但 L1 里仍可能
        # 留着上一次的 mission_act_info。
        _clear_battle_l1(0)
        _BATTLE.update({"mission_id": 0, "deploy_mission_id": 0,
                        "spot_id": 0, "spot_act_info": [],
                        "belong": None, "turn": 1, "ap": BATTLE_AP_PER_TURN,
                        "seed": 0, "team_spots": {}, "started": False,
                        "had_teams": False, "withdrawn_team_ids": [],
                        "lost_team_ids": [], "hostages": [],
                        "hostage_reported": False, "enemy_kills": 0,
                        "killed_enemy_teams": [], "captured_spots": [],
                        "ach_killed_enemy_iids": [], "squad_daily_kills": 0,
                        "encounter_teams": {}, "defeated_encounters": {},
                        "enemy_turn_moves": {}, "enemy_patrol_goals": {},
                        "enemy_patrol_progress": {}, "guard_home": {},
                        "enemy_turn_cache": None, "battle_started_ns": 0,
                        "win_spot_start_occupied": False,
                        "win_spot_left": False,
                        # 同 _finish_battle：支援限流账本不能跨局残留。
                        "support_limit": -1, "support_team_ids": [],
                        "support_result": {}})
        _save_battle_state()
        payload = _mission_payload(0, "lose", {})
        # 缓存归属本次调用者，避免把无状态 abort 的 lose 记到上一个账号名下。
        _BATTLE["uid"] = str(uid or "")
        _remember_mission_result(0, "lose", payload)
    # `guns_in_coinMission` 是 RequestAbortMissionHandle 读的第二块（docs/M5_battle_schema.md:32）；
    # 响应根和 result 对象里都放一份，客户端读哪一层都能拿到数组。
    return _abort_resp("lose", payload)


@handler("Mission/accountMission")
@_chapter_action
@_zlsr_replay
@_contact_stage("player")
@_simulation_step()
def mission_account(uid, req, *, simulation=None):
    """整关结算（RequestAccountMission 0x20963c8；路由见 _urls_full.txt:271）。

    请求体没有实抓样本（docs/M5.5 续九只定位到发送器），按容错口径读
    mission_id / turn / gundie_num / mysquad_die_num / sangvisdie_num /
    enemydie_num / win_type_ids；缺失时用 battleFinish 累计的 _BATTLE 账本。

    整关结算**只在这里和 battleFinish 做**：胜利走 _settle_mission_win（四种
    经验入账 + mission_with_user_info 升榜），失败走 _settle_mission_lose
    （只 counter+1）。结算后 _BATTLE 清空、L1 mission_act_info 置 null。
    """
    if event_routes.stale(uid, req):
        return event_routes.ERROR
    mid = int(req.get("mission_id") or _BATTLE.get("mission_id") or 0)
    active = _BATTLE.get("mission_id")
    if _chapter_mission(mid):
        if (_event_closed(mid) or not _uint(req.get("mission_id", mid), positive=True)
                or (active and (active != mid or not _BATTLE.get("started")))
                or (not active and not _cached_mission_result(mid, uid))):
            return {"__raw_text__": "error:202|当前战局不匹配。"}
        if not active:
            _recover_chapter_mail()
    if (mid in breakout.ENTRIES or _special_locked(mid)
            or (active in roast_event.MISSIONS and (active != mid or _BATTLE.get("uid") != str(uid)))
            or (mid in roast_event.MISSIONS and active != mid and not _cached_mission_result(mid, uid))):
        return {"__raw_text__": "error:202|当前战局不匹配。"}
    if active in zlsr_event.TRAINING and not _BATTLE.get("started"):
        return zlsr_event.ERROR
    if simulation is None and not _chapter_mission(mid):
        _absorb_request_stats(req, endpoint="Mission/accountMission")
    # 与 _attach_mission_result 同口径：`RequestAccountMissionHandle` 消费整关
    # 结果时同样走 GameData.AnalysisMissionResult → MissionResult.LoadWinTypes，
    # 后者读**响应顶层** win_type_ids；只在 mission_*_result 对象内给会让
    # LoadWinTypes 抛 NRE、结算面板不显示（2026-11-24 14:41:24 startTurn 已
    # 实证同一 NRE，abortMission 第 3 轮已修，accountMission 当时漏掉）。
    # 枪 id 必须在 _settle_mission_* 清空账本前捕获。
    _account_gun_ids = [str(x) for x in (_BATTLE.get("battle_gun_ids") or [])]

    def _account_resp(kind, payload):
        trial = rogue_card.draft(mid)
        body = {"mission_%s_result" % kind: payload,
                "guns_in_coinMission": [],
                "user_info": state.ui(simulation if simulation is not None else
                                      state.load() if trial is None else trial.player),
                "mission_info": payload.get("mission_info", {})}
        try:
            body.update(_abort_top_level_keys(payload, _account_gun_ids))
        except Exception as _e:  # 顶层附加键失败不阻断主响应
            print("[battle] accountMission top-level keys error: %s" % _e,
                  flush=True)
        return body

    if not mid:
        # 与 abortMission 同口径：结算已清空 _BATTLE 且请求体无 mission_id 时，
        # 回放刚结算的缓存，避免 accountMission 落到 mid=0 的 lose 分支。
        cached_mid = int(_LAST_MISSION_RESULT.get("mission_id") or 0)
        if not cached_mid:
            # 服务端重启后进程内缓存是空的，但 last_result 随 battle_state
            # 落盘；abortMission/accountMission 的请求体又没有 mission_id，
            # 必须从落盘快照取 mid，否则会落到 mid=0 的 lose 分支
            # （胜利判负 / 结算丢失）。
            cached_mid = int((_BATTLE.get("last_result") or {})
                             .get("mission_id") or 0)
        cached = _cached_mission_result(cached_mid, uid) if cached_mid else None
        if cached:
            kind, payload = cached
            payload = _normalize_mission_payload(
                payload, cached_mid, "lose" if kind == "lose" else "win")
            if not payload:
                payload = _mission_payload(
                    cached_mid, "lose" if kind == "lose" else "win",
                    _battle_ctx(cached_mid, "accountMission"))
            return _account_resp("lose" if kind == "lose" else "win", payload)
    # 同一次胜利可能先由 battleFinish 结算、再被 accountMission 追一次；
    # 直接回缓存结果，避免把已清空的战斗态误判成「无梯队 = 失败」。
    # 缓存按 uid+mission_id 校验；未知胜负（unknown）按胜利结果回放。
    cached = _cached_mission_result(mid, uid) if mid and simulation is None else None
    if cached:
        kind, payload = cached
        payload = _normalize_mission_payload(
            payload, mid, "lose" if kind == "lose" else "win")
        if not payload:
            payload = _mission_payload(
                mid, "lose" if kind == "lose" else "win",
                _battle_ctx(mid, "accountMission"))
        return _account_resp("lose" if kind == "lose" else "win", payload)
    if not mid:
        payload = _mission_payload(0, "lose", {})
        return _account_resp("lose", payload)
    event_routes.reported(mid, req)
    res = _mission_result(mid)
    if res:
        kind, ctx = res
    elif simulation is not None or _chapter_mission(mid):
        return {"__raw_text__": "error:202|尚未达成结算条件。"}
    elif mid in zlsr_event.SHOWS:
        return zlsr_event.ERROR
    elif mid in minigame_t2.ECHO and mid == active:
        kind, ctx = "win", _battle_ctx(mid, "echo_read")
    elif mid in minigame_t2.GROUP:
        return minigame_t2.ERROR
    elif mid in event_routes.BRANCH:
        return event_routes.ERROR
    elif mid in roast_event.MISSIONS or mid in rogue_card.MISSIONS:
        reason = "roast_incomplete" if mid in roast_event.MISSIONS else "rogue_card_incomplete"
        kind, ctx = "lose", _battle_ctx(mid, reason)
    else:
        # accountMission 只在客户端判定胜利时发送；服务端没有可判定条件
        # （win_type/win_step 未校准、或结算已被 battleFinish 做掉）时按胜利算。
        kind, ctx = "win", _battle_ctx(mid, "accountMission")
    if kind == "win":
        payload = _settle_mission_win(mid, ctx, "Mission/accountMission", draft=simulation)
    else:
        payload = _settle_mission_lose(mid, ctx, "Mission/accountMission", draft=simulation)
    return _account_resp(kind, payload)


def _remove_unit(row, kind, unit, *, lost=False):
    """撤除一支己方单位，保留这个点位与同点其它主队、支援和敌方实例。"""
    if kind == "squad_instance_id":
        row["squad_instance_ids"] = [i for i in row["squad_instance_ids"] if _fi_int(i) != unit]
    else:
        row[kind] = 0
    if kind == "team_id":
        (_BATTLE.get("team_spots") or {}).pop(str(unit), None)
        ids = _BATTLE.setdefault("lost_team_ids" if lost else "withdrawn_team_ids", [])
        if unit not in ids:
            ids.append(unit)
        return
    key, aliases = {
        "squad_instance_id": ("squad_spots", ("squad_instance_id", "squad_team_id", "id")),
        "sangvis_team_id": ("sangvis_spots", ("sangvis_team_id", "team_id")),
        "vehicle_with_user_id": ("vehicle_spots", ("vehicle_with_user_id",)),
    }[kind]
    if key in _BATTLE:
        _BATTLE[key] = [r for r in _BATTLE[key]
                        if next((_fi_int(r.get(k)) for k in aliases if r.get(k)), 0) != unit]

def _legacy_withdraw(uid, req, endpoint="Mission/withdrawTeam"):
    """旧战斗盘（无 battle_started_ns 身份）的兼容撤退：按容错键解析并摘除单位。

    main 线口径：请求键未实抓，按 {spot_id, person_type, person_id} 容错解析
    （person_type 1=梯队 / 2=融合势力 / 3=机甲）。把匹配行从 spot_act_info
    摘掉、记进 withdrawn_team_ids（reinforce 用），并同步 team_spots。
    撤掉最后一队 → 整关失败（mission_lose_result）。
    """
    from .common import _request_uint
    req = _mission_req_dict(req)
    spot = _request_uint(req, ('spot_id',), default=0)
    pid = _request_uint(req, ('person_id', 'team_id', 'sangvis_team_id',
                              'vehicle_with_user_id'), default=0, low=1)
    ptype = _request_uint(req, ('person_type',), default=0, high=3)
    explicit = [k for k in ('team_id', 'sangvis_team_id', 'vehicle_with_user_id') if k in req]
    typed = {1: 'team_id', 2: 'sangvis_team_id', 3: 'vehicle_with_user_id'}
    # The evidenced legacy spot-only form selects a normal team; if several
    # match, a position alone cannot authorize removing any of them.
    keys = (typed[ptype],) if ptype in typed else tuple(explicit) or (
        tuple(typed.values()) if pid else ('team_id',))
    rows = _BATTLE.get('spot_act_info')
    rows = rows if isinstance(rows, list) else []
    matches = []
    if (spot is not None and pid is not None and ptype is not None and (spot or pid)
            and len(explicit) <= 1 and all(k in keys for k in explicit)):
        for row in rows:
            if not isinstance(row, dict) or (spot and _mi_int(row, 'spot_id', 0) != spot):
                continue
            for key in keys:
                row_id = _mi_int(row, key, 0)
                if row_id > 0 and (not pid or row_id == pid):
                    matches.append((row, key, row_id))
    changed = []
    if len(matches) == 1:
        removed, key, row_id = matches[0]
        removed_spot = _mi_int(removed, 'spot_id', spot)
        remaining_health = _unit_spot_health(removed)
        remaining_health.pop(key, None)
        removed[key] = 0
        if not _spot_has_enemy_units(removed) and not _spot_has_friendly_residents(removed):
            rows.remove(removed)
        else:
            shared = removed.get('hp_percent') if removed.get('squad_instance_ids') else None
            _project_unit_spot_health(removed, remaining_health, shared=shared)
        if key == 'team_id':
            w = _BATTLE.setdefault('withdrawn_team_ids', [])
            if row_id not in w:
                w.append(row_id)
            (_BATTLE.get('team_spots') or {}).pop(str(row_id), None)
            contacts = _BATTLE.get('encounter_teams')
            if isinstance(contacts, dict) and contacts.get(str(removed_spot)) == row_id:
                contacts.pop(str(removed_spot), None)
        changed = _spot_change_for([removed_spot])
        _persist_battle()
    resp = {"spot_act_info": rows,
            "ap": _BATTLE.get("ap") or 0,
            "type5_score": _BATTLE.get("type5_score") or 0}
    if changed:
        resp["new_spot_change"] = changed
    return _attach_mission_result(resp, endpoint=endpoint)


def _unit_at(req, kind):
    found = []
    for row in _battle_spot_act():
        if "spot_id" in req and req["spot_id"] != _fi_int(row.get("spot_id")):
            continue
        units = (row.get("squad_instance_ids") or []) if kind == "squad_instance_id" else [row.get(kind)]
        for raw in units:
            unit = _fi_int(raw)
            if unit > 0 and all(req.get(k, unit) == unit for k in (kind, "person_id")):
                found.append((row, unit))
    return found


@_chapter_action
def _withdraw(uid, req, kind, endpoint):
    if (not _valid_combat_fields(req) or not _combat_phase(uid, req) or event_routes.stale(uid, req)
            or not any(k in req for k in ("spot_id", kind, "person_id"))
            or any(k in req and k != kind for k in (*_FIGHTERS, "squad_instance_id"))):
        return _CONTACT_ERROR
    found = _unit_at(req, kind)
    if len(found) != 1:
        return _CONTACT_ERROR
    row, unit = found[0]
    _remove_unit(row, kind, unit)
    mid = _BATTLE["mission_id"]
    _refresh_combat_cache(mid)
    _persist_battle()
    resp = _combat_state(mid)
    resp["new_spot_change"] = _spot_change_for([row["spot_id"]])
    return _attach_mission_result(resp, endpoint=endpoint)


@handler("Mission/withdrawTeam")
@_zlsr_action
@_contact_stage("player")
def mission_withdraw_team(uid, req):
    if _mi_int(_BATTLE, "battle_started_ns") > 0:
        return _withdraw(uid, req, "team_id", "Mission/withdrawTeam")
    return _legacy_withdraw(uid, req, "Mission/withdrawTeam")


@handler("Mission/withdrawSquad")
@_zlsr_action
@_contact_stage("player")
def mission_withdraw_squad(uid, req):
    if _mi_int(_BATTLE, "battle_started_ns") > 0:
        return _withdraw(uid, req, "squad_instance_id", "Mission/withdrawSquad")
    return _legacy_withdraw(uid, req, "Mission/withdrawSquad")


@handler("Mission/withdrawSangvisTeam")
@_zlsr_action
@_contact_stage("player")
def mission_withdraw_sangvis_team(uid, req):
    if _mi_int(_BATTLE, "battle_started_ns") > 0:
        return _withdraw(uid, req, "sangvis_team_id", "Mission/withdrawSangvisTeam")
    return _legacy_withdraw(uid, req, "Mission/withdrawSangvisTeam")


@handler("Mission/withdrawVehicle")
@_zlsr_action
@_contact_stage("player")
def mission_withdraw_vehicle(uid, req):
    if _mi_int(_BATTLE, "battle_started_ns") > 0:
        return _withdraw(uid, req, "vehicle_with_user_id", "Mission/withdrawVehicle")
    return _legacy_withdraw(uid, req, "Mission/withdrawVehicle")


@handler("Mission/withdrawAlly")
@_zlsr_action
def mission_withdraw_ally(uid, req):
    """友军撤退别名。友军链路由另一实现员负责：本批只回合法空响应，
    不修改 ally_instance_info / ally_move（不碰友军状态）。"""
    return {"spot_act_info": _guard_wire_rows(_battle_spot_act()),
            "ap": _BATTLE.get("ap") or 0,
            "type5_score": _BATTLE.get("type5_score") or 0}


def _apply_ally_set(req, note):
    """Mission/allyMysideSet、Mission/reinforceAllyTeam 共用记账。

    请求键（`RequestAllyReinforce::.ctor` VA 0x27d4b70 keyscan 实证）：
    ally_team_id / spot_id / myside_data（数组：id/position/edit_type/gun/
    fairy/sangvis）。旧实现完全没有这两个端点 → 客户端选完友军后请求
    落到未注册兜底，友军不落位。
    落账：`_BATTLE["mission_ally_spots"]` + `ally_instances`，实例 id 取
    spot_id（与本文件既有友军口径一致），再 `_attach_ally_spot_rows` 把
    ally_instance_ids 挂到点位行；响应回 spot_act_info + ally_instance_info。
    """
    try:
        atid = int(req.get("ally_team_id") or 0)
        sid = int(req.get("spot_id") or 0)
        iid = int(req.get("ally_instance_id") or sid or 0)
    except (TypeError, ValueError):
        atid = sid = iid = 0
    if not atid or not sid:
        print("[ally] %s rejected ally_team_id=%r spot_id=%r"
              % (note, req.get("ally_team_id"), req.get("spot_id")),
              flush=True)
        return {"spot_act_info": _guard_wire_rows(_battle_spot_act()),
                "ally_instance_info": _ally_instance_rows(),
                "ap": _BATTLE.get("ap") or 0,
                "type5_score": _BATTLE.get("type5_score") or 0}
    # 支援限流（评审修复）：mission_start 只覆盖出击入口，战斗中
    # allyMysideSet/reinforceAllyTeam 同样不能绕过 support_available。
    # 本图静态友军 / 5061 预设友军不受限；其余按 support_limit 限流。
    # 任务 id 取 combinationInfo 刚写的 deploy_mission_id 优先：部署阶段
    # 的 allyMysideSet 会早于 startMission，此时 mission_id 可能还是上一局
    # 的残留值（_finish_battle/abortMission/combinationInfo 都会清账）。
    existing = next((a for a in _BATTLE.get("ally_instances") or []
                     if _fi_int(a.get("ally_instance_id")) == iid), None)
    if existing is not None and _fi_int(existing.get("ally_team_id")) != atid:
        return _CONTACT_ERROR
    health = (battle._initial_ally_health(atid) if existing is None else
              {k: existing[k] for k in ("ally_boss_hp", "ally_enemy_hp_percent") if k in existing})
    mid = (_fi_int(_BATTLE.get("deploy_mission_id"), 0)
           or _fi_int(_BATTLE.get("mission_id"), 0))
    limit = _fi_int(_BATTLE.get("support_limit"), -1)
    if limit < 0:
        limit = _mission_support_available(mid)
    effective = limit if SUPPORT_LIMIT_STRICT else (
        0 if limit <= 0 else 10 ** 6)
    if _is_support_ally_id(atid, mid):
        accepted = list(_BATTLE.get("support_team_ids") or [])
        reason = ""
        if limit <= 0:
            reason = "support_disabled"
        elif atid not in accepted and len(accepted) >= effective:
            reason = "support_limit"
        if reason:
            print("[ally] %s 拒绝支援队 ally_team=%s reason=%s limit=%s"
                  % (note, atid, reason, limit), flush=True)
            return {"spot_act_info": _guard_wire_rows(_battle_spot_act()),
                    
                    "ally_instance_info": _ally_instance_rows(),
                    "result": False, "reason": reason,
                    "support_limit": limit,
                    "ap": _BATTLE.get("ap") or 0,
                    "type5_score": _BATTLE.get("type5_score") or 0}
        if atid not in accepted:
            accepted.append(atid)
            _BATTLE["support_team_ids"] = sorted(accepted)
    allies = _BATTLE.setdefault("mission_ally_spots", [])
    row = None
    for a in allies:
        if int(a.get("ally_instance_id") or 0) == iid:
            row = a
            break
    myside = req.get("myside_data")
    if row is None:
        row = {"ally_instance_id": iid, "ally_team_id": atid,
               "spot_id": sid, "hp_percent": 1.0, **health,
               "mission_myside_data": myside if isinstance(myside, dict)
               else {"list": myside or []}}
        allies.append(row)
    else:
        row.update({"ally_team_id": atid, "spot_id": sid})
        if isinstance(myside, dict):
            row["mission_myside_data"] = myside
    insts = _BATTLE.setdefault("ally_instances", [])
    inst = None
    for x in insts:
        if int(x.get("ally_instance_id") or 0) == iid:
            inst = x
            break
    if inst is None:
        inst = {"ally_instance_id": iid, "ally_team_id": atid,
                "spot_id": sid, "hp_percent": 1.0, **health}
        insts.append(inst)
    else:
        inst.update({"ally_team_id": atid, "spot_id": sid})
    # 友军落位 = 该点归我方：同步到 _battle_belong，否则同一响应的
    # new_spot_change 仍按旧归属表给 belong=3（客户端按它上色会把友军格
    # 画回中立/敌方），下一次 _settle_spot_capture 也会把该点当无主点。
    _battle_belong()[int(sid)] = 1
    _attach_ally_spot_rows(_BATTLE.get("spot_act_info") or [])
    # 有友军落位即视为已开战（空编队关卡靠这个判结算，见 mission_start）。
    _BATTLE["started"] = True
    _persist_battle()
    print("[ally] %s ally_team=%s spot=%s instance=%s"
          % (note, atid, sid, iid), flush=True)
    resp = {"spot_act_info": _guard_wire_rows(_battle_spot_act()),
            "ally_instance_info": _ally_instance_rows(),
            "ap": _BATTLE.get("ap") or 0,
            "type5_score": _BATTLE.get("type5_score") or 0}
    _put_spot_change(resp, [sid])
    return resp


@handler("Mission/allyMysideSet")
@_zlsr_deployment
def mission_ally_myside_set(uid, req):
    """设置友军梯队落位（URL 表 _urls_full.txt:189）。见 _apply_ally_set。"""
    return _apply_ally_set(req, "allyMysideSet")


@handler("Mission/reinforceAllyTeam")
@_zlsr_deployment
def mission_reinforce_ally_team(uid, req):
    """友军增援（URL 表 _urls_full.txt:221）。见 _apply_ally_set。"""
    return _apply_ally_set(req, "reinforceAllyTeam")


@handler("Mission/friendTeamAi")
@_zlsr_deployment
def mission_friend_team_ai(uid, req):
    """好友梯队 AI 切换（请求键 friend_team_id/ai_type，见 RequestFriendAI）。

    服务端只记下拉选择；友军/好友的实际移动在客户端本地模拟。
    回当前战场态，避免客户端因缺少响应停在旧数据上。
    """
    tid = _arg_int(req.get("friend_team_id") or req.get("ally_team_id")
                   or req.get("ally_instance_id"), 0) or 0
    ai = _arg_int(req.get("ai_type"), 0) or 0
    if tid:
        _BATTLE.setdefault("friend_team_ai", {})[str(tid)] = ai
    return {"spot_act_info": _guard_wire_rows(_battle_spot_act()),
            "ally_instance_info": _ally_instance_rows(),
            "support_team_ids": list(_BATTLE.get("support_team_ids") or []),
            "ap": _BATTLE.get("ap") or 0,
            "type5_score": _BATTLE.get("type5_score") or 0}


@handler("Mission/allyTeamAi")
@_zlsr_deployment
def mission_ally_team_ai(uid, req):
    """友军 AI 切换（请求键 ally_instance_id/ai_type，见 RequestFriendAllyTeamAI）。

    记录到 ai_overrides，供 _ally_instance_rows 之外的调试/后续回合使用。
    """
    iid = _arg_int(req.get("ally_instance_id"), 0) or 0
    ai = _arg_int(req.get("ai_type"), 0) or 0
    if iid:
        _BATTLE.setdefault("ally_ai_overrides", {})[str(iid)] = ai
        for x in _BATTLE.get("ally_instances") or []:
            if int(x.get("ally_instance_id") or 0) == iid:
                x["ai_type"] = ai
    return {"spot_act_info": _guard_wire_rows(_battle_spot_act()),
            "ally_instance_info": _ally_instance_rows(),
            "ap": _BATTLE.get("ap") or 0,
            "type5_score": _BATTLE.get("type5_score") or 0}


def _friend_team_entry(req):
    """在本次支援落位表里找请求指向的支援队（instance id 或 team id）。"""
    keys = []
    for k in ("friend_team_id", "ally_instance_id", "ally_team_id",
              "team_id", "person_id"):
        v = _arg_int(req.get(k), 0) or 0
        if v:
            keys.append(v)
    for a in _BATTLE.get("mission_ally_spots") or []:
        iid = _arg_int(a.get("ally_instance_id") or a.get("spot_id"), 0) or 0
        atid = _arg_int(a.get("ally_team_id"), 0) or 0
        if (iid and iid in keys) or (atid and atid in keys):
            return a
    return None


def _move_support_instance(iid, to_spot):
    """把支援队实例从原点位行挪到目标点位行（同步 spot_act_info）。"""
    iid = _arg_int(iid, 0) or 0
    to_spot = _arg_int(to_spot, 0) or 0
    rows = _BATTLE.get("spot_act_info") or []
    if not iid or not to_spot or not rows:
        return False
    by_spot = {_arg_int(r.get("spot_id"), 0): r for r in rows}
    from . import battle
    mid = _BATTLE.get("mission_id")
    raw = _map_spot_routes(mid)
    src = next((k for k, r in by_spot.items() if iid in (r.get("ally_instance_ids") or [])), 0)
    if to_spot not in by_spot or to_spot not in battle._guard_routes(mid, raw, set(raw), 3).get(src, ()):
        return False
    for r in rows:
        ids = [x for x in (r.get("ally_instance_ids") or [])
               if _arg_int(x, 0) != iid]
        if ids != (r.get("ally_instance_ids") or []):
            r["ally_instance_ids"] = ids
    target = by_spot.get(to_spot)
    if target is None:
        return False
    ids = list(target.get("ally_instance_ids") or [])
    if iid not in ids:
        ids.append(iid)
    target["ally_instance_ids"] = ids
    target["belong"] = 1
    return True


@handler("Mission/friendTeamMove")
@_zlsr_action
@_contact_stage("player")
def mission_friend_team_move(uid, req):
    """好友/支援梯队移动（真包键 friend_team_id + to_spot_id）。

    支援队与我方梯队不同：它不在 spot_act_info 的 team_id 上，而是以
    ally_instance_ids 挂在点位上（见 _attach_ally_spot_rows）。这里同步
    挪动该实例并回当前战场态，客户端本地 AI 的表现也随之对齐。
    """
    to = _arg_int(req.get("to_spot_id") or req.get("target_spot_id")
                  or req.get("spot_id"), 0) or 0
    entry = _friend_team_entry(req)
    if entry and to:
        iid = _arg_int(entry.get("ally_instance_id")
                       or entry.get("spot_id"), 0) or 0
        if _move_support_instance(iid, to):
            entry["spot_id"] = to
            _BATTLE.setdefault("friend_team_spots", {})[str(iid)] = to
            _persist_battle()
            print("[friend] friendTeamMove iid=%s -> spot=%s" % (iid, to),
                  flush=True)
    return {"spot_act_info": _guard_wire_rows(_battle_spot_act()),
            "ally_instance_info": _ally_instance_rows(),
            "ap": _BATTLE.get("ap") or 0,
            "type5_score": _BATTLE.get("type5_score") or 0}


@handler("Mission/friendTeamTurn")
@_zlsr_deployment
def mission_friend_team_turn(uid, req):
    """好友梯队回合推进（URL 表有该动作，无独立响应契约）。

    好友 AI 在客户端本地模拟；服务端只回当前战场态（含支援实例），
    不推进我方回合号/AP（那些由 Mission/startTurn 负责）。
    """
    return {"spot_act_info": _guard_wire_rows(_battle_spot_act()),
            "ally_instance_info": _ally_instance_rows(),
            "turn": _BATTLE.get("turn") or 1,
            "ap": _BATTLE.get("ap") or 0,
            "type5_score": _BATTLE.get("type5_score") or 0}


def _reinforce_team_row_template(mid, sid, tpl=None):
    """增援梯队新 spot_act_info 行：结构同 _spot_act_rows/startMission 行。

    tpl = 同点位已有行时按它拷贝（保留点位自身信息如 hostage_*），随后把
    队伍/敌对字段统一按规格归零（增援落点是己方已占机场/指挥部）。
    """
    row = dict(tpl) if isinstance(tpl, dict) else {}
    row.pop("unit_hp_percent", None)
    row.pop("resident_hp_projection", None)
    row.update({
        "spot_id": int(sid),
        "team_id": 0,
        "sangvis_team_id": 0,
        "vehicle_with_user_id": 0,
        "enemy_team_id": 0,
        "enemy_instance_id": 0,
        "boss_hp": 0,
        "enemy_hp_percent": 0.0,
        "enemy_ai": 0,
        "enemy_ai_para": "",
        "supply_count": 0,
        "fix_count": 0,
        "hp_percent": 0.0,
        "if_random": _spot_if_random(mid, sid),
        "ally_instance_ids": [],
        "squad_instance_ids": [],
        "seed": _battle_seed(),
    })
    for key, val in (_spot_hostage_fields(mid, sid) or {}).items():
        row.setdefault(key, val)
    return row


def _reinforce_register_team(tid, sid):
    """把增援梯队登记进 _BATTLE 运行态（不手工改 L1 玩家数据）。

    落位行优先级：
      1. 复用同 team_id 行（优先无敌方字段行；敌我同点碰撞行保留敌守军
         字段，重复请求幂等，且避免同点残留两条 team_id=tid 重复队行）；
      2. 复用该点 team_id==0 且无其它己方单位（铁血/机甲/友军/小队）**且无敌方
         字段**、belong==1 的空行（与模板同口径归零残留敌方字段）；
      3. 该点已有其它队伍行 → 复制模板行追加（**不删原行**）。
    落点必须是 5002 可部署点，且权威归属为我方；点位行的旧蓝标志不能
    覆盖运行时归属。新建梯队行还要求落点无敌；已存在的同点碰撞行可以修复
    位置账本，但不移除敌军、不补给。
    写入 team_id=tid / belong=1，同步 _battle_belong()[sid]=1 与
    team_spots[str(tid)]=sid（并把该 tid 在其它点位的旧行清空，避免同队两点
    并存）；调用方随后 _supply_deployed_teams([tid]) + _persist_battle()。
    """
    tid = _arg_int(tid, 0) or 0
    sid = _arg_int(sid, 0) or 0
    if tid <= 0 or sid <= 0:
        return False
    raw_rows = _BATTLE.get("spot_act_info")
    rows = raw_rows if isinstance(raw_rows, list) else []
    mid = _mi_int(_BATTLE, "mission_id", 0)
    if not any(int(row[0]) == sid and int(row[2]) in BATTLE_AP_SPOT_TYPES
               for row in _map_spots(mid)):
        return False
    same = [r for r in rows if isinstance(r, dict)
            and _mi_int(r, "spot_id", 0) == sid]
    if (any(_spot_has_enemy_units(r) for r in same)
            and not any(_mi_int(r, "team_id", 0) == tid for r in same)):
        return False
    bel = _battle_belong(write=False)
    if _spot_row_belong(bel.get(sid, 0)) != 1:
        # 只打印拒绝诊断，不写 l1.changes.log（数据零改动时不留多余文件写入）。
        print("[battle] reinforceTeam rejected: spot=%s not owned belong=%r "
              "team=%s" % (sid, bel.get(sid), tid), flush=True)
        return False
    if rows is not raw_rows:
        _BATTLE["spot_act_info"] = rows
    bel = _battle_belong()
    target = None
    empty_pick = False
    # 1) 同 team_id 行优先复用（幂等；避免同点同时存在 team_id=tid 行与
    # team_id==0 空行时先占空行、留下两条 team_id=tid 重复队行——teamMove
    # 只搬第一条，原位残留幽灵队行且 _battle_ap_max 多算 AP，2026-12-22 复核）。
    for r in same:
        if (_mi_int(r, "team_id", 0) == tid
                and not _mi_int(r, "enemy_team_id", 0)
                and not _mi_int(r, "enemy_instance_id", 0)):
            target = r
            break
    # 1b) 同 team_id 但带敌方字段（敌我同点碰撞行）：也复用，避免重复追加
    # 出两条 team_id=tid 行（teamMove 只搬第一条会残留重复队行）。
    if target is None:
        for r in same:
            if _mi_int(r, "team_id", 0) == tid:
                target = r
                break
    existing_team = target is not None
    # 2) 空行复用：team_id==0 且没有其它己方单位/敌方字段，belong=1
    if target is None:
        for r in same:
            if _mi_int(r, "team_id", 0):
                continue
            if (_mi_int(r, "sangvis_team_id", 0)
                    or _mi_int(r, "vehicle_with_user_id", 0)
                    or _mi_int(r, "enemy_team_id", 0)
                    or _mi_int(r, "enemy_instance_id", 0)
                    or (r.get("ally_instance_ids") or [])
                    or (r.get("squad_instance_ids") or [])):
                continue
            if _spot_row_belong(r.get("belong")) != 1:
                continue
            target = r
            empty_pick = True
            break
    # 3) 同点有其它队伍行：复制模板行，原行保留不动
    if target is None:
        target = _reinforce_team_row_template(
            mid, sid, same[0] if same else None)
        target["team_id"] = tid
        rows.append(target)
    else:
        target["spot_id"] = sid
        target["team_id"] = tid
        target.setdefault("sangvis_team_id", 0)
        target.setdefault("vehicle_with_user_id", 0)
        target.setdefault("enemy_team_id", 0)
        target.setdefault("enemy_instance_id", 0)
        target.setdefault("boss_hp", 0)
        target.setdefault("enemy_hp_percent", 0.0)
        target.setdefault("enemy_ai", 0)
        target.setdefault("enemy_ai_para", "")
        target.setdefault("supply_count", 0)
        target.setdefault("fix_count", 0)
        target.setdefault("if_random", _spot_if_random(mid, sid))
        target.setdefault("ally_instance_ids", [])
        target.setdefault("squad_instance_ids", [])
        target.setdefault("seed", _battle_seed())
        # 空行复用与模板同口径归零残留敌方字段（2026-12-22 复核：旧实现只
        # setdefault，enemy_ai/enemy_ai_para/boss_hp/enemy_hp_percent/
        # supply_count/fix_count 原样残留）；敌我同点碰撞行保留敌守军字段，
        # 包括妖精攻击后与 enemy_hp_percent 同步的 hp_percent。
        has_enemy_units = (_mi_int(target, "enemy_team_id", 0)
                           or _mi_int(target, "enemy_instance_id", 0))
        if empty_pick:
            target["enemy_team_id"] = 0
            target["enemy_instance_id"] = 0
            target["boss_hp"] = 0
            target["enemy_hp_percent"] = 0.0
            target["enemy_ai"] = 0
            target["enemy_ai_para"] = ""
            target["supply_count"] = 0
            target["fix_count"] = 0
        elif not has_enemy_units:
            target["boss_hp"] = 0
            target["enemy_hp_percent"] = 0.0
            target["enemy_ai"] = 0
            target["enemy_ai_para"] = ""
        if empty_pick:
            # hp_percent 随梯队移动；重放已有队行不得重置。
            target["hp_percent"] = 0.0
            target.pop("unit_hp_percent", None)
            target.pop("resident_hp_projection", None)
    # 同队只留一行；只迁移该队的已知血量，不清掉留守单位或守军的投影。
    locations = _BATTLE.get('team_spots')
    previous = _mi_int(locations, str(tid), 0) if isinstance(locations, dict) else 0
    transferred = False
    for r in rows:
        if r is target or not isinstance(r, dict) or _mi_int(r, 'team_id', 0) != tid:
            continue
        health = _unit_spot_health(r)
        team_hp = health.pop('team_id', None)
        r['team_id'] = 0
        if not existing_team and team_hp is not None and (not transferred or _mi_int(r, 'spot_id', 0) == previous):
            _project_unit_spot_health(target, {'team_id': team_hp})
            transferred = True
        shared = None
        if r.get('squad_instance_ids') or not health:
            shared = r.get('hp_percent') if _spot_has_friendly_residents(r) else 0.0
        _project_unit_spot_health(r, health, shared=shared)
    target["belong"] = 1
    bel[sid] = 1
    ts = _BATTLE.get("team_spots")
    if not isinstance(ts, dict):
        ts = {}
        _BATTLE["team_spots"] = ts
    ts[str(tid)] = sid
    if not _mi_int(_BATTLE, "spot_id", 0):
        _BATTLE["spot_id"] = sid
    print("[battle] reinforceTeam team=%s -> spot=%s" % (tid, sid),
          flush=True)
    return True


def _reinforce_has_formation(d, tid, *, preflight_supply=False):
    from .shop import MAX_LIMIT_CAPS

    ui = d.get("user_info")
    slot_limit = _battle_formation_id(ui.get("maxteam")) if isinstance(ui, dict) else 0
    if not 0 < tid <= min(slot_limit, int(MAX_LIMIT_CAPS["maxteam"])):
        return False
    guns = _deployed_gun_rows(d, {tid})
    if not _has_deployed_formation(guns):
        return False
    if preflight_supply:
        # 在战斗登记提交前，按实际写入规则解析所命中的弹粮，不修改 L1。
        _deployment_supply_updates(guns)
    return True


def _reinforcement_intent(pending):
    if not isinstance(pending, dict):
        return 0, 0, 'invalid marker'
    tid = _battle_formation_id(pending.get('team_id'))
    sid = _battle_formation_id(pending.get('spot_id'))
    if not tid or type(pending.get('supply')) is not bool:
        return tid, sid, 'unknown team or supply intent'
    spots = _BATTLE.get('team_spots')
    registered = _battle_formation_id(spots.get(str(tid))) if isinstance(spots, dict) else 0
    rows = _BATTLE.get('spot_act_info')
    matches = [_battle_formation_id(r.get('spot_id')) for r in (rows if isinstance(rows, list) else [])
               if isinstance(r, dict) and _battle_formation_id(r.get('team_id')) == tid]
    if not registered or matches != [registered] or ('spot_id' in pending and sid != registered):
        return tid, sid, 'registration does not identify a single spot'
    # 旧记录如果只缺 spot_id，可以用相符的坐标账与唯一队伍行恢复。
    return tid, registered, ''


def _complete_reinforcement():
    """完成已提交登记；无法验证的意图留痕，不猜补给也不擅删已提交队伍。"""
    if 'reinforcement_pending' not in _BATTLE:
        return
    pending = _BATTLE['reinforcement_pending']
    tid, sid, problem = _reinforcement_intent(pending)
    old_rows = _BATTLE.get('spot_act_info')
    rows, invalid = _battle_mirror_rows(old_rows)
    # 仅隔离不能形成有效点位的旧行；保留原行与索引供恢复。意图仍按原
    # 坐标账本和原行核验，不因过滤坏行把歧义登记提升为已验证补给。
    old_moves = _BATTLE.get('move_log', [])
    moves, invalid_moves = _battle_mirror_moves(old_moves)
    rec = _battle_l1_record(spot_rows=rows, move_rows=moves)
    # 先发布战斗登记和待补给意图，再改 L1。补给是归位而非累加；若 L1 已换盘
    # 但未能清标记（甚至日志失败），重新读取 L1 后满值时不会再次写补给。
    # common.dispatch 在后续 Mission 请求消费战斗状态前先补完此事务。
    if not problem and pending['supply']:
        if _has_deployed_formation(_deployed_gun_rows(state.load(), {tid})):
            _supply_deployed_teams([tid])
        else:
            problem = 'formation missing at recovery'
    if state.load().get('mission_act_info') != rec:
        state.mutate(lambda d: d.__setitem__('mission_act_info', rec),
                     'battle: reinforce team %s at %s' % (tid, sid))
    issues_key = 'reinforcement_recovery_issues'
    old_issues = _BATTLE.get(issues_key)
    had_issues = issues_key in _BATTLE
    if problem or invalid or invalid_moves:
        issues = old_issues if isinstance(old_issues, list) else []
        issue = {'pending': pending, 'reason': problem or (
            'invalid mirror spot rows' if invalid else 'invalid mirror move rows')}
        if invalid:
            issue['spot_rows'] = invalid
            _BATTLE['spot_act_info'] = rows
        if invalid_moves:
            issue['move_rows'] = invalid_moves
            _BATTLE['move_log'] = moves
        _BATTLE[issues_key] = [*issues, issue]
    _BATTLE.pop('reinforcement_pending')
    try:
        _save_battle_state(strict=True)
    except (OSError, ValueError, TypeError):
        _BATTLE['reinforcement_pending'] = pending
        if invalid:
            _BATTLE['spot_act_info'] = old_rows
        if invalid_moves:
            _BATTLE['move_log'] = old_moves
        if had_issues:
            _BATTLE[issues_key] = old_issues
        else:
            _BATTLE.pop(issues_key, None)
        raise
    if problem:
        print('[battle] reinforceTeam legacy intent quarantined: %s' % problem, flush=True)
    if invalid:
        print('[battle] reinforceTeam legacy mirror rows quarantined: %s' % len(invalid), flush=True)


def _reinforce_save_error(exc):
    print('[battle] reinforceTeam save failed: %s' % exc, flush=True)
    return {'__raw_text__': 'error:202|增援保存失败，请重试。'}


def _reinforce_team_state(tid, sid, register=False):
    """增援族共用回包；register=True 才把枪队写进点位行 / team_spots。"""
    tid = _arg_int(tid, 0) or 0
    sid = _arg_int(sid, 0) or 0
    # 和敌回合使用同一可重入锁：先查位置/编成，再登记、补给、持久化。
    with state._lock:
        withdrawn = {state._int_or_zero(x) for x in _BATTLE.get("withdrawn_team_ids") or []}
        if tid and tid in withdrawn:
            return {}
        if register and tid > 0 and sid > 0 and _BATTLE.get("mission_id"):
            lost = {state._int_or_zero(x) for x in _BATTLE.get('lost_team_ids') or []}
            if tid in lost:
                return {}
            try:
                _complete_reinforcement()
            except (OSError, ValueError, TypeError) as exc:
                return _reinforce_save_error(exc)
            spots = _BATTLE.get('team_spots')
            active = _mi_int(spots, str(tid), 0) if isinstance(spots, dict) else 0
            try:
                rows, invalid = _battle_mirror_rows(_BATTLE.get('spot_act_info'))
                if invalid:
                    raise ValueError('invalid mirror spot rows at %s' % [r['index'] for r in invalid])
                old_moves = _BATTLE.get('move_log', [])
                _, invalid_moves = _battle_mirror_moves(old_moves)
                if invalid_moves:
                    from .battle import _load_battle_state

                    source = _load_battle_state.move_log_source
                    battle_key = tuple(_BATTLE.get(k) for k in ('uid', 'mission_id', 'seed', 'battle_started_ns'))
                    if (not source or source[0] != battle_key or source[1] is not old_moves
                            or _battle_mirror_moves(source[2])[1] != invalid_moves):
                        raise ValueError('invalid mirror move record')
                    # 已从盘恢复的坏行不参与镜像；可保留后来新增的合法移动。
                    # 登记前仍不改内存、战斗盘或补给。
            except ValueError as exc:
                return _reinforce_save_error(exc)
            active_rows = [r for r in rows if _mi_int(r, 'team_id', 0) == tid]
            # 两字段请求不能跨点拉回已部署梯队；同点账本或实体缺失可修复。
            fresh = not active and not active_rows
            repair = (active in (0, sid) and (active or active_rows)
                      and all(_mi_int(row, 'spot_id', 0) == sid for row in active_rows)
                      and (active != sid or len(active_rows) != 1
                           or _spot_row_belong(active_rows[0].get('belong')) != 1))
            if fresh or repair:
                try:
                    eligible = _reinforce_has_formation(state.load(), tid, preflight_supply=fresh)
                except (OSError, ValueError, TypeError) as exc:
                    return _reinforce_save_error(exc)
            else:
                eligible = False
            if eligible:
                before = deepcopy(_BATTLE)
                if 'move_log' in before:
                    # 登记不改历史移动；回滚也须保留盘载对象及其来源。
                    before['move_log'] = old_moves
                if _reinforce_register_team(tid, sid):
                    _BATTLE['reinforcement_pending'] = {'team_id': tid, 'spot_id': sid, 'supply': fresh}
                    try:
                        _battle_l1_record(diagnose=False)
                        _persist_battle(l1_mirror=False)
                    except (OSError, ValueError, TypeError) as exc:
                        _BATTLE.clear()
                        _BATTLE.update(before)
                        return _reinforce_save_error(exc)
                    try:
                        _complete_reinforcement()
                    except (OSError, ValueError, TypeError) as exc:
                        return _reinforce_save_error(exc)
        # 网关在锁外序列化；点位行和嵌套列表必须与标量字段来自同一时点。
        return {"spot_act_info": deepcopy(_battle_spot_act()),
                "ap": _BATTLE.get("ap") or 0,
                "type5_score": _BATTLE.get("type5_score") or 0}


@handler("Mission/reinforceTeam")
@_zlsr_action
@_contact_stage("player")
def mission_reinforce_team(uid, req):
    """增援梯队（真实请求实抓：{"spot_id":<点>, "team_id":<队号>}）。

    新战局（带 battle_started_ns 身份）走 _deploy_team：严格部署校验、
    MissionAction.ap 扣减、mission_act_info/生涯联写；
    旧战斗盘走 main 的 _reinforce_team_state：登记 spot_act_info 行 /
    team_spots / belong、镜像预检、补给 pending 事务与故障恢复，拒绝已撤退
    或已损失梯队（返回 {}）。两种口径都保持响应形状
    spot_act_info / ap / type5_score。
    """
    if _mi_int(_BATTLE, "battle_started_ns") > 0:
        try:
            return _deploy_team(uid, req)
        except OSError:
            return {"__raw_text__": "error:202|部署保存失败，请重试。"}
    req = _mission_req_dict(req)
    from .common import _request_uint
    tid = _request_uint(req, ('team_id', 'person_id'), low=1)
    sid = _request_uint(req, ('spot_id', 'spot'), low=1)
    if tid is None or sid is None:
        # 无效点位/队号仍要保留已识别的 tid 走撤退表判定（HEAD 口径：
        # 已撤退梯队一律 {}），但绝不登记点位；不能把合法 tid 一并清零。
        return _reinforce_team_state(tid or 0, 0, register=False)
    return _reinforce_team_state(tid, sid, register=True)


def _deploy_team(uid, req):
    """506 RequestReinforceHandle 回包写回 MissionAction.ap：仅战中新落位扣一点。

    新战局（battle_started_ns 身份）的增援口径：严格请求/归属/编成校验，
    成功后走 main 的登记 + 补给 pending 事务（镜像预检、AP 扣减、
    mission_act_info 与生涯联写）；保存失败保留 pending 供恢复。
    """
    from . import battle
    denied = {"__raw_text__": "error:202|当前无法部署该梯队。"}
    if not isinstance(req, dict):
        return denied
    raw = req.get("team_id", req.get("person_id"))
    spot = req.get("spot_id")
    if (any(type(v) not in (int, str) or not re.fullmatch(r"[1-9][0-9]{0,8}", str(v))
            for v in (raw, spot))
            or str(req.get("person_id", raw)) != str(raw)
            or str(req.get("person_type", 1)) != "1" or "friend_team_id" in req):
        return denied
    tid, sid = int(raw), int(spot)
    mid = _mi_int(_BATTLE, "mission_id")
    if (not mid or not _BATTLE.get("started") or str(uid) != _BATTLE.get("uid")
            or _mi_int(_BATTLE, "turn_ended")
            or any(str(req[k]) != str(_BATTLE.get(k)) for k in
                   ("mission_id", "turn", "seed", "battle_started_ns") if k in req)
            or any(_fi_int(x) == tid for k in ("withdrawn_team_ids", "lost_team_ids")
                   for x in _BATTLE.get(k) or [])):
        return denied
    with state._lock:
        try:
            _complete_reinforcement()
        except (OSError, ValueError, TypeError) as exc:
            return _reinforce_save_error(exc)
        try:
            _, invalid = _battle_mirror_rows(_BATTLE.get("spot_act_info"))
            if invalid:
                raise ValueError("invalid mirror spot rows at %s" % [r["index"] for r in invalid])
            old_moves = _BATTLE.get("move_log", [])
            _, invalid_moves = _battle_mirror_moves(old_moves)
            if invalid_moves:
                from .battle import _load_battle_state

                source = _load_battle_state.move_log_source
                battle_key = tuple(_BATTLE.get(k) for k in ("uid", "mission_id", "seed", "battle_started_ns"))
                if (not source or source[0] != battle_key or source[1] is not old_moves
                        or _battle_mirror_moves(source[2])[1] != invalid_moves):
                    raise ValueError("invalid mirror move record")
        except ValueError as exc:
            return _reinforce_save_error(exc)
        raw_rows = _BATTLE.get("spot_act_info")
        rows = deepcopy(raw_rows) if isinstance(raw_rows, list) else []
        try:
            rows = battle._merge_spot_rows(rows)
        except (ValueError, TypeError, AttributeError):
            return denied
        found = [r for r in rows if isinstance(r, dict) and _mi_int(r, "spot_id") == sid]
        if len(found) > 1 or any(isinstance(r, dict) and _mi_int(r, "team_id") == tid
                                 and _mi_int(r, "spot_id") != sid for r in rows):
            return denied
        dest = found[0] if found else {}
        if _mi_int(dest, "team_id") == tid:
            return _mission_fix_state_resp()
        if str(tid) in (_BATTLE.get("team_spots") or {}):
            return denied
        if _mi_int(_BATTLE, "ap") < 1:
            return {"__raw_text__": "error:202|行动点数不足。"}
        owner = _BATTLE.get("belong") or {}
        if (battle._spot_has_friendly_units(dest) or _mi_int(dest, "enemy_team_id")
                or _mi_int(dest, "enemy_instance_id") or dest.get("squad_instance_ids")
                or not any(_fi_int(s) == sid and _fi_int(typ) in battle.BATTLE_AP_SPOT_TYPES
                           and _fi_int(owner.get(sid, owner.get(str(sid), bel))) == 1
                           for s, bel, typ, *_ in _map_spots(mid))):
            return denied
        draft = state.load()
        if str(state.ui(draft).get("id")) != str(uid):
            return denied
        guns = _deployed_gun_rows(draft, {tid})
        if not _has_deployed_formation(guns):
            return denied
        try:
            if _battle_formation_id((state.ui(draft) or {}).get("maxteam")):
                if not _reinforce_has_formation(draft, tid, preflight_supply=True):
                    return denied
            else:
                # 新战局最小档无 maxteam 字段时仍按实际编成/弹粮校验。
                _deployment_supply_updates(guns)
        except (OSError, ValueError, TypeError) as exc:
            return _reinforce_save_error(exc)
        before = deepcopy(_BATTLE)
        if "move_log" in before:
            before["move_log"] = old_moves
        try:
            if not _reinforce_register_team(tid, sid):
                _BATTLE.clear()
                _BATTLE.update(before)
                return denied
            _BATTLE["ap"] = int(_mi_int(_BATTLE, "ap")) - 1
            _BATTLE["reinforcement_pending"] = {"team_id": tid, "spot_id": sid, "supply": True}
            _battle_l1_record(diagnose=False)
            _persist_battle(l1_mirror=False)
        except (OSError, ValueError, TypeError) as exc:
            _BATTLE.clear()
            _BATTLE.update(before)
            return _reinforce_save_error(exc)
        try:
            _complete_reinforcement()
        except (OSError, ValueError, TypeError) as exc:
            return _reinforce_save_error(exc)
        try:
            _career_deployed(mid, _BATTLE.get("spot_act_info") or [])
        except (OSError, ValueError, TypeError) as exc:
            return _reinforce_save_error(exc)
    return _mission_fix_state_resp()


@_zlsr_action
def _reinforce_auxiliary(uid, req):
    """其他兵种仅取战场态。禁止通过同号小队或混入的 team_id 免费落下枪队。"""
    if not _BATTLE.get("mission_id") or str(uid) != _BATTLE.get("uid"):
        return {}
    if "friend_team_id" in req:
        # 兼容原先仅复取现有队伍状态的请求，不在好友接口新建普通梯队。
        tid = _fi_int(req.get("team_id") or req.get("person_id"))
        sid = _mi_int(req, "spot_id")
        if tid > 0 and sid > 0 and (_BATTLE.get("team_spots") or {}).get(str(tid)) == sid:
            return _mission_fix_state_resp()
    elif _mi_int(req, "squad") > 0 and _mi_int(req, "spot") > 0:
        return _mission_fix_state_resp()
    return {}


def _reinforce_friend_team_guns(req):
    """`Mission/reinforceFriendTeam` 响应根上的 `guns` 行（好友队成员）。

    为什么必须有（2026-11-05 运行时反汇编 + 实机 logcat 定案）：
    `DeploymentTeamInfoController::RequestReinforceHandle`(0x2265ae8) 里唯一
    往 `Friend+0x78` 的 `GF.Battle.Team` 加枪的是 0x2266238 起的 guns 循环
    （Contains guns → 0x22662c0 逐元素 get_Item → 0x22663a4 `Gun::.ctor
    (jsonGun, equips, editPlayerEquip=false, allyGunInfo=null)` →
    0x2266414 `ldr x19,[Friend+0x78]` → 0x2266440 虚调用 `Team.Add`）。
    本次响应缺 guns 时 Team 是空的，随后 `CreateTeam(..., friendlyTeam, ...)`
    的 0x208be90-0x208bea4 `BaseTeam.get_Item(0)` 回 null，在 0x208d480 的
    空检查桩抛 NullReferenceException（docs/shots_r31/
    r31_logcat_after_deploy.txt:9857/9868/9879）。

    行的来源与 `Friend/teamGuns` 同源：`_friend_team_gun_rows` 保证 location
    1..5 五行、id = 780000000+fuid*10+(group-1)*5+(slot-1)，本次实抓请求的
    `friend_gunids` 正是 [796282810..814]（requests.log:217404）。id 与请求
    完全一致时按请求顺序回；不一致时仍回补位行（客户端不拿请求 id 做匹配，
    只逐行 ctor+Add，见 RequestReinforceHandle 无 friend_gunids 字面量）。

    只处理 group_id=1 的**枪队**请求；2=铁血队由
    `_reinforce_friend_team_sangvis` 处理（根键 sangvises/sangvis_chips 的
    读取点见该函数 docstring：0x2266c88/0x2266d6c）。铁血响应不能带
    guns（RequestReinforceHandle 0x2266228 会先按枪队再 Add 一遍）。
    equip1..4 是 Gun::.ctor 的 Contains 可选键，且本响应未下发根 `equips`，
    故剔除，避免引用未下发的装备数据。
    """
    ftid = _arg_int(req.get("friend_team_id"), 0) or 0
    fuid = -ftid if ftid < 0 else ftid
    group = _arg_int(req.get("group_id"), 1) or 1
    if not fuid or group != 1:
        return []
    # `_friend_team_gun_rows` 在 fr 无 uid 时直接 return []（见该函数首行），
    # 所以 uid 查不到时显式给一个只带 uid 的壳。
    fr = _friend_by_uid(fuid) or {"uid": fuid}
    # min_level=2：好友没有真实枪行时这里仍会补位，但补位行不得带
    # gun_level=1（用户反馈的「1 级假人形」）。纯铁血好友正常走
    # friend_sangvisids 分支，本函数只是兜底；兜底时也不能出 1 级。
    rows = _friend_team_gun_rows(fr, 1, _player_gun_pool(state.load()),
                                 min_level=2)
    want = [int(x) for x in (req.get("friend_gunids") or [])
            if str(x).lstrip("-").isdigit()]
    if want and {r["id"] for r in rows} == set(want):
        by_id = {r["id"]: r for r in rows}
        rows = [by_id[i] for i in want]
    out = []
    for r in rows:
        r = dict(r)
        for k in ("equip1", "equip2", "equip3", "equip4"):
            r.pop(k, None)
        out.append(r)
    return out


def _reinforce_friend_team_sangvis(req, ids):
    """`Mission/reinforceFriendTeam` 的铁血分支根键 `sangvises`/`sangvis_chips`。

    为什么是这个 schema（DeploymentTeamInfoController::RequestReinforceHandle
    0x2265ae8，本地 arm64-v8a_libil2cpp.so + symmap 可复核；2026-11-05 运行时
    反汇编的同一份函数）：
      · 0x2266228 Contains("guns") 在函数最前面处理枪队 —— 所以铁血响应
        **不能**带 guns，否则客户端会把同一批队员再按 Gun::.ctor/Team.Add
        加一遍。
      · 0x2266d5c/0x2266d6c Contains("sangvises")：命中后 0x2266d8c
        `SangvisTeam::.ctor` 建队，0x2266ddc `get_Keys` 遍历**对象键**，
        0x2266eb0 `SangvisGun::.ctor` 逐行构造，0x22671b8/0x2267204
        `Team.Add`。因此 sangvises 必须是 `{id: row}` 的对象，不是数组。
      · 0x2266c78/0x2266c88 根键 `sangvis_chips` 是**数组**，逐元素
        `SangvisChipData::.ctor`(0x32157dc)；chips 取自行内 sangvis_chips
        （chip_id/sangvis_with_user_id/sangvis_with_friend_id/chip_slot/
        dev_time 六键，见 _friend_sangvis_row）。
      · 0x2266854 Contains("sangvisteam") 不命中就跳到 0x2266c40，站位键
        可暂不发送；行内 location/position 仍原样透传。
      · 0x2266d70 的 tbz 在 sangvises 缺失时跳到 0x2267268，**跳过**建队
        和 `str <Team>,[Friend+0x60]`（该 store 只在 0x2266da4，位于
        Contains 命中分支内）。所以空响应不会清掉 InitFriend 已选好的
        SangvisTeam；后续 0x2267418 还有空队检查。这是「匹配不到就不发
        假枪」的依据。

    数据只取 friends.json 的 sangvis_info（真实行）。请求 id 来自
    `RequestReinforce::.ctor` 0x281e614-0x281e634 的 friend_sangvisids，
    正常与 teamGuns 下发的 id 一致；stale 时回退同 group 的真实行，仍为空
    就回 {}（绝不发 id>=780000000 的补位行）。
    """
    ftid = _arg_int(req.get("friend_team_id"), 0) or 0
    fuid = -ftid if ftid < 0 else ftid
    group = _arg_int(req.get("group_id"), 1) or 1
    if not fuid:
        return {}
    # `_friend_team_sangvis_rows` 在 fr 无 uid 时返回 []（见该函数首行），
    # 所以 uid 查不到时显式给一个只带 uid 的壳。
    fr = _friend_by_uid(fuid) or {"uid": fuid}
    rows = _friend_team_sangvis_rows(fr)
    wanted = [_fi_int(i, 0) for i in (ids or [])]
    # 同一铁血实例在昼/夜两组各有一行，id 完全相同（friends.json 实测 69 个
    # id 跨 group 重复，分属 20 个好友）。只按 id 建索引会让 group=1 的请求
    # 取到 group=2 的行：location 撞车后客户端
    # `SangvisTeam::AddSangvisGun`(0x28a8418 取 get_Item(location)，已占用
    # 走 0x28a8664 LogError 后 return) 会丢掉重复 location 的成员，昼战部署
    # 少人。所以先按 (group, id) 精确取，取不到才退回本组自己的行。
    by_gid = {}
    for r in rows:
        by_gid.setdefault((_fi_int(r.get("group_id"), 2), r["id"]), r)
    grp_rows = [r for r in rows if _fi_int(r.get("group_id"), 2) == group]
    want_set = set(wanted)
    picked = [by_gid[(group, i)] for i in wanted if (group, i) in by_gid]
    if not picked:
        # stale id：请求带的是本组确实拥有的实例 id 之外的东西时，仍给本组
        # 的全部真实行（不回另一组的行）。
        picked = [r for r in grp_rows if r["id"] in want_set]
    if not picked:
        picked = grp_rows
    if not picked:
        # 本组没有任何真实行（如 4056640 只有昼战铁血行）：回 {}。客户端
        # 0x2266d70 的 tbz 在 sangvises 缺失时跳过建队、也不清掉 InitFriend
        # 已选好的队，这比把另一组的行塞进本组造成 location 重复更安全。
        return {}
    seen = set()
    picked = [r for r in picked
              if not (r["id"] in seen or seen.add(r["id"]))]
    chips = [c for r in picked for c in (r.get("sangvis_chips") or [])
             if isinstance(c, dict)]
    out = {"sangvises": {str(r["id"]): r for r in picked}}
    if chips:
        out["sangvis_chips"] = chips
    return out


# 好友支援梯队每日上限（客户端 DeploymentTeamInfoController 的面板里
# `support_daily_limit` 配置值是 20，与官方一致）。
BORROW_TEAM_DAILY_LIMIT = 20


def _bump_borrow_team_today(req):
    """好友支援梯队上场后自增当日计数（面板「本日已使用支援次数 N/20」）。

    客户端口径（2026-11-05 运行时反汇编）：
    - `RequestFriendTeams::SuccessJsonHandleData`(0x2b2603c) 在 0x2b26138
      `str wN,[UserInfo+0xf0]`，值取自响应根键 `borrow_team_today`
      （0x2b260fc 的 metadata usage）；
    - `DeploymentTeamInfoController::RequestGetFriendRealTimeInfoHandle`
      (0x2253eec) 在 0x2254098 读 `UserInfo+0xf0`，用 `support_daily_limit`
      （0x22540b4）格式化进 `get_textSupportNum`。

    所以计数只能由服务端在**增援成功时**写进 L1：下一次 Friend/teamGuns
    把这个值回给客户端，`UserInfo+0xf0` 才不再恒 0。此前部署只回 `guns`
    不记账，实机诊断出的「部署成功但仍是 0/20」就是这条。

    去重：同一场战斗同一支好友队重复请求只算一次（客户端会重发），账本在
    `_BATTLE["borrowed_friend_teams"]`，mission_start 时清空。
    """
    ftid = _arg_int(req.get("friend_team_id"), 0) or 0
    if not (-ftid if ftid < 0 else ftid):
        return
    key = "%s:%s" % (_BATTLE.get("mission_id") or 0, ftid)
    done = _BATTLE.setdefault("borrowed_friend_teams", [])
    if key in done:
        return
    done.append(key)
    today = time.strftime("%Y-%m-%d")

    def apply(d):
        fi = d.setdefault("user_friend_info", {})
        if str(fi.get("borrow_team_date") or "") != today:
            fi["borrow_team_date"] = today
            fi["borrow_team_today"] = "0"
        cur = _fi_int(fi.get("borrow_team_today"), 0)
        if cur < BORROW_TEAM_DAILY_LIMIT:
            fi["borrow_team_today"] = str(cur + 1)
            # 任务进度：5188 identity=17「使用2次好友的支援梯队」
            # （type=borrow_friend_team, count=2，官方文案）。只有真匹配到
            # 好友队并走到本函数且未达日限(20)才记；同一场同一队由
            # borrowed_friend_teams 去重，失败/重放不会计数。
            _quest_tick(d, "borrow_friend_team")
        return fi["borrow_team_today"]

    state.mutate(apply, "reinforceFriendTeam: 支援次数+1")


@handler("Mission/reinforceFriendTeam")
@_zlsr_action
def mission_reinforce_friend_team(uid, req):
    """好友梯队增援回执（实抓请求 requests.log:217404：

    {"spot_id":260,"friend_team_id":-1628281,"group_id":1,
     "friend_gunids":[796282810..814]}

    `friend_team_id` 是好友 uid 的负值（客户端 CreateTeam 用 -teamId 查
    MissionAction+0x198 的好友字典），不是 5061 的 ally_team_id，因此**不能**
    写进 ally_instance_info（那是 AllyTeam 通道，CreateTeam 的 allyTeam 分支
    才读 SpotAction+0x70/ally_instance_ids）。这里的 ally_instance_info 保持
    原样（支援队实例）。

    成员行有两条互斥分支，由客户端请求键决定（RequestReinforce::.ctor
    0x281e26c：0x281e57c 读 Friend+0xd0 选 +0x68/+0x70，0x281e614 读
    Friend+0x60，非 null 写 friend_sangvisids、null 写 friend_gunids）：
      · friend_sangvisids 非空 → 根键 sangvises/sangvis_chips，不设 guns；
      · 否则 group_id=1 走旧的 guns 枪队分支。
    """
    out = _reinforce_auxiliary(uid, req)
    if out:
        out["ally_instance_info"] = _ally_instance_rows()
        # 铁血分支优先：Friend+0x60 是 SangvisTeam 时客户端只发
        # friend_sangvisids。若这里仍按 group_id==1 走 guns，客户端会拿
        # 假枪队顶掉铁血队（用户反馈的 1 级假人形）。
        sang_ids = [_fi_int(x, 0)
                    for x in (req.get("friend_sangvisids") or [])]
        sang_ids = [x for x in sang_ids if x]
        if sang_ids:
            rows = _reinforce_friend_team_sangvis(req, sang_ids)
            # 匹配不到（stale id / 本组无行）时返回 {}：此时没有支援梯队上场，
            # 不能算一次借用（旧实现无条件 +1，实测 4056640 的无效请求也进了账）。
            if rows:
                out.update(rows)
                _bump_borrow_team_today(req)
            return out
        if (_arg_int(req.get("group_id"), 1) or 1) == 1:
            guns = _reinforce_friend_team_guns(req)
            if guns:
                out["guns"] = guns
                _bump_borrow_team_today(req)
    return out


@handler("Mission/supplyTeam")
@_zlsr_action
def mission_supply_team(uid, req):
    """梯队补给（机场/补给点；实抓请求见 logs/mission_bodies.log:14839）。

    请求 {"mission_id":156,"target_type":1,"target_id":1,"spot_id":97370}
    （requests.log:157243 等 10 次实机调用此前全部落到「未注册兜底」）。
    响应 schema 未实抓：按与 Mission/reinforceTeam 相同的最小安全口径回当前
    战场态，让客户端本地补给流程继续。

    2026-11-24 第 8 轮起**落 L1**：此前只回战场态、不改账本（docstring 原先
    写「补给资源/弹药口粮公式未定案，留待实机对账后补」），而 battleFinish
    每战仍从 L1 扣 -BATTLE_AMMO_COST/-BATTLE_MRE_COST —— 客户端本地补给把
    弹药显示补满、服务端账本却继续往下扣，两套值永久漂移（用户口径：
    服务端数据必须与客户端显示一致）。补给口径与部署补给同源
    （`_supply_deployed_teams`：弹药补到 GUN_SUPPLY_AMMO=5、口粮补到
    GUN_SUPPLY_MRE=10，不扣仓库资源），按请求 `target_id` 的梯队 id
    匹配 gun_with_user_info.team_id —— 任意关卡/任意梯队通用，不写死
    mission_id 或点位 id。铁血/机甲（target_type≠1）没有对应枪行，沿用
    旧行为不落账。
    """
    spot = _arg_int(req.get("spot_id"), 0) or 0
    tid = _arg_int(req.get("target_id"), 0) or 0
    ptype = _arg_int(req.get("target_type"), 0) or 0
    print("[mission] supplyTeam mission=%s type=%s target=%s spot=%s"
          % (req.get("mission_id"), ptype, tid, spot), flush=True)
    # 补给落账：与部署补给同一常量口径；幂等（已在满值时不写盘）。
    if ptype == 1 and tid:
        try:
            _supply_deployed_teams([tid])
        except Exception as _e:  # noqa: BLE001 —— 落账失败不阻断战场态响应
            print("[mission] supplyTeam refill failed team=%s: %s"
                  % (tid, _e), flush=True)
    return {"spot_act_info": _guard_wire_rows(_battle_spot_act()),
            "ap": _BATTLE.get("ap") or 0,
            "type5_score": _BATTLE.get("type5_score") or 0}


@handler("Mission/buildingSkillPerform")
@_zlsr_action
def mission_building_skill(uid, req):
    mid = _mi_int(_BATTLE, "mission_id")
    if mid in zlsr_event.MISSIONS:
        return zlsr_event.perform(mid, uid, req)
    if mid in minigame_t2.GROUP:
        return minigame_t2.perform(uid, req)
    if mid in roast_event.MISSIONS:
        return roast_event.perform(uid, req)
    if (isinstance(req, dict) and "active_mission_skills" not in req and "building_spot_id" not in req
            and (mid in event_routes.COLLECT or mid in (11002, 11003))):
        if event_routes.stale(uid, req):
            return event_routes.ERROR
        event_routes.building(mid, req)
        _persist_battle()
        return mission_other_skill_perform(uid, req)
    return field.perform(uid, req)


@handler("Mission/saveHostage")
@_chapter_action
@_zlsr_action
def mission_save_hostage(uid, req):
    """救援人质（URL 表 tools/_round2/_urls_full.txt:218）。

    请求键未实抓，按 {spot_id, hostage_id} 容错解析；把 hostage_id 记进
    _BATTLE["hostages"]，供 5073 的 1404 saveHostage 条件判定（12-3：
    mission 117 win_type=9120300 → 1404 args=2，救满 2 人即胜）。
    响应回 spot_act_info + hostage_info，客户端按 Contains 读。
    """
    spot = int(req.get("spot_id") or 0)
    event_routes.rescue(_mi_int(_BATTLE, "mission_id"), spot)
    zlsr_event.rescue(_mi_int(_BATTLE, "mission_id"), spot)
    hid = int(req.get("hostage_id") or req.get("id") or spot or 0)
    if hid or spot:
        # 收到过上报才允许 1404 用计数判 True/False（见 _win_type_check 1404）。
        _BATTLE["hostage_reported"] = True
    if hid:
        hs = _BATTLE.setdefault("hostages", [])
        if hid not in hs:
            hs.append(hid)
            # 任务进度：5188 identity=3「在任意关卡或战斗中累计救援人形5个」
            # （type=rescue, count=5，官方文案）。只在新增 hostage_id（此前不在
            # _BATTLE["hostages"]）时记，重复上报同一个人质不重复计数。
            state.mutate(lambda d: _quest_tick(d, "rescue"),
                         "quest: rescue hostage=%s" % hid)
    for row in _BATTLE.get("spot_act_info") or []:
        if spot and int(row.get("spot_id") or 0) == spot:
            row["hostage_id"] = hid or int(row.get("hostage_id") or 0)
            row["hostage_hp"] = 1
            row["hostage_max_hp"] = max(1, int(row.get("hostage_max_hp") or 1))
            break
    _persist_battle()
    resp = {"spot_act_info": _guard_wire_rows(_battle_spot_act()),
            "hostage_info": {"hostage_id": hid, "spot_id": spot,
                             "hostage_hp": 1, "hostage_max_hp": 1}}
    return _attach_mission_result(resp, endpoint="Mission/saveHostage")


@handler("Mission/endTurn")
@_zlsr_action
@_contact_stage("finish_player")
def mission_end_turn(uid, req):
    """我方回合结束（实抓）。

    回合结束时结算一次点位占领（plan 3.3，2026-12-14 规格 C 节：这是梯队
    占领的**唯一**结算点）：把有己方单位的点位归一 belong=1，新增占领写进
    new_spot_change / change_belong1（GF_ENDTURN_DAY_KEY=lua 时改发
    change_belong 走客户端热修通道）；夜战另发 night_spots（belong 为字符串，
    见 _night_spots 的 AnalysisNightSpots 口径）。startTurn 不再重复结算占领。
    """
    mid = int(_BATTLE.get("mission_id") or 0)
    # 2026-12-14 第 2 轮：endTurn 的 changed 不再进 pending——本响应已经用
    # change_belong1 当场下发并由客户端 AnalysisDaySpot 应用；再进 pending
    # 会让下一次 startTurn 的 change_belong 重复列出同一批点位（实机 turn3
    # change_belong 同时列 90/91，其中 90 是 endTurn 已应用的重复项）。
    # 迟到 teamMove 仍走默认 queue_pending=True，由 startTurn 补发。
    changed = _settle_spot_capture(mid, "Mission/endTurn", queue_pending=False)
    # 迟到 teamMove 的判定标记（规格 C）：本轮 endTurn 的梯队占领已结算。
    # mission_team_move 在 turn 未推进、且本标记 == 当前 turn 时，把之后才
    # 补报的移动按 late-move 兜底结算，避免 startTurn 的合围/判胜漏格。
    _BATTLE["turn_ended"] = int(_BATTLE.get("turn") or 0)
    event_routes.end_turn(mid)
    # 回合结束补给（2026-11-25 第 9 轮）：停在己方机场/指挥部上的梯队自动补满
    # 弹药口粮（GFL 口径；实机证明 90001 客户端从不发 Mission/supplyTeam，见
    # battle.py::_auto_supply_on_supply_spots 的取证）。放在占领结算之后：
    # 本回合刚清敌占下的机场要在**下个**回合结束才算己方点（与占领口径一致），
    # 那时 belong 已是 1，会被这里补到。
    try:
        _auto_supply_on_supply_spots(mid)
    except Exception as _e:  # noqa: BLE001 —— 补给失败不该打断回合结束
        print("[battle] endTurn auto supply error: %s" % _e, flush=True)
    # 这里只落占领（数据层），不挂 mission_win_result：判胜弹结算会打断
    # 回合循环（2026-11-22 实机：走上 HQ→endTurn→结算弹出但点位仍显示敌方
    # 红色）。判胜统一在 Mission/startTurn（T4 起敌回合不再判胜；H5 要求
    # endpoint=Mission/startTurn，变色与结算同步）。白天图的归属重画
    # （规格 C.2 / 审读员「已有通道」）：
    #   · 默认 change_belong1 —— 官方 RequestEndAllFriendTurnHandle 的白天分支
    #     （0x20cd6e4 Contains → 0x20cd72c AnalysisDaySpot(json, w2=1, w3=0)）
    #     直接应用：w2=1 = 我方归属变化、w3=0 = 不播演出；随后
    #     0x20cd884 TriggerRefreshUIEvent 再刷新 UI。**不需要客户端热修**。
    #   · GF_ENDTURN_DAY_KEY=lua 时改发 change_belong，由 commonaudio_pcall.lua
    #     的 CheckTempGrowSummonSpots hook 调同一个 AnalysisDaySpot(…,1,0)
    #     重画（P0 对比两种通道用；两者不要同时下发，避免重复重画）。
    _persist_battle()
    resp = {"spot_act_info": _guard_wire_rows(_battle_spot_act())}
    _put_spot_change(resp, changed)
    if changed:
        _endturn_key = (os.environ.get("GF_ENDTURN_DAY_KEY") or "").strip().lower()
        if _endturn_key == "lua":
            _put_change_belong(resp, changed)
        else:
            resp["change_belong1"] = {str(int(sid)): 1 for sid in changed}
    # 夜战全量重画（见 startTurn 同段注释）：endTurn 的响应由客户端
    # RequestEndAllFriendTurnHandle 消费，该 handle 会调 AnalysisNightSpots
    # （2026-11-23 08:17:58 实机 logcat 实证：endTurn 响应后连打
    # `AnalysisNightSpots` + `无队伍变色1310接受数据friendly之前neutral`）。
    # 所以这是夜战「回合结束占领」真正能变色的通道，必须给全量真值。
    if _mission_special_type(mid) == 1:
        resp["night_spots"] = _night_spots_state(mid)
    # **不挂 `_attach_mission_result`**（用户定案 2026-11-22 + 本轮实机复现）：
    # endTurn 响应没有 AnalysisDaySpot/AnalysicsSpotChange 消费者，结算块在这里
    # 只会让客户端在「回合结束」这一帧弹出战役失败/胜利面板 —— 面板挂在演出队列
    # 之外，回合推进回调不再执行，表现为结算面板按钮全无响应、只能 KEYCODE_BACK
    # 退出，退出后列表残留「作战中」（C2/C7 失败现场）。
    # 判胜/判负统一由 startTurn / startEnemyTurn 投递（两处都有重画通道，
    # 变色与结算同步）。本函数只落数据层：spot_act_info / new_spot_change /
    # night_spots。
    # 第 24 轮补充：battleFinish 当场结算后的**回放**不受上述定案限制——定案
    # 针对的是「战斗进行中」的 endTurn（mid!=0，面板会打断回合循环）；清场后
    # （mid=0）战斗已结束、无回合循环可打断，而脱节客户端发的下一个请求可能
    # 就是 endTurn（RequestEndAllFriendTurnHandle 是 AnalysisMissionResult 的
    # 合法消费者，find_callers 实证）。回放见 _replay_pending_result docstring。
    # 【第 44-45 轮一次性取证日志】验收员第 43 轮报「endTurn 响应只有 seed、客户端
    # 20s 零请求、turn 不变」，但该判断是从 resp 字节数推断的，没有响应体原文。
    # 第 44 轮先只 print() → logcat python.stdout，验收员第 44 轮明确指出**不可核**
    # （logcat 重启即清空，logs/ 下 grep 不到）。第 45 轮改为**追加写文件**
    # `logs/endturn_diag.log`，与 requests.log 同目录，可长期复核。
    # 用途一锤定音：
    #   · 若 resp 只有 {"seed":N} 或 spot_act_info 为空 ⇒ 服务端 _BATTLE 已空
    #     （mid=0），问题在「某个路径把账本清了」；
    #   · 若有 spot_act_info + night_spots 但客户端仍不推进 ⇒ 问题在客户端消费端。
    # 通用（不写死关卡），取证完即可整段删除。
    try:
        _diag_body = json.dumps(resp, ensure_ascii=False)
        _diag_line = ("[%s] mid=%s turn=%s keys=%s len=%d body=%s\n"
                      % (time.strftime("%Y-%m-%d %H:%M:%S"),
                         mid, _BATTLE.get("turn"), sorted(resp.keys()),
                         len(_diag_body), _diag_body[:2000]))
        with open(os.path.join("logs", "endturn_diag.log"), "a",
                  encoding="utf-8") as _f:
            _f.write(_diag_line)
    except Exception as _e:  # noqa: BLE001
        print("[battle] endTurn resp diag error: %s" % _e, flush=True)
    # ===== 第 4 轮 T4：endTurn 不再回放整关结果（R3）=====
    # 结果统一在下一个 Mission/startTurn 投递（先合围、后判胜）；endTurn
    # 只落占领数据。H1 要求 endTurn 响应不带 mission_win_result。
    return resp


def _forget_enemy_instance(iid):
    """仅在实际击杀时移除守点和同轮快照中的死敌，保留其他实例的行动结果。"""
    with state._lock:
        homes = _BATTLE.get("guard_home")
        if isinstance(homes, dict):
            homes.pop(str(iid), None)
        cached = _BATTLE.get("enemy_turn_cache")
        if not cached or cached["phase"][-1] != _battle_turn():
            return
        resp = cached["response"]
        resp["enemy_instance_info"].pop(str(iid), None)
        for key in ("enemy_move", "night_enemy", "summon_enemy1"):
            resp[key] = [r for r in resp[key] if r["enemy_instance_id"] != iid]
        for r in resp["spot_act_info"]:
            if (r.get("enemy_team_id")
                    and _fi_int(r.get("enemy_instance_id") or r.get("spot_id")) == iid):
                _clear_enemy_fields(r)


@handler("Mission/startEnemyTurn")
@_zlsr_action
def mission_start_enemy_turn(uid, req):
    """敌方回合开始（实抓）。响应键来自 RequestStartEnemyTurnHandle(0x20ced5c)：
    spot_act_info / enemy_instance_info / ally_instance_info（+ change_belong1 /
    summon_enemy1 兼容）。

    **night_enemy 在这里发**：`RequestStartEnemyTurnHandle` 在 0x20cf3cc 处
    `AnalysisNightEnemy(json, true)`（bool=**true**）——夜战敌队的**创建**就在这一支
    （0x2091e38+：new EnemyTeam → MissionAction+0xf0 → spotAction[0x28] →
    DeploymentController::CreateTeam 0x2089d14）。startMission 那一路传的是 false
    （只做「移动敌人」更新，不建队），所以敌人在**第一个敌回合开始时**才落图
    （2026-10-04 实机日志实证：startMission 后只有「当前设置下，不应该移动敌人」）。
    """
    from . import battle

    # 并发重发也只能推进一次。state 的可重入锁允许 _persist_battle 再进 mutate。
    with state._lock:
        battle._recover_contact()
        if _BATTLE.get("range_pending"):
            return _CONTACT_ERROR
        mid = int(_BATTLE.get("mission_id") or 0)
        if not mid:
            return _enemy_turn_response(mid)
        phase = _enemy_phase()
        cached = _BATTLE.get("enemy_turn_cache")
        pending = battle._pending_contacts()
        if pending and not any(x["phase"] == phase and _contact_matches(uid, req, x)
                               for x in pending.values()):
            return _CONTACT_ERROR
        if _BATTLE.get("uid") and str(uid) != str(_BATTLE["uid"]):
            return _CONTACT_ERROR
        if cached and cached["phase"] == phase:
            return deepcopy(cached["response"])

        last = _BATTLE.get("enemy_receipt")
        if last and last["phase"][:2] == phase[:2] and not _BATTLE.get("turn_ended"):
            return _CONTACT_ERROR
        before = deepcopy(_BATTLE)
        try:
            resp = _enemy_turn_response(mid)
            # spot_act_info 引用运行时行。快照与账本、返回值分离，位置和回放一起落盘。
            _BATTLE["enemy_turn_cache"] = {"phase": phase, "response": deepcopy(resp)}
            if resp["enemy_move"] or resp["ally_move"] or resp["spot_teleport_result"]:
                battle._persist_battle()
            else:
                battle._write_contact_state(battle._BATTLE_STATE_PATH)
            return deepcopy(resp)
        except Exception:
            _BATTLE.clear()
            _BATTLE.update(before)
            raise


def _enemy_turn_response(mid):
    from .battle import _hostile_npc_turn
    # ---- 回合开始的「合围」归属结算 ----
    # 规则正本 = battle.py::_settle_surround（敌优先、我方合围可夺取敌方
    # 据点 2→1、敌方合围不碰 belong==1；邻接表来源与行同步细节见其
    # docstring）。v4 起本端点与 Mission/startTurn 同规则，不再内联旧副本。
    #
    # ---- change_belong1 / change_belong2 的格式与归属（已反汇编实证）----
    # 三个键都是 **object，键 = 点位十进制字符串，值 = int 归属**，不是数组
    # （消费点 DeploymentController::AnalysisDaySpot 0x20c74d4 对传入的
    # JsonData 走 get_Keys() → Int32::Parse(key) → json[key].get_Int()）。
    # AnalysisDaySpot 的 w2 是「归属变化方向」选择器（1=我方 / 2=敌方 /
    # 0=其他），w3 是「是否播演出」开关：
    #   · change_belong1 —— RequestEndAllFriendTurnHandle(0x20cd6e4) 读，
    #     调 AnalysisDaySpot(json, w2=1, w3=0)：我方变化、不播演出；
    #   · change_belong2 —— **本端点** RequestStartEnemyTurnHandle(0x20ced5c)
    #     在 0x20cf1cc(夜战) / 0x20cf358(白天) 读，调 AnalysisDaySpot(json,
    #     w2=2, ...)：敌方变化（w2==2 分支 0x20c8254 打 "添加合围信息"）；
    #   · change_belong  —— RequestStartTurnHandle(0x20c6bf0) 读，
    #     调 AnalysisDaySpot(json, w2=1, w3=1)：我方变化、播演出。
    # 本端点全函数读的是 spot_act_info / change_belong2 /
    # enemy_instance_info / ally_instance_info，**不读 change_belong1**；
    # change_belong1 留空集合做 schema 兼容。
    # 合围结算统一走 _settle_surround（规则正本：我方合围可夺取敌方据点
    # 2→1、敌方合围不碰 belong==1；行同步与日志在 helper 内部）。
    # v4 起敌回合与 startTurn 同规则，消除「特定回合不同行为」。
    # ===== 2026-12-06 第 4 轮 T4：敌回合不结算合围、不判胜（R2/R3）=====
    # 合围与整关判胜统一只在 Mission/startTurn 做（先合围、后判胜）。本端点
    # 只下发敌方行动数据：night_enemy / enemy_instance_info / ally_instance_info /
    # summon_enemy1 / night_spots / type5_score / spot_act_info。
    # change_belong1/2 保留空集合做 schema 兼容（客户端 RequestStartEnemyTurnHandle
    # 会 Contains/读取 change_belong2）；不挂 mission_win_result。
    # 规格 A2.2：敌方移动在本端点结算（不改 belong）。必须先生成移动结果，
    # 后面的 enemy_instance_info / night_enemy / spot_act_info 才是移动后的位置。
    _BATTLE["transfers"] = []
    player = state.load() if mid and any(any(_fi_int(r.get(k)) > 0 for k in
                                       ("team_id", "sangvis_team_id", "vehicle_with_user_id"))
                                       for r in _battle_spot_act()) else None
    enemy_moves = _enemy_move_turn(mid, "Mission/startEnemyTurn", persist=False, player=player)
    npc_moves = _hostile_npc_turn(mid)
    transfers = _BATTLE.pop("transfers")
    steps = {}
    for group, key, moves in ((4, "enemy_instance_id", enemy_moves), (5, "ally_instance_id", npc_moves)):
        ids = [m[key] for m in moves] + [m["target_id"] for m in transfers if m["target_type"] == group]
        if ids:
            steps[str(group)] = {str(iid): 1 for iid in ids}
    _BATTLE["move_steps"] = {str(_battle_turn()): steps} if steps else {}
    resp = {
        "change_belong1": [],
        "change_belong2": [],
        "enemy_move": enemy_moves,
        "ally_move": npc_moves,
        "target_moved_step": deepcopy(_BATTLE["move_steps"]),
        "spot_teleport_result": transfers,
        "enemy_instance_info": _enemy_instance_map(mid),
        "ally_instance_info": _ally_instance_rows(),
        # 出兵点刷敌：只有 GF_SUMMON_ENEMY=1 且本图 5002→5031→5030
        # 命中 grow_enemy_pool>0 时才非空（见 _summon_enemy_rows）。
        "summon_enemy1": _summon_enemy_rows(mid),
        "night_enemy": _night_enemy_rows(mid),
        # 夜战全量重画（运行时归属真值）：RequestStartEnemyTurnHandle
        # (0x20ced5c) 是夜战路径 AnalysisNightSpots 的消费者之一。这里只做
        # 幂等重画，不含任何归属变化（T4 后敌回合不再改 belong）。
        "night_spots": _night_spots_state(mid),
        "night_ally": minigame_t2.night_ally(mid),
        "fairy_effect": [],
        # 积分关：敌回合开始也刷一次分（Contains 保护的可选键）。
        "type5_score": _refresh_type5_score(mid),
        "spot_act_info": _guard_wire_rows(_battle_spot_act()),
    }
    # 验收取证（第 26 轮，C5a 通道）：mission_bodies.log 只落请求体、
    # requests.log 只落 resp 字节数，验收员无法核对「startEnemyTurn 的
    # night_enemy 是否还含已清点位」——这里把响应级 night_enemy 的
    # from_spot_id 列表打进服务端日志（logs/requests.log 的 stdout 旁路
    # 同源；logcat python.stdout 亦可见），一次性取证后无副作用。
    try:
        _ne_spots = [int((_r or {}).get("from_spot_id") or 0)
                     for _r in (resp.get("night_enemy") or [])]
        print("[battle] startEnemyTurn resp night_enemy from_spot_id=%s "
              "enemy_instance_info keys=%d night_spots=%d"
              % (_ne_spots,
                 len(resp.get("enemy_instance_info") or {}),
                 len(resp.get("night_spots") or [])), flush=True)
    except Exception as _e5:  # noqa: BLE001 —— 取证日志失败不阻断响应
        print("[battle] startEnemyTurn resp log error: %s" % _e5, flush=True)
    return resp


def _ally_team_has_guns(atid):
    """5061 行有没有实际枪配置。

    部分地图的 ally_team_id 在 5061 里 guns 为空（实测 17 张图的前两个
    ally_team_id 全是 0 枪，如 4140502/4140501）；这种 id 选进「预设梯队」
    后 Friend/teamGuns 只会回空队，客户端显示一个点不动的空梯队。
    """
    cfg = _ally_team_cfg(atid) or {}
    return any(x.strip().isdigit()
               for x in str(cfg.get("guns") or "").split(","))


def _preset_ally_team_ids(mid):
    """当前地图的预设友军梯队 id（5002.ally_team_id 去重，最多 2 个）。

    数据源 = map_spots_extra.json 的 ally_team_id。地图不足 2 个时用 5061
    的前几条**有枪**的行补齐（mission 5 这类随机格地图没有 ally_team_id，
    但客户端的「预设梯队」页仍需至少 2 条可选，计划 3.4 的实机验收也按
    2 条写）。0 枪的 id 直接跳过，避免空队。
    """
    ids = []
    for extra in _map_spot_extras(mid).values():
        try:
            atid = int(extra.get("ally_team_id") or 0)
        except (TypeError, ValueError):
            atid = 0
        if atid and atid not in ids and _ally_team_has_guns(atid):
            ids.append(atid)
    ids = ids[:2]
    if len(ids) < 2:
        for r in _stc_objs("5061"):
            try:
                atid = int(r[0] or 0)
            except (IndexError, TypeError, ValueError):
                continue
            if atid and atid not in ids and _ally_team_has_guns(atid):
                ids.append(atid)
            if len(ids) >= 2:
                break
    return ids


def _friend_team_guns_payload(d, mid=0):
    """Friend/teamGuns 响应（`RequestFriendTeams::SuccessJsonHandleData`
    VA 0x2b2603c，keyscan 实证的读取键）：

      · borrow_team_today (int)
      · gun_with_friend (object)
          - guns_with_friend_available: 枪行数组，行内 user_id(Long)/
            group_id(int) + GF.Battle.Gun ctor 字段
          - sangvis_with_friend_available: 铁血行数组
          - friend_team_effect_arr: **对象**（SuccessJsonHandleData 对其
            调 get_Keys/get_String；发数组会 InvalidOperationException）
      · fairy_with_friend_info: {好友id: [妖精行, ...]}（**扁平对象数组**；
        每个元素自带 group_id，客户端逐元素 get_Item("group_id")）

    数据来源（2026-11-05 r31 修正）：真实行优先，缺的槽位补位。
      · 1 队（枪队）= teams 中 group_id=1 的真实行；**仅当该好友没有真实
        group1 铁血行**时才走枪队并在不足时用 _friend_team_fill_row 补到
        location 1..5。有真实铁血行时不下发任何 group1 枪行，客户端
        InitFriend 会用 sangvis 行建 SangvisTeam 并挂到 Friend+0x68。
        枪队分支仍必须补满：客户端 InitFriend 固定读 team[1..5] 且无
        Count 守卫，空枪队直接 KeyNotFoundException（见 FRIEND_TEAM_SLOTS
        注释）。
      · 2 队：有 sangvis_info 的好友把所有真实铁血行（行内 group_id 原样
        透传，1=昼/2=夜）走 sangvis_with_friend_available（契约 §6.4）；
        否则用 teams 中 group_id=2 的真实行，同样补满 1..5 —— 夜战关卡
        读 Friend+0x70，缺键一样崩。
      · 94 个无详情好友（friends.json 只有 Friend/list 基础字段）没有真实
        队员，5 个槽位全部由玩家 gun_with_user_info 取枪占位（实例 id 走
        7.8 亿段、不写 is_locked）。这是为了让客户端能渲染；数据真实性
        上仍属占位，见报告 notCovered。
      · 预设友军不混进好友通道（旧 ally_teams 别名的 5061 枪行已删除；
        预设友军由客户端按 5061 AllyTeamCfg 本地构建，契约 §5.6）。
    """
    # mid 参数保留给调用方/调试；预设友军已不在此端点生成，当前不依赖它。
    _ = mid
    rows, _by_uid = _friends_load()
    gun_rows, sang_rows, teams, fairy_info = [], [], [], {}
    # 补位行的取枪池：玩家自己的 gun_with_user_info（只借外观字段）。
    pool = _player_gun_pool(d)
    for fr in rows:
        fuid = _fi_int(fr.get("uid") or fr.get("f_userid"), 0)
        if not fuid:
            continue
        fairies = _friend_fairy_groups(d, fr)
        # 客户端按 root[key] 的每个元素 get_Item("group_id") 读（C# fallback，
        # 0x2b274fc-0x2b2765c），value 必须是**扁平的对象数组**，不能是
        # [昼行列表, 夜行列表] 两层数组；_fairy_row 已带 group_id。
        fairy_info[str(fuid)] = (fairies.get(1) or []) + (
            fairies.get(2) or [])
        groups = []
        # sangvis 行只算一次：`sang1` 用作 group1 的守卫，`sang_all` 原样
        # 下发。守卫必须与实际下发的行同源 —— `_friend_team_sangvis_rows`
        # 会过滤 sangvis_id<=0 并做 16 行 cap，若拿 raw teams 判断，可能出现
        # 「raw 有行、实际被过滤光」时 group1 既没枪行也没铁血行，客户端
        # Friend+0x68 留 null，InitFriend 随后读空队崩溃。
        sang_all = _friend_team_sangvis_rows(fr)
        sang1 = [r for r in sang_all
                 if _fi_int(r.get("group_id"), 2) == 1]
        # 有真实 group1 枪行才走枪队（并补满 1..5）；只有铁血行时**不**补
        # 假枪：客户端 InitFriend 的铁血分支会把 Friend+0x68 建成
        # SangvisTeam（部署时改发 friend_sangvisids），补出来的 1 级假枪
        # 反而会顶掉真实的铁血队。
        has_g1_guns = any(
            _fi_int(t.get("group_id"), 1) == 1 and _fi_int(t.get("gun_id"), 0) > 0
            for t in (fr.get("teams") or []) if isinstance(t, dict))
        if has_g1_guns or not sang1:
            gun1 = _friend_team_gun_rows(fr, 1, pool, min_level=2)
            if gun1:
                groups.append((1, gun1, []))
        # 官方 2026-11-05 实测：16 个好友**同时**有 group_id=2 的夜战枪队和
        # 铁血队（后者走 sangvis_with_friend_available 另发）。旧实现只要有
        # sangvis 就把 group-2 枪行整组丢掉，实测少发 80 行。两组互不排斥。
        has_g2_guns = any(
            _fi_int(t.get("group_id"), 1) == 2 and _fi_int(t.get("gun_id"), 0) > 0
            for t in (fr.get("teams") or []) if isinstance(t, dict))
        if has_g2_guns:
            gun2 = _friend_team_gun_rows(fr, 2, pool, min_level=2)
            if gun2:
                groups.append((2, gun2, []))
        if sang_all:
            # 铁血队只能走 sangvis_with_friend_available（契约 §6.4），
            # 不能拿 group_id=2 的枪行冒充。行内 group_id 原样透传，客户端
            # 按它分桶到 Friend+0x68（昼，1）/ +0x70（夜，2）。
            groups.append((2, [], sang_all))
        elif not has_g2_guns:
            # 没有铁血队也没有真实夜战枪行的好友：沿用旧的补位行，
            # 夜战关卡读 Friend+0x70，缺键会崩（r31 定案）。
            gun2 = _friend_team_gun_rows(fr, 2, pool, min_level=2)
            if gun2:
                groups.append((2, gun2, []))
        for gid, guns, sang in groups:
            gun_rows.extend(guns)
            sang_rows.extend(sang)
            teams.append({
                "user_id": fuid, "group_id": gid,
                "guns": guns, "sangvis": sang,
                "fairy": fairies.get(gid) or [],
                "equips": [t.get("equip%d" % i) for t in guns
                           for i in (1, 2, 3, 4)
                           if _fi_int(t.get("equip%d" % i), 0)],
                "vehicle_id": _fi_int(fr.get("vehicle_id"), 0),
            })
    # 根键 borrow_team_today 是**玩家自己**的当日计数，与 L1
    # user_friend_info.borrow_team_today 同源；每个好友的计数在
    # Friend/list / usercard 的对应行里，不能拿某一行（friends.json 里
    # 3222776=8、3222137=2）来顶根值。L1 缺字段时回 0。
    fi = d.get("user_friend_info") or {}
    borrow_today = (_fi_int(fi.get("borrow_team_today"), 0)
                    if isinstance(fi, dict) else 0)
    gun_block = {
        "guns_with_friend_available": gun_rows,
        # 好友铁血队：只发 friends.json 里 sangvis_info 的真实行（3 个好友，
        # 5/6/4 行）。旧实现为了规避 r26 SangvisGun..ctor 的 KeyNotFound
        # 直接回空数组，并由 group_id=2 的玩家枪池伪枪顶替；现在不再从
        # 玩家 sangvis 池补人，避免下发本客户端静态表里没有的枪 id。
        "sangvis_with_friend_available": sang_rows,
        # SuccessJsonHandleData 对 friend_team_effect_arr 调 get_Keys
        # （0x2b26f50；x20 = 0x2b26e7c get_Item('friend_team_effect_arr')
        # 的返回值 —— r27 实机 + r30 运行时反汇编双证）→ 必须是对象，
        # 发数组会抛 InvalidOperationException；契约 §6.1 的
        # 「Array + Count 0x2b27058」是误记（0x2b27058 实为 get_String）。
        # 没有可证 effect 数据 → 空对象（键遍历 0 次，安全）。
        "friend_team_effect_arr": {},
    }
    return {
        "borrow_team_today": borrow_today,
        "gun_with_friend": gun_block,
        "fairy_with_friend_info": fairy_info,
        # 计划 3.2 的字段簇别名（客户端不读的键会被忽略）。这些别名只
        # 重复真实好友行；预设 5061 枪行（user_id=0）不再出现。
        "friend_teams": teams,
        "teams": teams,
        "friend_guns": gun_rows,
        "friend_equips": [e for t in teams for e in t.get("equips") or []],
        "friend_team_sangvis": sang_rows,
        "friend_team_ai": [],
    }


@handler("Friend/teamGuns")
def friend_team_guns(uid, req):
    """随机地格后的友军/好友梯队候选（计划 3.2）。

    实机序列：踩到 5002.random_get=1 的点 → 客户端发 `Friend/teamGuns`
    （URL 表 _urls_full.txt:209 / RequestUrls+0x670）。服务端此前没注册，
    落到未注册兜底 → 客户端解析失败，界面显示「暂无可组梯队」。
    响应 schema 见 `_friend_team_guns_payload`（反汇编 RequestFriendTeams
    的 SuccessJsonHandleData，不是臆造字段簇）。
    """
    # combinationInfo 刚写的 deploy_mission_id 才是「本次要打的图」；
    # mission_id 可能是 battle_state 里上一场残留的（服务端重启会恢复它）。
    # 请求显式带 mission_id 时以请求为准（评审修复），否则用部署 id，
    # 最后才回落到进行中的战斗 id。
    mid = (_fi_int(req.get("mission_id"), 0)
           or _fi_int(_BATTLE.get("deploy_mission_id"), 0)
           or _fi_int(_BATTLE.get("mission_id"), 0))
    return _friend_team_guns_payload(state.load(), mid)


# 服务启动时把 L1 弹药/口粮归位到 5/10（见 _startup_supply_all_teams）。
# 只在 `python gfserver.py` 进程里执行；回归测试/工具进程（argv[0] 不是
# gfserver.py）不触发，避免测试 import handlers 时改真实 L1。
# GF_STARTUP_SUPPLY=0 可显式关闭。
if (os.path.basename(sys.argv[0] or "").lower() == "gfserver.py"
        and os.environ.get("GF_STARTUP_SUPPLY", "1") != "0"):
    _startup_supply_all_teams()


# battle 已从磁盘恢复普通战局。补完已提交的活动回执后再接收请求。
rogue_card.recover()
