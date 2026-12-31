"""官方口径的成就数据层。

协议来源（不是猜的）：
  * 官方 Android 客户端 ``RequestUpdateAchievement.SuccessJsonHandleData``
    消费 ``Index/achievement`` 的响应；
  * 2026-12-20 从官方 PC 客户端运行内存中取到真实响应：
    根对象不是 ``achievement_list``，而是一条进度记录，含 ``id/user_id``、
    156 种条件计数与逗号分隔的 ``accomplish_achievement_ids``；
  * 该样本 accomplish 的 22 个 ID 与 ``计数>=target`` 的全部 5069 行完全一致。

状态写在 L1 顶层 ``achievement_progress``。它是独立记录，不往既有官方字段里
硬塞新语义。完成 ID 减去 _achievement_meta.rewarded_ids 即待发信意图。
发信只处理已提交的意图，附件与 paid_ids 同笔入账。
"""
from __future__ import annotations

import copy
import state
from handlers_impl.common import _stc_zip_rows

PROGRESS_KEY = "achievement_progress"
META_KEY = "_achievement_meta"
# 同版本进度对象还保留 23 个已移出 5069 的字段。只保存字段名，不导入任何玩家数据。
_COMPAT_FIELDS = (
    "buy_assign_dye", "buy_commander_uniform", "buy_random_dye",
    "c_mission_win_all_kill", "chess_num_death", "chess_score", "coffeeshop_pv",
    "fairy_mind_update", "favor100_sangvis", "get_commander_uniform",
    "get_vehicle_component", "s_win_3_team", "s_win_4_team", "soul_bond_sangvis",
    "special_bonus", "squad_change_data_times", "squad_chip_retire_times",
    "squad_get_secret_data", "squad_get_type2_unit", "squad_get_type3_unit",
    "squad_train_time", "use_dye", "vehicle_dress",
)
# 5069 的 28 列。第 15..16 列是本地化 title/content code；其余奖励字段语义
# 由官方 1-1 后样本反证：第 8..10 列确认为 core/gem/gun_id（不是 gem_pay）。
C_ID, C_COND, C_TARGET = 0, 1, 2
C_USER_EXP, C_MP, C_AMMO, C_MRE, C_PART = 3, 4, 5, 6, 7
C_CORE, C_GEM, C_GUN_ID = 8, 9, 10
# 5069 常规道具在 11 列。48、55、69 的契约合计 4×2、1×1、3×1，
# 和新号第一次建造消耗 1 张契约后的背包一致。保留原 14 列额外道具。
C_ITEM_IDS, C_EXTRA_ITEMS = 11, 14
C_TITLE, C_CONTENT, C_ICON = 15, 16, 23


def _int(v, default=0):
    try:
        return int(float(v))
    except (TypeError, ValueError, OverflowError):
        return default


def _table():
    rows = _stc_zip_rows(5069)
    if not rows or any(len(r) != 28 for r in rows):
        raise ValueError("成就表 5069 不可用")
    return rows


_ENEMY_COUNTS = (None, {})


def _enemy_team_unit_count(team_id):
    """5003 初始编制。空点绝不能关联表内 team_id=0 的占位行。"""
    global _ENEMY_COUNTS
    if team_id <= 0:
        return 0
    rows = _stc_zip_rows(5003)
    source, counts = _ENEMY_COUNTS
    if not rows:
        raise ValueError("敌军编制表 5003 不可用")
    if rows is not source:  # 包更新时 _stc_zip_rows 按 mtime 换表
        counts = {}
        for r in rows:
            # enemy_team_id / number / batch。没有后续波次出场证据，不叠加重复编制。
            if len(r) >= 10 and r[1] > 0 and r[9] == 0:
                counts[r[1]] = counts.get(r[1], 0) + r[6]
        _ENEMY_COUNTS = rows, counts
    if team_id not in counts:
        raise ValueError("5003 缺少敌队初始编制")
    return counts[team_id]


def _guns():
    rows = _stc_zip_rows(5005)
    if not rows:
        raise ValueError("人形表 5005 不可用")
    return {str(r[0]): {"type": r[9], "rank": r[10]} for r in rows}


def _blank_progress(uid):
    keys = {r[C_COND] for r in _table()}.union(_COMPAT_FIELDS)
    p = {k: ("" if k.startswith("c_") else "0") for k in sorted(keys)}
    p["id"] = str(436493 + (_int(uid) % 100000))
    p["user_id"] = str(uid)
    p["accomplish_achievement_ids"] = ""
    return p


def _ensure_progress(d, uid):
    """确保当前 L1 有该 UID 的进度对象；返回 (progress, created)。"""
    p = d.get(PROGRESS_KEY)
    defaults = _blank_progress(uid)
    created = False
    if not isinstance(p, dict) or not isinstance(p.get("accomplish_achievement_ids"), str):
        # 发布版禁止按 UID 或特定存档预设任何成就完成度。所有账号一视同仁：
        # 没有持久化进度就从零计数开始，由真实服务端事件/状态推导出来。
        p = d[PROGRESS_KEY] = defaults
        created = True
    else:
        # 兼容旧表缺少的字段，绝不覆盖已有进度。
        for k, default in defaults.items():
            if k not in p:
                p[k] = default
                created = True
    meta = d.setdefault(META_KEY, {})
    if not isinstance(meta.get("rewarded_ids"), list):
        meta["rewarded_ids"] = _ids(p)
        created = True
    return p, created


def _ids(p):
    return [x.strip() for x in str(p.get("accomplish_achievement_ids") or "").split(",")
            if x.strip()]


def snapshot_counters(d):
    """可由当前账号快照唯一推导的计数器（与 5069 条件同名）。

    官方样本校验：初始的 9 条人形行（同一 gun_id=9 两把）对应
    different_gun=8；其中手枪5把、冲锋枪2把、步枪1把，与官方进度完全一致。
    """
    out = {}
    guns = [g for g in (d.get("gun_with_user_info") or []) if isinstance(g, dict)]
    gi = _guns()
    by_gid = {}
    for g in guns:
        gid = str(g.get("gun_id") or "")
        if gid:
            by_gid[gid] = gi.get(gid) or {}
    out["different_gun"] = len(by_gid)
    type_count = {}
    ranks = []
    for gid, info in by_gid.items():
        typ = _int(info.get("type"))
        if typ:
            type_count[typ] = type_count.get(typ, 0) + 1
        ranks.append(_int(info.get("rank")))
    for typ in range(1, 7):
        out["different_type%d_gun" % typ] = type_count.get(typ, 0)
    # 5069 的 27..29 按文案区分首次获得的星级。
    for rank in (3, 4, 5):
        out["if_rank%d_gun" % rank] = 1 if rank in ranks else 0
    out["get_skill2"] = sum(1 for g in guns if _int(g.get("skill2")) > 0)
    # 客户端 favor 原始值 = 好感显示×10000；官方初始500000=50，未达成100。
    out["favor100_gun"] = sum(1 for g in guns if _int(g.get("favor")) >= 1000000)
    out["favor150_gun"] = sum(1 for g in guns if _int(g.get("favor")) >= 1500000)
    out["soul_bond_gun"] = sum(1 for g in guns if _int(g.get("soul_bond")) > 0)

    u = d.get("user_info") or {}
    for key in ("max_mp", "max_ammo", "max_mre", "max_part"):
        wallet = key[4:]
        out[key] = _int(u.get(wallet))
    out["maxdorm"] = len(d.get("dorm_build_coin") or {})
    uniforms = d.get("commander_uniform_info") or []
    out["get_uniform_num"] = len(uniforms) if isinstance(uniforms, (list, dict)) else 0
    classes = set()
    for row in (uniforms if isinstance(uniforms, list) else uniforms.values()):
        if isinstance(row, dict):
            uidv = str(row.get("commander_uniform_id") or "")
            if uidv:
                classes.add(uidv[:2])
    out["get_uniform_class_num"] = len(classes)
    for key, field in (("different_skin", "skin_with_user_info"),
                       ("different_fairy", "fairy_with_user_info"),
                       ("different_vehicle", "vehicle_with_user_info")):
        v = d.get(field)
        out[key] = len(v) if isinstance(v, (list, dict)) else 0
    eqs = d.get("equip_with_user_info") or []
    if isinstance(eqs, dict):
        eqs = list(eqs.values())
    # 184..186 分蓝、绿、金。_new_equip_row 只写 equip_id，星级取 5038 的第 3 列（零基）。
    rank_by_id = {_int(r[0]): _int(r[3]) for r in _stc_zip_rows(5038) if len(r) > 3} if eqs else {}
    equip_ranks = [_int(x.get("rank")) or rank_by_id.get(_int(x.get("equip_id")), 0)
                   for x in eqs if isinstance(x, dict)]
    for rank in (3, 4, 5):
        out["get_equip_rank%d" % rank] = equip_ranks.count(rank)
    return out


def _apply_increments(p, increments):
    changed = False
    for k, delta in (increments or {}).items():
        if not delta:
            continue
        old = _int(p.get(k))
        new = old + _int(delta)
        if new != old:
            p[k] = str(new)
            changed = True
    return changed


def mission_achievements(condition, mid):
    """5069.c22 指定单关目标，不把关号当作通关次数。"""
    if condition not in ("c_mission", "c_no_skip_activity"):
        raise ValueError("无效的关卡成就条件")
    return [str(r[C_ID]) for r in _table() if r[C_COND] == condition
            and r[C_TARGET] == 1 and str(r[22]) == str(mid)]


def record_mission(d, uid, condition, mid):
    """只处理新事件，不从历史胜场推断。"""
    matches = mission_achievements(condition, mid)
    if not matches:
        return False
    p, _ = _ensure_progress(d, uid)
    done = _ids(p)
    added = [rid for rid in matches if rid not in done]
    if not added:
        return False
    values = [v for v in str(p.get(condition) or "").split(",") if v and v != "0"]
    p[condition] = ",".join(dict.fromkeys(values + [str(mid)]))
    p["accomplish_achievement_ids"] = ",".join(done + added)
    return True


def _thresholds(p):
    done = []
    for r in _table():
        k, target = r[C_COND], _int(r[C_TARGET])
        if k in ("c_mission", "c_no_skip_activity"):
            continue  # 关号不是次数，例如 11916 绝不能达成所有目标为 1 的关卡成就。
        if _int(p.get(k)) >= target:
            done.append(str(r[C_ID]))
    return done


def _new_mail(r, uid, now, nid):
    """按历史样本的成就邮件结构，数值全部来自 5069 行。"""
    return {
        "id": str(nid), "user_id": str(uid), "type": "2",
        "sub_id": str(r[C_ID]),
        "user_exp": str(_int(r[C_USER_EXP])),
        "mp": str(_int(r[C_MP])), "ammo": str(_int(r[C_AMMO])),
        "mre": str(_int(r[C_MRE])), "part": str(_int(r[C_PART])),
        "core": str(_int(r[C_CORE])), "gem": str(_int(r[C_GEM])),
        "gem_pay": "0",
        "gun_id": str(_int(r[C_GUN_ID])) if _int(r[C_GUN_ID]) else "0",
        "sangvis": "0", "fairy_ids": "",
        "item_ids": ",".join(str(r[i]) for i in (C_ITEM_IDS, C_EXTRA_ITEMS)
                             if r[i] and str(r[i]) != "0"),
        "equip_ids": "", "furniture": "", "gift": "", "coins": "",
        "skin": "0", "commander_uniform": "", "vehicle_component": "",
        "bp_pay": "0", "chip": "",
        "title": str(r[C_TITLE]), "content": str(r[C_CONTENT]),
        "code": "", "start_time": str(int(now)), "end_time": "2100000000",
        "if_read": "0", "if_received": "0", "remark": "", "if_locked": 0,
    }


def _advance(d, uid, increments=None):
    """只更新调用方持有的 L1 草稿。任何异常都交给同一业务事务回滚。"""
    p, changed = _ensure_progress(d, uid)
    meta = d[META_KEY]
    if _apply_increments(p, increments):
        changed = True

    # 2) 从持久状态派生的聚合值：只增不减（achievement progress 是历史最大值）
    for k, v in snapshot_counters(d).items():
        if v > _int(p.get(k)):
            p[k] = str(v)
            changed = True

    # 3) 历史通关场次：由 mission_with_user_info.win_counter 增量推导
    cur_wins = sum(max(0, _int(row.get("win_counter")))
                   for row in (d.get("mission_with_user_info") or [])
                   if isinstance(row, dict))
    seen_wins = _int(meta.get("mission_win_seen"))
    if "mission_win_seen" not in meta:
        # 已有官方进度账号迁移：把当前快照作为基线，不能再把历史胜利加一遍
        meta["mission_win_seen"] = cur_wins
        changed = True
    elif cur_wins > seen_wins:
        p["mission_win"] = str(_int(p.get("mission_win")) + cur_wins - seen_wins)
        meta["mission_win_seen"] = cur_wins
        changed = True
    elif cur_wins < seen_wins:
        # 新档/切号/结算重置：仅重置基线，不回退已完成计数
        meta["mission_win_seen"] = cur_wins
        changed = True

    # 3b) 任务行里可直接累计的勋章/最佳评级。官方进度记录也存在少量
    # 与导出存档不同的偏移（例如 medal1 官方2、导出任务行合计1），所以
    # 这里用「观察到的增量」加到持久进度，不能用当前合计覆盖历史值。
    # 迁移首轮只建立 seen 基线，绝不把存量进度再加一遍。
    missions = [r for r in (d.get("mission_with_user_info") or [])
                if isinstance(r, dict)]
    played = [r for r in missions if _int(r.get("win_counter")) > 0]
    aggregates = {
        "mission_medal1": sum(_int(r.get("medal1")) for r in played),
        "mission_medal4": sum(_int(r.get("medal4")) for r in played),
        "mission_bestrank5": sum(
            1 for r in played if _int(r.get("bestrank")) >= 5),
    }
    seen_agg = meta.get("metric_seen")
    if not isinstance(seen_agg, dict):
        seen_agg = {}
        meta["metric_seen"] = seen_agg
        changed = True
    for key, cur in aggregates.items():
        if key not in seen_agg:
            seen_agg[key] = cur
            changed = True
        elif cur > _int(seen_agg.get(key)):
            p[key] = str(_int(p.get(key)) + cur - _int(seen_agg.get(key)))
            seen_agg[key] = cur
            changed = True
        elif cur < _int(seen_agg.get(key)):
            # 切档或任务重置：基线归零，历史成就计数不回退
            seen_agg[key] = cur
            changed = True

    # 4) 官方判定：所有目标达到阈值的定义即完成；完成 ID 累积不回退
    old_ids = _ids(p)
    old_set = set(old_ids)
    ordered = list(old_ids)
    added = []
    for rid in _thresholds(p):
        if rid not in old_set:
            ordered.append(rid)
            added.append(rid)
    if added:
        p["accomplish_achievement_ids"] = ",".join(ordered)
        changed = True

    return p, added, changed


def _sync(uid, trigger=""):
    """从持久状态同步聚合值。先落 L1，发信失败由下次同步恢复。"""
    from handlers_impl.common import (_achievement_player, _issue_achievement_mails,
                                      migrate_buggy_commander_experience)
    with state._lock:
        d = state.load()
        exp_fixed = migrate_buggy_commander_experience(d)
        p, added, changed = _advance(d, _achievement_player(d, uid))
        if changed or exp_fixed:
            state.save(d, "achievement sync %s %s" % (trigger, "+".join(added)))
        issued = _issue_achievement_mails(d, uid)
        by_id = {str(r[C_ID]): r for r in _table()} if added else {}
        return p, [by_id[rid] for rid in added], bool(changed or exp_fixed or issued)


def sync(uid, trigger=""):
    """返回已提交的最新进度副本。"""
    p, _, _ = _sync(uid, trigger)
    return copy.deepcopy(p)


def on_home(uid):
    """回主界面时恢复待发的成就邮件。"""
    p, added, _ = _sync(uid, "Index/home")
    return p, added


def after_request(key, uid, req, resp):
    """后置只投递已提交的成就，或观察可从 L1 复算的聚合值。回包不提供增量。"""
    if key in ("Index/home", "Index/achievement", "Index/index"):
        return
    if isinstance(resp, dict) and (
            resp.get("result") is False or "__raw_text__" in resp
            or "_wish_error" in resp or "_combine_error" in resp
            or "_multi_develop_error" in resp or resp.get("status") in (0, "0")):
        return
    if getattr(resp, "achievement_pending", False):
        # 只消费本次业务的投递提示。提示丢失或发信中断仍可从 L1 恢复。
        resp.achievement_pending = False
        _sync(uid, key)
    elif key in ("Index/downloadSuccess", "Gun/developGun", "Gun/developMultiGun",
                 "Gun/developMulti", "Gun/wishGunDevelop", "Gun/finishDevelop",
                 "Gun/finishDevelopGun", "Gun/getAllDevelopGun", "Gun/finishAllDevelop",
                 "Gun/finishAllDevelopGun", "Equip/finishDevelop", "Equip/FinishDevelopEquip",
                 "Equip/finishAllDevelop", "Equip/FinishAllDevelopEquip", "Equip/developMulti",
                 "Equip/developEquip", "Dorm/gasha_draw", "Automission/finishAutomission",
                 "Automission/quickAutoMission", "Automission/quickAutomission",
                 "Mission/teamMove", "Mission/battleFinish", "Mission/coinBattleFinish",
                 "Mission/vehicleBattleFinish", "Mission/vehicleRangeAtkFinish", "Mission/sangvisBattleFinish",
                 "Index/getMailResource", "Index/getResourceInMail", "Index/quickGetResourceInMails"):
        # 以上路由只由提交点唤醒。空领、失败、已消费的回执不得产生额外写入。
        return
    elif isinstance(resp, dict):
        _sync(uid, key)
