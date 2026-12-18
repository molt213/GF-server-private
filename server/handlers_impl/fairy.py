"""handlers.py 妖精域原文搬运（源：server/handlers.py「妖精门槛/权重」12635-12787、「妖精制造（Fairy 族）」15484-16527、「妖精族 5 条缺路由」16528-16716；段内混入的制造域常量 DEVELOP_FORMULAS、铁血芯片回退 _SANGVIS_CHIP_FALLBACK、公式助手 _formula_input_level/_formula_special_input/_formula_special_range 与 16719-16798 人形修复域代码未搬，留在原处）。"""
import json
import math
import random

import state

from .common import (l1, stc, handler, _stc_objs, _stc_rows, _arg_int,
                     _game_config_int, _game_config_str,
                     _ensure_plain_ack, _item_num, _quest_tick)
from .factory import _upgrade_act_type  # 缺 type 旧训练行的统一类型推断


# ------------------------------------------------------------- 妖精门槛/权重
# 5115 的 col5 是 **type**（资源门槛分类），不是星级 —— 2026-11-16 用户澄清
# 「妖精没有星级之分」。type1-4 恒进池；type5 是人力型门槛、type6 是弹药型。
#
# 门槛原配置 game_config_info special_fairy_resource_least =
# "2000,500,2000,1000;500,2000,2000,1000"（人力型 2000/500/2000/1000、
# 弹药型 500/2000/2000/1000）。用户要求「适当放宽」，改成下面这组：
#   type5: mp>=1500 ammo>=500  mre>=1500 part>=800
#   type6: mp>=500  ammo>=1500 mre>=1500 part>=800
# 权重：type5/6 = 2、type1-4 = 1（用户要求特殊妖精更容易出），池内加权轮盘，
# 不再有任何星级权重。
FAIRY_GATES = {
    1: lambda mp, ammo, mre, part, total: True,
    2: lambda mp, ammo, mre, part, total: True,
    3: lambda mp, ammo, mre, part, total: True,
    4: lambda mp, ammo, mre, part, total: True,
    5: lambda mp, ammo, mre, part, total: (mp >= 1500 and ammo >= 500
                                          and mre >= 1500 and part >= 800),
    6: lambda mp, ammo, mre, part, total: (mp >= 500 and ammo >= 1500
                                          and mre >= 1500 and part >= 800),
}
FAIRY_TYPE_WEIGHTS = {1: 1.0, 2: 1.0, 3: 1.0, 4: 1.0, 5: 2.0, 6: 2.0}

# 5115（StcFairy）不在盘时的回退：fairy_id → (rank, skill_id, develop_duration)。
# 列语义按行值推断（rank 列 5、技能 id 列 13、建造秒列 17），与 ask 的 G10 证据
# 一致；表一旦落盘优先走 stc("5115")。
_FAIRY_TABLE_FALLBACK = {
    1: (2, '900110', 16200), 2: (2, '900111', 16500),
    3: (3, '900103', 10800), 4: (3, '756019', 11100),
    5: (5, '757047', 15000), 6: (3, '900104', 11400),
    7: (4, '756006', 12600), 8: (4, '900108', 12900),
    9: (4, '900109', 13200), 10: (5, '*8', 14400),
    11: (5, '*9', 14700), 12: (6, '*10', 19800),
    13: (6, '*23', 20100), 14: (6, '*12', 20400),
    15: (1, '1000002', 18000), 16: (1, '1000001', 18300),
    17: (1, '*15', 18600), 18: (2, '900117', 18600),
    19: (2, '900151', 18600), 20: (2, '900155', 18600),
    21: (6, '900157', 18600), 22: (6, '900165', 18600),
    23: (6, '*17', 18900), 24: (3, '900168', 15300),
    25: (3, '900159', 16800), 26: (1, '901001', 16200),
    27: (6, '*18', 18600), 28: (6, '*19', 18600),
    29: (2, '902378', 18600), 30: (6, '756031', 18600),
    31: (6, '*21', 18600), 32: (3, '757013', 18600),
    33: (6, '*22', 18600), 34: (2, '757120', 18600),
    35: (2, '757200', 18600), 36: (6, '*24', 18600),
    37: (3, '757249', 18600), 38: (2, '757261', 18600),
    39: (2, '757263', 18600), 40: (2, '757275', 18600),
    41: (2, '757281', 18600), 1001: (4, '900118', 18600),
    1002: (6, '*1002', 18600), 1003: (3, '900119', 18600),
    1004: (6, '*1004', 18600), 1005: (2, '900152', 18600),
    1006: (2, '900153', 18600), 1007: (2, '900158', 18600),
    1008: (2, '756045', 18600), 1009: (2, '757097', 18600),
    90001: (2, '0', 17400), 90002: (2, '501029', 17400),
    90003: (1, '*60000', 18600), 90004: (4, '900109', 13200),
}


# ---------------------------------------------------------------- 妖精制造（Fairy 族）
# 契约「批次2-8 妖精族 Fairy/*」（2026-10-15 实抓 + 反汇编定案）：
#   · Fairy/develop 实抓体（唯一一条，logs/mission_bodies.log 2026-10-15 16:13:55）：
#       {"build_slot":2,"build_multi":1,"mp":500,"ammo":500,"mre":500,"part":500,
#        "input_level":1,"build_heavy":1,"build_quick":0}
#     （与 RequestStartFairyDevelop::Request meta 95206 的 9 个字面量逐字一致）
#   · **Fairy/develop 响应根（r47 反汇编修订，meta 95207）**：按 build_quick
#     双分支——正常分支 dict 根 + 'equip_ids' 数组（元素层只读 'info'，info
#     内层读 equip_ids/equip_id/fairy_id/slot/type/passive_skill/quality_lv）；
#     快速分支数组根，元素 'fairy_with_user' 必须是单只妖精 dict
#     {fairy_with_user_id, fairy_id, passive_skill}（Fairy::.ctor 契约）。
#     旧「必须数组根」结论被推翻：回 dict 根崩（2026-10-15 crashlog）是因为
#     正常分支要 dict 根，而旧实现回的是数组根；'special_fairy_quickinput'
#     取值 = game_config_info.special_fairy_quickinput = 10，不是 0。
#   · 其余 JSON 端点：finishDevelop 读 'fairy_with_user'；finishAllDevelop 数组
#     响应（'fairy_with_user_add_list'/'cost_item3_num'，行读 fairy_with_user_id/
#     fairy_id/build_slot）；adjust 读 'passive_skill'；eatFairy 读 'add_fairy_exp'；
#     modExpUpdate 读 'mod_exp'。
#   · 明文 ack（SuccessHandleData 先 WWW::get_text 再 ConnectionController::
#     CheckONE(0x27ab950)，不解析响应体）：adjustConfirm(meta 95222/0x2b1a284) /
#     changeLock(95231/0x27e7044) / changeSkin(95241/0x27e75ac) /
#     modUpdate(95247/0x2b1b1d4) —— handler 回 [] 且必须同时进 gfserver.py
#     PLAIN_ACK_ROUTES，否则弹「程序运行错误」。
#   · L1：develop_fairy_act_info 是 **list**（equip 的是 dict），暂存
#     _fairy_build_pending（dict 键=slot，口径同 _equip_build_pending）。act 行
#     schema 无样本可抄（四个 l1 备份里该键都是 []），按 develop_equip_act_info
#     的行镜像（equip_id→fairy_id），**未经运行时验证**。
#   · 未实现（契约未定，见本批 blocked）：quickUpgrade / finishUpgrade /
#     retireFairy / setCollect（metadata 里无 Request*Fairy* 类可挂）、
#     skillUpgrade（SuccessHandleData 尾跳 XLua 桥，明文 ack 判定不能）。
FAIRY_CONTRACT_ITEM = 2        # 妖精制造契约（契约口径：item 2，同 Equip）
FAIRY_BUILD_MULTI_MAX = 10     # 单次批量制造上限（防超大 build_multi）
FAIRY_QUICK_ITEM = 3           # 快速制造契约（if_quick / 领取全部按只数扣）
FAIRY_MOD_EXP_ITEM = 55        # 心智升级经验道具（game_config fairy_mindupdate_expitem）
FAIRY_MOD_EXP_GAIN = 500       # 每张上表道具给的心智升级经验（同上）


def _fairy_mod_exp_item():
    """心智升级经验道具 → (item_id, 每张经验)。来源 game_config_info.
    fairy_mindupdate_expitem（本档 "55-500"）。"""
    for part in _game_config_str("fairy_mindupdate_expitem", "").split(";"):
        kv = part.split("-")
        if len(kv) == 2:
            try:
                return int(kv[0]), int(kv[1])
            except ValueError:
                continue
    return FAIRY_MOD_EXP_ITEM, FAIRY_MOD_EXP_GAIN


def _fairy_mod_lv(mod_exp):
    """mod_exp → 心智升级阶数。阈值 game_config fairy_mindupdate_exp
    （本档 "200,500,1000" → 阶 1/2/3）。"""
    lv = 0
    for thr in _game_config_str("fairy_mindupdate_exp", "").split(","):
        try:
            if int(mod_exp) >= int(thr):
                lv += 1
        except (TypeError, ValueError):
            continue
    return lv


def _fairy_default_passive_skill(d, fairy_id):
    """新妖精的默认天赋 id（int）。

    没有「fairy_id → 天赋池」的表可用（stc 里 fairy_in_ally_info 只覆盖 12 个
    fairy_id，且 35 行里 32 行是 910101；grep 全 stc 也找不到 9101xx 的天赋表），
    所以按数据可得性分级取：
      1) 本账号 L1 里同 fairy_id 行出现最多的 passive_skill（L1 实测每个
         fairy_id 都有确定的天赋：29→910106、35→757201…）；
      2) stc fairy_in_ally_info 里该 fairy_id 最低等级行的 passive_skill；
      3) 该表里出现最多的 passive_skill（兜底，本档 910101）；
      4) 都没有 → 0。
    """
    fid = str(fairy_id)
    tally = {}
    for row in (d.get("fairy_with_user_info") or {}).values():
        if not isinstance(row, dict) or str(row.get("fairy_id")) != fid:
            continue
        try:
            ps = int(row.get("passive_skill") or 0)
        except (TypeError, ValueError):
            ps = 0
        if ps:
            tally[ps] = tally.get(ps, 0) + 1
    if tally:
        return sorted(tally.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]
    best = 0
    best_lv = None
    tally = {}
    for r in _stc_objs("fairy_in_ally_info"):
        try:
            ps = int(r.get("passive_skill") or 0)
        except (TypeError, ValueError):
            continue
        if ps:
            tally[ps] = tally.get(ps, 0) + 1
        if str(r.get("fairy_id")) != fid:
            continue
        try:
            lv = int(r.get("fairy_lv") or 0)
        except (TypeError, ValueError):
            continue
        if best_lv is None or lv < best_lv:
            best_lv, best = lv, ps
    if best:
        return best
    if tally:
        return sorted(tally.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]
    return 0


# 妖精吃妖精的交换系数（G3）：官方 `GetFariyExpExchangeRatio` 面板值未落盘，
# 先用 0.5；game_config 若出现 fairy_eat_exp_ratio 则优先（实机对账只改这里）。
FAIRY_EAT_EXP_RATIO = 0.5
FAIRY_LV_MAX = 100


def _fairy_exp_cap():
    """fairy_exp_info 里 100 级的累计经验（表缺失 → 9,999,000，L1 满级实测值）。"""
    best = 0
    for r in _stc_objs("fairy_exp_info"):
        try:
            if int(r.get("id") or 0) == FAIRY_LV_MAX:
                return int(r.get("exp") or 0)
            best = max(best, int(r.get("exp") or 0))
        except (TypeError, ValueError):
            continue
    return best or 9999000


def _fairy_lv_by_exp(exp):
    """经验 → 妖精等级（stc fairy_exp_info 累计经验表，1..100）。"""
    lv = 1
    for r in _stc_objs("fairy_exp_info"):
        try:
            if int(r.get("exp") or 0) <= int(exp):
                lv = max(lv, int(r.get("id") or 1))
        except (TypeError, ValueError):
            continue
    return min(lv, FAIRY_LV_MAX)


def _fairy_exp_value(row):
    """被吃妖精折算的经验 = 当前等级累计经验 × 交换系数（G3）。

    旧实现按 100 级=9,999,000 全额折算，明显偏大；客户端
    `GetFariyExpExchangeRatio` 的具体值尚未落盘 → 用 FAIRY_EAT_EXP_RATIO
    常量（可被 game_config fairy_eat_exp_ratio 覆盖），实机飘字对账后只改这里。
    """
    try:
        lv = int(row.get("fairy_lv") or 1)
    except (TypeError, ValueError):
        lv = 1
    base = 0
    for r in _stc_objs("fairy_exp_info"):
        try:
            if int(r.get("id") or 0) == min(lv, FAIRY_LV_MAX):
                base = int(r.get("exp") or 0)
                break
        except (TypeError, ValueError):
            continue
    ratio = _game_config_float("fairy_eat_exp_ratio", FAIRY_EAT_EXP_RATIO)
    return max(0, int(math.floor(base * ratio + 1e-9)))


def _fairy_pool(d=None):
    """妖精制造出货池 = 5115（StcFairy）里 obtain_ids(col34) 含 '39' 的行。

    2026-11-16 纠错（用户澄清「妖精没有星级之分」）：5115 的 col5 是
    **type**（资源门槛分类），不是 rank。旧实现按 col5 当星级过滤 + 按
    0<fid<1000 过滤，都是错的：
      · 建造池 = obtain_ids 含 '39' 的 20 只（其余 5115,0 / 512,0 /
        303,317 是活动或联动，空串是测试行）；
      · 不再按 0<fid<1000 过滤（那是 offset_fairy_id 的误用）。
    返回 [(fairy_id, type)]；5115 不在盘时返回空（调用侧回退）。
    """
    out = []
    ids = set()
    for r in _stc_rows("5115"):
        try:
            fid, ftype = int(r[0]), int(r[5])
        except (IndexError, TypeError, ValueError):
            continue
        if "39" not in _obtain_flags(r, 34):
            continue
        if fid not in ids:
            ids.add(fid)
            out.append((fid, ftype))
    return out


def roll_fairy_id(d, input_level=0, build_heavy=0, costs=None):
    """妖精制造出货（2026-11-16 重写）：obtain=39 池按 type 门槛加权。

    · 池 = 5115 里 obtain_ids 含 '39' 的 20 只（无星级概念）；
    · type1-4 恒进池；type5 需人力型门槛、type6 需弹药型门槛（FAIRY_GATES，
      门槛已按用户要求放宽，见常量注释）；
    · 权重：type5/6 = 2，type1-4 = 1（用户要求特殊妖精更容易出），池内
      加权轮盘；不再有任何星级权重。
    · _formula_of 仍保留，只为取 develop_duration 与日志，不影响选池。
    """
    formula, lv, _special = _formula_of("fairy",
                                        {"input_level": input_level,
                                         "build_heavy": build_heavy}, costs)
    pool = _fairy_pool(d)
    if not pool:
        print("[develop] 妖精池为空（5115 不在盘或 obtain=39 无行）", flush=True)
        return 1
    mp, ammo, mre, part, total = _cost_quad(costs)
    weights = {}
    for fid, ftype in pool:
        gate = FAIRY_GATES.get(ftype)
        try:
            if gate is not None and not gate(mp, ammo, mre, part, total):
                continue
        except (TypeError, ValueError):
            continue
        weights[fid] = FAIRY_TYPE_WEIGHTS.get(ftype, 1.0)
    if not weights:
        # 门槛把 20 只全挡掉（资源极低）→ 退到 type1-4（恒进池）并打日志
        for fid, ftype in pool:
            if ftype in (1, 2, 3, 4):
                weights[fid] = 1.0
        print("[develop] 妖精门槛全挡（资源=%s）-> 退到 type1-4 池 %d 只"
              % ((mp, ammo, mre, part), len(weights)), flush=True)
    if not weights:
        weights = dict((fid, 1.0) for fid, _t in pool)
    fid = _wheel(weights)
    if not fid:
        return 1
    print("[develop] formula=%s lv=%s heavy=%s costs=%s -> fairy=%s type=%s "
          "dur=%s" % (formula["id"], lv, build_heavy, costs, fid,
                      dict(pool).get(fid),
                      _develop_duration("fairy", fid)), flush=True)
    return fid


def _fairy_exp_for_lv(fairy_lv):
    """妖精等级 → fairy_exp_info 该级累计经验（缺表回退满级 cap / 0）。"""
    try:
        lv = max(1, min(FAIRY_LV_MAX, int(fairy_lv)))
    except (TypeError, ValueError):
        lv = 1
    best = 0
    for r in _stc_objs("fairy_exp_info"):
        try:
            if int(r.get("id") or 0) <= lv:
                best = max(best, int(r.get("exp") or 0))
        except (TypeError, ValueError):
            continue
    if best <= 0 and lv >= FAIRY_LV_MAX:
        return _fairy_exp_cap()
    return best


def _new_fairy_row(d, fairy_id, passive_skill=0, fairy_lv=1, skill_lv=1):
    """新妖精行：schema 照抄 fairy_with_user_info 样本（L1 实测 37 行），
    实例 id = 既有键最大 +1（下限 6000000 段，避开实账号键段）。

    passive_skill / fairy_lv / skill_lv 供 5079.fairy_ids 奖励用
    （'26-0-100-5' = 妖精 26 + 默认天赋 + 100 级 + 技能 5 级，
    _parse_fairy_reward 解析）；普通制造/建造不传，保持 1 级/默认天赋。
    """
    fairies = d.setdefault("fairy_with_user_info", {})
    if not isinstance(fairies, dict):
        fairies = d["fairy_with_user_info"] = {}
    best = 6000000
    for k in fairies:
        try:
            best = max(best, int(k))
        except (TypeError, ValueError):
            pass
    try:
        lv = max(1, min(FAIRY_LV_MAX, int(fairy_lv or 1)))
    except (TypeError, ValueError):
        lv = 1
    ps = int(passive_skill or 0)
    if ps <= 0:
        ps = _fairy_default_passive_skill(d, fairy_id)
    pss = str(ps) if ps else ""
    cap = _fairy_skill_max(_fairy_skill_group(fairy_id))
    try:
        slv = max(1, min(int(cap), int(skill_lv or 1)))
    except (TypeError, ValueError):
        slv = 1
    row = {"id": str(best + 1), "user_id": str(state.ui(d).get("id") or ""),
           "fairy_id": str(fairy_id), "team_id": "0", "fairy_lv": str(lv),
           "fairy_exp": str(_fairy_exp_for_lv(lv)), "quality_lv": "1",
           "quality_exp": "0", "skill_lv": str(slv),
           "passive_skill": pss, "is_locked": "0",
           "equip_id": "0", "adjust_count": "0", "last_adjust": "0",
           "passive_skill_collect": pss, "skin": "0", "mod": "0",
           "mod_exp": "0", "is_collect": "0"}
    fairies[row["id"]] = row
    return row


def _fairy_table(d):
    """妖精整表（响应口径）：L1 fairy_with_user_info 逐行补
    'fairy_with_user_id'（= 实例 id，契约 meta 95207 的字面量），供客户端整表重建。"""
    fairies = d.get("fairy_with_user_info") or {}
    out = {}
    if isinstance(fairies, dict):
        for k, row in fairies.items():
            if isinstance(row, dict):
                r = dict(row)
                r["fairy_with_user_id"] = str(k)
                out[k] = r
            else:
                out[k] = row
    return out


def _fairy_act_rows(d):
    """develop_fairy_act_info 行列表（L1 原生键，**list**）。"""
    acts = d.get("develop_fairy_act_info")
    if not isinstance(acts, list):
        acts = d["develop_fairy_act_info"] = []
    return acts


def _collect_fairy(d, slot, quick, quick_num=1):
    """取出 _fairy_build_pending 该口的妖精 → 建 fairy 行 → 移除 act 行。

    领取闸门见 _collect_gate：已完成（start_time + 5115 develop_duration
    <= now）直接领；未完成时只有 quick 为真且快速契约够扣 quick_num 张才领。
    不满足 → 返回 (slot, None, 0)，不发放产物、不清 act/pending。
    quick=True **只在真正领到产物后**扣快速制造契约（item 3，扣 quick_num 张）；
    契约不足（_pay_quick_item 回 ok=False）时同样不发放、不清 act/pending。
    返回 (slot, 新行或 None, 实扣 item3)。"""
    allowed, pay_quick = _collect_gate(d, "fairy", slot, quick, quick_num)
    if not allowed:
        return (slot, None, 0)
    pending = d.get("_fairy_build_pending")
    if not isinstance(pending, dict):
        pending = d["_fairy_build_pending"] = {}
    fid = 0
    try:
        fid = int(pending.get(str(slot), 0) or 0)
    except (TypeError, ValueError):
        fid = 0
    act_fid = 0
    for a in _fairy_act_rows(d):
        if isinstance(a, dict) and str(a.get("build_slot")) == str(slot):
            try:
                act_fid = int(a.get("fairy_id") or 0)
            except (TypeError, ValueError):
                act_fid = 0
            break             # 老 act 行（pending 丢了）也能领
    fid = fid or act_fid
    if not fid:
        return (slot, None, 0)
    paid = 0
    if pay_quick:
        paid, ok = _pay_quick_item(d, quick_num)
        if not ok:
            # 契约不足：不发放、不动 pending/act（只补不清）
            return (slot, None, 0)
    pending.pop(str(slot), None)
    acts = _fairy_act_rows(d)
    acts[:] = [a for a in acts
               if not (isinstance(a, dict)
                       and str(a.get("build_slot")) == str(slot))]
    # 妖精与装备共用 102 制造室：建造列与 act 条数同步（口径同登录对账）
    _sync_outhouse_build(d, "102")
    return (slot, _new_fairy_row(d, fid), paid)


def _fairy_info_row(d, fairy_id, slot):
    """Fairy/develop 响应元素里的 'info'（契约 responseKeys：info 读
    fairy_id/slot/type/passive_skill/quality_lv/equip_id/equip_ids）。
    type 契约未定语义 → 0（同 Equip/develop 响应口径）。"""
    return {"fairy_id": int(fairy_id or 0), "slot": int(slot or 0), "type": 0,
            "passive_skill": _fairy_default_passive_skill(d, fairy_id),
            "quality_lv": 1, "equip_id": 0, "equip_ids": []}


def _fairy_quickinput():
    """'special_fairy_quickinput' 的取值 = game_config_info.special_fairy_quickinput
    （本档 10）；缺表回 0。"""
    return _game_config_int("special_fairy_quickinput", 0)


@handler("Fairy/develop")
def fairy_develop(uid, req):
    """妖精制造（工厂→妖精制造→SLOT 开始→配方面板→开始制造）。

    请求（实抓 2026-10-15 16:13:55，logs/mission_bodies.log）：
      {"build_slot":2,"build_multi":1,"mp":500,"ammo":500,"mre":500,"part":500,
       "input_level":1,"build_heavy":1,"build_quick":0}
    批量面板实抓（2026-10-20 20:04:38）：
      {"build_slot":0,"build_multi":4,"mp":500,...,"build_quick":1}
    扣四资源 mp/ammo/mre/part **× build_multi**（mp 等是**每件**成本：
    95206 Request 直接写 FactoryResourceController::get_costSpFairyMp() 不乘
    （0x263e4ec），批量面板显示总量是 SetResourceTest 0x2aa8098 本地
    `mul developNum`；客户端响应后本地 set_mp(mp - count*per)（95207 尾部
    0x263ef94 `msub w1, w24, w22, w21`，ammo/mre/part 同款）——服务端必须
    扣同口径总量，只扣一次会少扣 (multi-1)×per）+ 妖精制造契约（item 2，
    同 Equip 口径；扣 multi 张），写 L1 `develop_fairy_act_info`（**list**）并把
    产物暂存 `_fairy_build_pending`（dict 键=slot，收集时落 fairy_with_user_info）。
    build_multi>1 = 批量制造（从 build_slot 起连续占 n 个槽，每槽一只；
    实抓批量 build_slot=0 → max(1,0)=1 起连占）。妖精与装备**共用同一批
    制造栏位**（同 max_equip_build_slot 空间）：占用集合并上装备侧
    `_equip_build_pending` + `develop_equip_act_info`，并用
    state.ui(d)["max_equip_build_slot"] 校验 slot+i 不越界；被占用或越界
    **整单拒绝**（旧实现只清同槽妖精 act 行就落账，2 个空栏也能造 4 只）。
    build_heavy 影响公式池星级（G10）；build_quick=1 时立即领取并逐只扣
    item 3 × special_fairy_quickinput（本档 10，95207 客户端本地 msub 同款；
    只在真正领到产物时扣）。
    记账守卫：mp/ammo/mre/part 为负或余额不足（按 ×multi 总量）→ 整单拒绝；
    build_multi 上限 FAIRY_BUILD_MULTI_MAX（10），超限同样不扣资源、不写
    制造行；槽位占用/越界 → 整单拒绝。

    响应（meta 95207 RequestStartFairyDevelop::SuccessJsonHandleData 反汇编
    契约，r47 修复）：按请求 build_quick 双分支——
    · 正常分支（build_quick=0，this+0x44==0）：**dict 根**，'equip_ids' 必须
      是**长度 ≥ 请求数**的数组且每元素为 dict{slot, info}（info 形状=
      _fairy_info_row，与循环1 读取键完全对齐）。旧实现回数组根 →
      root['equip_ids'] 取不到，工厂界面崩。2026-11-19 dis_one 95207 复核：
      0x263e89c 读 [x19+0x44] 分支；正常分支 0x263e92c→0x263e94c
      get_Item("equip_ids")（0x79c7000+0x1e8）→ **dict 根有实机依据**；
      docs/re2/factory_research.md 6.3「根是数组」描述的是快速分支（元素
      键 info/fairy_with_user/special_fairy_quickinput 与 0x263eca0 一致），
      两处不矛盾，正常分支保持 dict 根不动。
    · 快速分支（build_quick=1，this+0x44!=0）：客户端读
      Data::GetInt('special_fairy_quickinput') 后按**数组根** int 下标遍历，
      元素含 'fairy_with_user' 时必须是**单只妖精** dict{fairy_with_user_id,
      fairy_id, passive_skill}（Fairy::.ctor 契约）；旧实现塞 _fairy_table
      整表 dict，口径错位。无产物兜底元素**不带** fairy_with_user 键
      （Contains 为假 → 循环2 跳过，不触发查表 NRE）。
    非明文 ack。
    """
    # 请求键一律按缺省容错：**不能**在解析失败时回空结构——客户端
    # json[0] / json["info"] 取不到就抛（空数组 → ArgumentOutOfRange、
    # 缺键 → KeyNotFoundException），照样崩工厂界面。
    slot = _arg_int(req.get("build_slot"), 1)
    multi = _arg_int(req.get("build_multi"), 1)
    mp = _arg_int(req.get("mp"), 0)
    ammo = _arg_int(req.get("ammo"), 0)
    mre = _arg_int(req.get("mre"), 0)
    part = _arg_int(req.get("part"), 0)
    level = _arg_int(req.get("input_level"), 0)
    heavy = _arg_int(req.get("build_heavy"), 0)
    build_quick = bool(_arg_int(req.get("build_quick"), 0))
    slot = max(1, slot if slot is not None else 1)
    multi = max(1, multi if multi is not None else 1)
    bad = (None in (mp, ammo, mre, part, level, heavy)
           or min(mp, ammo, mre, part) <= 0 or level < 0 or heavy < 0)
    if bad:
        state.log_note("Fairy/develop 非法请求，整单拒绝 mp=%r ammo=%r mre=%r "
                       "part=%r level=%r heavy=%r"
                       % (req.get("mp"), req.get("ammo"), req.get("mre"),
                          req.get("part"), req.get("input_level"),
                          req.get("build_heavy")))
    # 快速制造契约单只扣量 = special_fairy_quickinput（本档 10）。反汇编
    # 95207：build_quick=1 时客户端**无条件**本地 set_quickDevelop(quick -
    # multi*qi)（0x263ec88 msub→0x263e894 set_quickDevelop），与服务端对齐；
    # 95210 立即完成同款扣 qi（0x2b1a86c），95214 领取全部按响应
    # cost_item3_num 扣（0x2e8b8b0）。
    qi = _fairy_quickinput()
    # 妖精池判据（FAIRY_GATES type5/type6）与 _formula_of 的 special 池判定
    # 都吃 costs：漏传 → _cost_quad(None) 全 0 → type5/6 两个门槛恒 False，
    # 5115 池里 7 只 type5/6 被确定性排除（2026-11-16 修）。
    costs = {"mp": mp, "ammo": ammo, "mre": mre, "part": part}

    def apply(d):
        if bad:
            return {"why": "bad-request", "built": [], "quick_rows": []}
        if multi > FAIRY_BUILD_MULTI_MAX:
            return {"why": "multi-range:%d>%d"
                           % (multi, FAIRY_BUILD_MULTI_MAX), "built": [],
                    "quick_rows": []}
        total = {"mp": mp * multi, "ammo": ammo * multi,
                 "mre": mre * multi, "part": part * multi}
        ok, why = _wallet_payable(d, total)
        if not ok:
            return {"why": why, "built": [], "quick_rows": []}
        # 妖精与装备共用同一批制造栏位（同 max_equip_build_slot 空间）：占用
        # 集合并上装备侧 _equip_build_pending（dict 键=slot）与
        # develop_equip_act_info（dict 键=slot），再加妖精侧 pending + act
        # 行；用 max_equip_build_slot 校验 slot+i 不越界。被占用或越界整单
        # 拒绝（不部分落账）。
        try:
            max_slot = int(state.ui(d).get("max_equip_build_slot") or 0)
        except (TypeError, ValueError):
            max_slot = 0
        occupied = set((d.get("_fairy_build_pending") or {}).keys())
        occupied |= set((d.get("_equip_build_pending") or {}).keys())
        occupied |= set(_equip_acts(d).keys())
        for a in _fairy_act_rows(d):
            if isinstance(a, dict):
                occupied.add(str(a.get("build_slot") or ""))
        slots = _multi_slots(d, slot, multi, max_slot, occupied)
        if slots is None:
            return {"why": "slot-range", "built": [], "quick_rows": []}
        # 妖精制造契约 item 2 × multi：不足整单拒绝（旧实现直接扣成负数）。
        cok, cwhy = _contract_payable(d, FAIRY_CONTRACT_ITEM, multi)
        if not cok:
            return {"why": cwhy, "built": [], "quick_rows": []}
        # build_quick 时每只立刻扣 item 3 × qi：整单先预检 qi×multi，
        # 避免「落了几只、剩下契约不足」的半单状态。
        if build_quick and not _develop_quick_ok(d, qi * multi):
            return {"why": "no-quick-contract:%d>%d"
                           % (qi * multi, _item_num(d, QUICK_DEVELOP_ITEM)),
                    "built": [], "quick_rows": []}
        # 四资源按**每件×build_multi** 扣：请求体 mp 是每件成本（95206 直接
        # 写 get_costSpFairyMp()），客户端响应后本地 set_mp(mp - count*per)
        # （95207 尾部 0x263ef94 msub，四资源同款）——服务端扣同口径总量。
        state.add_wallet(d, mp=-total["mp"], ammo=-total["ammo"],
                         mre=-total["mre"], part=-total["part"])
        acts = _fairy_act_rows(d)
        pending = d.get("_fairy_build_pending")
        if not isinstance(pending, dict):
            pending = d["_fairy_build_pending"] = {}
        out = []
        for s in slots:
            fid = roll_fairy_id(d, input_level=level, build_heavy=heavy,
                                costs=costs)
            row = {"fairy_id": str(fid), "build_slot": int(s),
                   "user_id": state.ui(d).get("id"), "start_time": state.now(),
                   "mp": str(mp), "ammo": str(ammo), "mre": str(mre),
                   "part": str(part), "input_level": level, "core": 0,
                   "item_num": 0, "is_produce": 1}
            acts[:] = [a for a in acts
                       if str((a or {}).get("build_slot")) != str(s)]
            acts.append(row)
            pending[str(s)] = str(fid)
            state.add_item(d, FAIRY_CONTRACT_ITEM, -1)
            out.append((s, fid))
        # 妖精与装备共用 102 制造室：建造列与 act 条数同步（口径同登录对账）
        _sync_outhouse_build(d, "102")
        # 任务进度：妖精制造（develop_all 是「制造三线各扣一次」的公共键；
        # 妖精没有单独的 develop_* 键，只记 develop_all）。n=multi 按只数记。
        # 5188 identity=9「进行3次强化或开发」（type=upgrade_value, count=3）
        # 的官方文案含开发，妖精开发同处记 upgrade_value（与 fairy_adjust /
        # fairy_eat_fairy 的 5188 identity 10/11 并列）。
        _quest_tick(d, "develop_all", n=multi)
        _quest_tick(d, "upgrade_value", n=multi)
        qrows = []
        if build_quick:
            # 批量面板直接快速制造：立即落 fairy 行并按只数扣 item 3（每只
            # qi=10，对齐客户端本地 msub 扣减）；收集 (slot, 新行) 供快速
            # 分支响应的单只 fairy_with_user 用。
            for s, _fid in list(out):
                _s, row, _paid = _collect_fairy(d, s, True, qi)
                if row:
                    qrows.append((s, row))
        return {"why": "", "built": out, "quick_rows": qrows}

    res = state.mutate(
        apply, "Fairy/develop slot=%s multi=%s mp=%d ammo=%d mre=%d part=%d"
               % (slot, multi, mp, ammo, mre, part))
    if not isinstance(res, dict):
        res = {"why": "err", "built": [], "quick_rows": []}
    built = res.get("built") or []
    qrows = res.get("quick_rows") or []
    if res.get("why"):
        state.log_note("Fairy/develop 未落账 slot=%s multi=%s 原因=%s"
                       % (slot, multi, res["why"]))
    state.log_note("Fairy/develop -> %s" % (built,))
    print("[fairy] develop slot=%s multi=%s -> %s" % (slot, multi, built),
          flush=True)
    d = state.load()
    if build_quick:
        # 快速分支（meta 95207 this+0x44!=0）：**数组根**，int 下标遍历；
        # 元素 fairy_with_user = 单只妖精 dict（Fairy::.ctor 契约三键）。
        items = []
        for idx, (s, fid) in enumerate(built or []):
            row = None
            if idx < len(qrows) and qrows[idx][0] == s:
                row = qrows[idx][1]
            fwu = {}
            if row:
                try:
                    fwu = {"fairy_with_user_id": int(row.get("id") or 0),
                           "fairy_id": int(row.get("fairy_id") or 0),
                           "passive_skill": int(row.get("passive_skill")
                                                or 0)}
                except (TypeError, ValueError):
                    fwu = {}
            elem = {"info": _fairy_info_row(d, fid, s),
                    "special_fairy_quickinput": qi}
            if fwu:
                elem["fairy_with_user"] = fwu
            items.append(elem)
        if not items:      # 兜底：请求坏了也要给一个合法元素
            items = [{"info": _fairy_info_row(d, 0, slot),
                      "special_fairy_quickinput": qi}]
        return items
    # 正常分支（meta 95207 this+0x44==0）：**dict 根** + equip_ids 数组。
    # 2026-11-15 反汇编修正：循环1 逐元素读 **元素层 'slot'**（0x263ea98
    # get_Item(x23=元素,'slot') → DevelopAction+0x1c）——元素层缺 slot 会
    # 中途抛异常（客户端吞掉但卡片不刷新，实机复现）；info 层五键
    # equip_id/fairy_id/type/passive_skill/quality_lv = _fairy_info_row。
    infos = [(s, _fairy_info_row(d, fid, s)) for s, fid in (built or [])]
    if not infos:      # 兜底：失败也要填满 multi 个合法元素（循环1 上界=请求数）
        infos = [(slot + i, _fairy_info_row(d, 0, slot + i))
                 for i in range(multi)]
    return {"equip_ids": [{"slot": int(s), "info": i} for s, i in infos],
            "special_fairy_quickinput": qi}


@handler("Fairy/finishDevelop")
def fairy_finish_develop(uid, req):
    """妖精制造单个领取。请求 {build_slot, if_quick}（反汇编
    RequestFairyDevelopFinish::Request meta 95209/VA 0x2b1a42c）。
    if_quick=1 = 立即完成，客户端在 SuccessJsonHandleData 里无条件本地
    set_quickDevelop(quick - special_fairy_quickinput)（95210 0x2b1a7d8
    this+0x3c 分支 → 0x2b1a86c），服务端同步扣同数（本档 10）。
    响应（meta 95210/VA 0x2b1a6c4 反汇编，2026-11-15 修正）：dict 根，
    **'fairy_with_user' 是单个 Long**（新妖精 fairy_with_user_id，
    0x2b1a8a0 get_Item → 0x2b1a8b4 get_Long → Fairy::.ctor）——旧「整表
    dict」会让 get_Long 抛 InvalidOperationException；客户端随后自行移除
    本地 DevelopAction（0x2b1a9b8）→ 卡片自动清空。无产物兜底回 0
    （get_Long(0) 合法；客户端本地有 DevelopAction 才会发本请求，正常流程
    到不了这个兜底）。'special_fairy_quickinput' 客户端读 Data::GetInt，
    响应里不需要。非明文 ack。
    """
    try:
        slot = int(req.get("build_slot") or 1)
    except (TypeError, ValueError):
        slot = 1
    try:
        quick = bool(int(req.get("if_quick") or 0))
    except (TypeError, ValueError):
        quick = False
    qi = _fairy_quickinput()

    s, row, paid = state.mutate(
        lambda d: _collect_fairy(d, slot, quick, qi),
        "Fairy/finishDevelop slot=%s quick=%s" % (slot, quick))
    state.log_note("Fairy/finishDevelop slot=%s -> fairy=%s paid_item3=%s"
                   % (slot, (row or {}).get("id"), paid))
    print("[fairy] finishDevelop slot=%s quick=%s -> %s"
          % (slot, quick, (row or {}).get("id")), flush=True)
    try:
        fwuid = int((row or {}).get("id") or 0)
    except (TypeError, ValueError):
        fwuid = 0
    return {"fairy_with_user": fwuid}


@handler("Fairy/finishAllDevelop")
def fairy_finish_all_develop(uid, req):
    """妖精制造领取全部。请求 {if_quick}（反汇编 RequestGetAllDevelopFairy::
    Request meta 95213/VA 0x2e8b464，字段 isUseQuickBuild）。一次性领取全部槽位。
    响应（meta 95214/VA 0x2e8b694 反汇编，2026-11-15 修正）：**dict 根**，
    'fairy_with_user_add_list'（数组；每行客户端 Contains 'fairy_id' 与
    'fairy_with_user_id' 双检后读 fairy_id/build_slot(int)/
    fairy_with_user_id(long)，Fairy::.ctor 入列 + 移除对应 DevelopAction）
    + 'cost_item3_num'（int，客户端本地 set_quickDevelop(quick - 本值)，
    0x2e8b8b0）——旧「数组根 [{...}]」会让 get_Item('fairy_with_user_add_list')
    直接抛。列表空 → 客户端 LightMessageTips「没有可领取」后正常 return
    （0x2e8b7ec），不崩。if_quick=1 每只扣 item3 × special_fairy_quickinput
    （本档 10），与 cost_item3_num 同源。非明文 ack。

    只领「已完成」的槽（start_time + _develop_duration("fairy", fairy_id)
    <= now，见 _develop_collectible）。未完成的槽：if_quick 为真且快速契约
    够扣 qi 张时才领（付费跳倒计时），否则**跳过**（不领、不清 act/pending）。
    """
    try:
        quick = bool(int(req.get("if_quick") or 0))
    except (TypeError, ValueError):
        quick = False
    qi = _fairy_quickinput()

    def apply(d):
        slots = set()
        pending = d.get("_fairy_build_pending")
        if isinstance(pending, dict):
            slots |= set(pending.keys())
        for a in _fairy_act_rows(d):
            if isinstance(a, dict) and a.get("build_slot") is not None:
                slots.add(str(a.get("build_slot")))

        def order(x):
            try:
                return int(x)
            except (TypeError, ValueError):
                return 0

        out = []
        paid_total = 0
        skipped = 0
        for s in sorted(slots, key=order):
            # 领取闸门在 _collect_fairy 内部（_collect_gate）
            s, row, paid = _collect_fairy(d, s, quick, qi)
            paid_total += paid
            if row:
                r = dict(row)
                r["fairy_with_user_id"] = str(row.get("id"))
                r["build_slot"] = s
                out.append(r)
            else:
                skipped += 1
        if skipped:
            state.log_note("Fairy/finishAllDevelop 跳过未完成槽 %d 个" % skipped)
        return out, paid_total

    rows, paid_total = state.mutate(
        apply, "Fairy/finishAllDevelop quick=%s" % quick) or ([], 0)
    state.log_note("Fairy/finishAllDevelop quick=%s -> %s paid_item3=%s"
                   % (quick, [r.get("id") for r in rows], paid_total))
    print("[fairy] finishAllDevelop quick=%s -> n=%s paid=%s"
          % (quick, len(rows), paid_total), flush=True)
    return {"fairy_with_user_add_list": rows,
            "cost_item3_num": paid_total}


def _fairy_adjust_cost(adjust_count):
    """妖精校准成本 → ({ammo, mre}, 点券数)。

    game_config `fairy_rectify_cost = "600,600,600,200,60"`：按客户端
    ResearchFairyCalibrationController 的字段 costAmmo/costMre/costVoucher，
    取第 2 值（ammo 600）、第 3 值（mre 600）、第 5 值（voucher 兜底 60）。
    voucher 档位复用 `rectify_voucher_cost = "1-5,2-10"`，key = adjust_count+1。
    """
    nums = []
    for x in _game_config_str("fairy_rectify_cost").split(","):
        try:
            nums.append(int(x.strip()))
        except ValueError:
            nums.append(0)
    ammo = nums[1] if len(nums) > 1 else 600
    mre = nums[2] if len(nums) > 2 else 600
    voucher = nums[4] if len(nums) > 4 else 60
    tier = int(adjust_count or 0) + 1
    for part in _game_config_str("rectify_voucher_cost").split(","):
        kv = part.strip().split("-")
        if len(kv) == 2:
            try:
                if int(kv[0]) == tier:
                    voucher = int(kv[1])
            except ValueError:
                continue
    cost = {}
    if ammo:
        cost["ammo"] = ammo
    if mre:
        cost["mre"] = mre
    return cost, voucher


def _fairy_request_skill(req):
    """请求里客户端已选的天赋（passive_skill / btSklCfg）→ int 或 0。"""
    for key in ("passive_skill", "btSklCfg", "skill"):
        v = req.get(key)
        if isinstance(v, dict):
            v = v.get("passive_skill") or v.get("skill") or v.get("id")
        elif isinstance(v, list):
            v = v[0] if v else 0
            if isinstance(v, dict):
                v = v.get("passive_skill") or v.get("skill") or v.get("id")
        try:
            iv = int(v)
            if iv:
                return iv
        except (TypeError, ValueError):
            continue
    return 0


@handler("Fairy/adjust")
def fairy_adjust(uid, req):
    """妖精校准。请求 {fairy_with_user_id}（反汇编 RequestFairyCalibration::
    Request meta 95218/VA 0x2b19cd8）。响应读 'passive_skill'（meta 95219/
    VA 0x2b19ec0）= 新天赋 id。

    天赋池口径（契约未定，无表可查）：取该行 `passive_skill_collect`（L1 实测
    = 该妖精历次校准累积出的天赋 id，随 adjust_count 增长）∪ 当前 passive_skill；
    池里不足两个时退回全账号 collect 的并集。选中项写回 passive_skill 并累加
    collect/adjust_count/last_adjust。
    G4：ammo/mre 各 -600（_fairy_adjust_cost，来自 fairy_rectify_cost），
    item 44 按 rectify_voucher_cost 档位扣（首档 5，兜底 60）；资源/点券
    不足按持有点到为止 + 留痕（不写负数）。请求带 btSklCfg/passive_skill 时
    优先采用客户端给的天赋。非明文 ack。
    """
    key = str(req.get("fairy_with_user_id") or "")

    def apply(d):
        fairies = d.get("fairy_with_user_info") or {}
        row = fairies.get(key) if isinstance(fairies, dict) else None
        if not isinstance(row, dict):
            return {"skill": 0, "why": "no-fairy"}

        def tokens(v):
            return [x for x in str(v or "").split(",") if x and x != "0"]

        try:
            count = int(row.get("adjust_count") or 0)
        except (TypeError, ValueError):
            count = 0
        cost, voucher = _fairy_adjust_cost(count)
        paid_cost = _pay_wallet(d, cost)
        have = _item_num(d, EQUIP_CALIBRATION_ITEM)
        paid_voucher = min(have, voucher)
        if paid_voucher:
            state.add_item(d, EQUIP_CALIBRATION_ITEM, -paid_voucher)
        if paid_voucher < voucher:
            state.log_note("Fairy/adjust 校准点券(44) 不足：需 %d 有 %d 实扣 %d"
                           % (voucher, have, paid_voucher))
        cur = str(row.get("passive_skill") or "")
        client_skill = _fairy_request_skill(req)
        if client_skill:
            new = str(client_skill)
        else:
            pool = tokens(row.get("passive_skill_collect"))
            if cur and cur != "0" and cur not in pool:
                pool.append(cur)
            if len(pool) < 2:                  # 池太小 → 全账号天赋并集
                for r in (fairies or {}).values():
                    if not isinstance(r, dict):
                        continue
                    for x in tokens(r.get("passive_skill_collect")):
                        if x not in pool:
                            pool.append(x)
                    x = str(r.get("passive_skill") or "")
                    if x and x != "0" and x not in pool:
                        pool.append(x)
            cands = [p for p in pool if p != cur] or pool
            new = random.choice(cands) if cands else cur
        row["passive_skill"] = new
        got = tokens(row.get("passive_skill_collect"))
        if new and new not in got:
            got.append(new)
            row["passive_skill_collect"] = ",".join(got)
        row["adjust_count"] = str(count + 1)
        row["last_adjust"] = str(state.now())
        try:
            iv = int(new)
        except (TypeError, ValueError):
            iv = 0
        # 任务进度：5188 identity=10「进行1次装备或妖精的校准」
        # （type=adjust_equip, count=1，官方文案含妖精）——Equipment/adjust
        # 之外 Fairy/adjust 也记；adjust_fairy 是旧键，保留。
        _quest_tick(d, "adjust_fairy")
        _quest_tick(d, "adjust_equip")
        return {"skill": iv, "old": cur, "new": new, "why": "",
                "cost": paid_cost, "voucher": paid_voucher,
                "adjust_count": count + 1}

    res = state.mutate(apply, "Fairy/adjust fairy=%s" % key)
    if not isinstance(res, dict):
        res = {"skill": 0, "why": "err"}
    if res.get("why"):
        state.log_note("Fairy/adjust 未落账 fairy=%s 原因=%s" % (key, res["why"]))
    print("[fairy] adjust fairy=%s -> %s old=%s cost=%s voucher=%s count=%s %s"
          % (key, res.get("new"), res.get("old"), res.get("cost"),
             res.get("voucher"), res.get("adjust_count"), res.get("why")),
          flush=True)
    d = state.load()
    return {"passive_skill": int(res.get("skill") or 0),
            "fairy_with_user": _fairy_table(d)}


@handler("Fairy/adjustConfirm")
def fairy_adjust_confirm(uid, req):
    """妖精校准确认。**明文 ack**：SuccessHandleData（meta 95222/VA 0x2b1a284）
    在 0x2b1a308 调 UnityEngine.WWW::get_text、0x2b1a33c 调
    ConnectionController::CheckONE(0x27ab950)，之后直接写本地字段 [x21+0x80]
    (skillGroupId)，**不解析响应体** → 必须回 [] 且进 gfserver.py
    PLAIN_ACK_ROUTES（挂 '#'+gzip 会 CheckONE 失败 → 弹「程序运行错误」）。
    请求键反汇编只定到 {fairy_with_user_id}（+ 已选 skill，键名未定），故本
    handler 不改状态（新天赋已由 Fairy/adjust 落 L1）。
    """
    return []


@handler("Fairy/changeLock")
def fairy_change_lock(uid, req):
    """妖精上锁/解锁。**明文 ack**：SuccessHandleData（meta 95231/VA 0x27e7044）
    含 WWW::get_text + CheckONE，不解析体 → 回 [] 且进 PLAIN_ACK_ROUTES。
    请求键未定（该次 scan 只读到 'in_data'/'lock'/'unlock' 噪声，契约明确不采信）
    → 不改状态，见本批 blocked。
    """
    return []


@handler("Fairy/changeSkin")
def fairy_change_skin(uid, req):
    """妖精换皮肤。请求 {fairy_with_user_id, skin_id}（反汇编 RequestChangeFairySkin::
    Request meta 95240/VA 0x27e7350）。**明文 ack**：SuccessHandleData（meta 95241/
    VA 0x27e75ac）含 WWW::get_text + CheckONE，不解析体 → 回 [] 且进
    PLAIN_ACK_ROUTES。响应不解析但换装要落 L1，否则重登回滚：写 fairy 行 `skin`
    + 把 skin_id 入袋 `fairy_skin_with_user_info`（L1 实测该键是
    [{"skin_id": "1"}, …] 列表）。
    """
    key = str(req.get("fairy_with_user_id") or "")
    try:
        skin = int(req.get("skin_id") or 0)
    except (TypeError, ValueError):
        skin = 0
    if key and skin:
        def apply(d):
            fairies = d.get("fairy_with_user_info") or {}
            row = fairies.get(key) if isinstance(fairies, dict) else None
            if isinstance(row, dict):
                row["skin"] = str(skin)
            skins = d.setdefault("fairy_skin_with_user_info", [])
            if isinstance(skins, list) and not any(
                    isinstance(s, dict) and str(s.get("skin_id")) == str(skin)
                    for s in skins):
                skins.append({"skin_id": str(skin)})
            return skin

        state.mutate(apply, "Fairy/changeSkin fairy=%s skin=%s" % (key, skin))
        state.log_note("Fairy/changeSkin fairy=%s -> skin=%s" % (key, skin))
    return []


def _fairy_ref(x):
    """请求里的妖精引用（int / "123" / {"fairy_with_user_id":123}）→ str。"""
    if isinstance(x, (list, tuple)):
        x = x[0] if x else 0
    if isinstance(x, dict):
        x = x.get("fairy_with_user_id") or x.get("id") or 0
    return str(x or "")


@handler("Fairy/eatFairy")
def fairy_eat_fairy(uid, req):
    """妖精强化（吃其它妖精换经验）。请求 {fairy_with_user_id, food}
    （反汇编 RequestFairyStrengthenController::Request meta 95224/VA 0x2b1c448，
    字段 mainFairy/listFairy）。响应读 'add_fairy_exp'（meta 95225/VA 0x2b1c748，
    +get_Int）。非明文 ack。

    G3：同时接受 `mainFairy`/`listFairy` 与旧键 `fairy_with_user_id`/`food`
    （客户端换字段名时不会整单空转）。food 守卫：不存在 / 自身 / is_locked=1 /
    team_id≠0 → 任一不合法**整单拒绝**（不删行、不加经验），并留痕。
    经验 = 被吃妖精等级累计经验 × FAIRY_EAT_EXP_RATIO；主妖精按 100 级封顶，
    到顶后 add_fairy_exp 回实际增量（0），不写负数/溢出。
    """
    raw_main = req.get("fairy_with_user_id")
    if raw_main in (None, "", 0, "0"):
        raw_main = req.get("mainFairy")
    main_key = _fairy_ref(raw_main)
    raw = req.get("food")
    if raw in (None, "", [], {}):
        raw = req.get("listFairy") or []
    if isinstance(raw, dict):
        raw = list(raw.keys())
    elif not isinstance(raw, list):
        raw = [raw] if raw else []
    keys = []
    for x in raw:
        k = _fairy_ref(x)
        if k and k not in ("", "0") and k != main_key and k not in keys:
            keys.append(k)

    def apply(d):
        fairies = d.get("fairy_with_user_info") or {}
        if not isinstance(fairies, dict):
            return {"gain": 0, "why": "no-table"}
        main = fairies.get(main_key)
        if not isinstance(main, dict):
            return {"gain": 0, "why": "no-main"}
        if not keys:
            return {"gain": 0, "why": "no-food"}
        rows = []
        for k in keys:
            row = fairies.get(k)
            if not isinstance(row, dict):
                return {"gain": 0, "why": "missing-food:%s" % k}
            if str(row.get("is_locked") or "0") == "1":
                return {"gain": 0, "why": "locked-food:%s" % k}
            if str(row.get("team_id") or "0") not in ("", "0"):
                return {"gain": 0, "why": "team-food:%s" % k}
            rows.append((k, row))
        gain = sum(_fairy_exp_value(r) for _k, r in rows)
        if gain <= 0:
            return {"gain": 0, "why": "zero-gain"}
        try:
            old = int(main.get("fairy_exp") or 0)
        except (TypeError, ValueError):
            old = 0
        cap = _fairy_exp_cap()
        new = min(old + gain, cap) if cap > 0 else old + gain
        for k, _row in rows:
            fairies.pop(k, None)
        main["fairy_exp"] = str(new)
        main["fairy_lv"] = str(_fairy_lv_by_exp(new))
        # 任务进度：5188 identity=11「进行3次装备或妖精的强化」
        # （type=upgrade_equip, count=3，官方文案含妖精）；eat_fairy 旧键保留。
        _quest_tick(d, "eat_fairy")
        _quest_tick(d, "upgrade_equip")
        return {"gain": new - old, "why": "", "old": old, "new": new,
                "lv": main["fairy_lv"],
                "ratio": _game_config_float("fairy_eat_exp_ratio",
                                            FAIRY_EAT_EXP_RATIO)}

    res = state.mutate(apply, "Fairy/eatFairy main=%s food=%s"
                       % (main_key, keys))
    if not isinstance(res, dict):
        res = {"gain": 0, "why": "err"}
    if res.get("why"):
        state.log_note("Fairy/eatFairy 未落账 main=%s food=%s 原因=%s"
                       % (main_key, keys, res["why"]))
    print("[fairy] eatFairy main=%s food=%s add=%s ratio=%s lv=%s %s"
          % (main_key, keys, res.get("gain"), res.get("ratio"),
             res.get("lv"), res.get("why")), flush=True)
    d = state.load()
    return {"add_fairy_exp": int(res.get("gain") or 0),
            "fairy_with_user": _fairy_table(d)}


@handler("Fairy/modExpUpdate")
def fairy_mod_exp_update(uid, req):
    """妖精心智升级经验投放。请求 {fairy_with_user_id, food, item_num}
    （反汇编 RequestFairyModExpUpdateController::Request meta 95243/VA 0x2b1aac4）。
    响应读 'mod_exp'（meta 95244/VA 0x2b1ade0）= 新经验值。非明文 ack。

    道具与经验：game_config fairy_mindupdate_expitem="55-500" → 每张 55 号道具
    500 经验；扣 item_num 张，mod_exp 累加后按 fairy_mindupdate_exp="200,500,1000"
    重算 `mod` 阶。`food` 的语义契约未定（不采信），本实现不用。
    """
    key = str(req.get("fairy_with_user_id") or "")
    try:
        num = int(req.get("item_num") or 0)
    except (TypeError, ValueError):
        num = 0
    item_id, per = _fairy_mod_exp_item()

    def apply(d):
        fairies = d.get("fairy_with_user_info") or {}
        row = fairies.get(key) if isinstance(fairies, dict) else None
        if not isinstance(row, dict):
            return 0
        if num <= 0:
            return int(row.get("mod_exp") or 0)
        total = int(row.get("mod_exp") or 0) + num * per
        row["mod_exp"] = str(total)
        row["mod"] = str(_fairy_mod_lv(total))
        state.add_item(d, item_id, -num)
        return total

    mod_exp = state.mutate(apply, "Fairy/modExpUpdate fairy=%s item=%s num=%s"
                                 % (key, item_id, num))
    state.log_note("Fairy/modExpUpdate fairy=%s -> mod_exp=%s" % (key, mod_exp))
    d = state.load()
    return {"mod_exp": mod_exp, "fairy_with_user": _fairy_table(d)}


@handler("Fairy/modUpdate")
def fairy_mod_update(uid, req):
    """妖精心智升级确认/应用。请求 {fairy_with_user_id}（反汇编
    RequestFairyModUpdateController::Request meta 95246/VA 0x2b1b028）。
    **明文 ack**：SuccessHandleData（meta 95247/VA 0x2b1b1d4）含 WWW::get_text
    + CheckONE，不解析体 → 回 [] 且进 PLAIN_ACK_ROUTES。
    契约未定它改什么状态（mod 阶数已在 modExpUpdate 按 mod_exp 重算）→ 不改状态。
    """
    return []


# ---------------------------------------------------------------- 妖精族 5 条缺路由
# （契约「批次2-8」rules 7/9/10/11/16：quickUpgrade / retireFairy / finishUpgrade /
#   setCollect / skillUpgrade）
#
# 契约 blockers③④ 自述这 5 条「宿主类定位不到、SuccessHandleData 尾跳 xLua 桥 →
# 请求/响应形状未定」。它们也确实**从未被客户端调用过**：logs/requests.log 里这 5
# 条各 8 条记录全部来源 127.0.0.1（本地 curl 复放），模拟器（10.0.2.2）只打过
# Fairy/teamFairy 与 Fairy/develop；crashlog.txt 里这 5 条 0 命中。
#
# 定形依据 = **同族同动作的实现事实**（不是猜数据形状）：
#   · Fairy/quickUpgrade、Fairy/finishUpgrade —— 同名同动作兄弟 Gun/quickUpgrade、
#     Gun/finishUpgrade、Squad/quickSkill、Squad/finishSkill 在本服务端**全都是
#     明文 ack**（回 []、在 PLAIN_ACK_ROUTES）；
#   · Fairy/retireFairy —— 兄弟 Gun/retireGun 同为明文 ack；
#   · Fairy/skillUpgrade —— 同名兄弟 Gun/skillUpgrade 为明文 ack；
#   · Fairy/setCollect —— 同族「本地开关类」 adjustConfirm / changeLock /
#     changeSkin / modUpdate 全为明文 ack。
# 故按明文 ack 注册（已进 gfserver.PLAIN_ACK_ROUTES）+ 回 []，**不改任何状态**
# （与同族 modUpdate/adjustConfirm 的既有口径一致：形状未定时不落账，避免用猜的
# 请求形状去动存档）。
#
# 残留风险与回退路径：若其中某条实际是 JSON 路由，客户端会拿到 '[]'（合法 JSON、
# 空数组）→ 取键失败，与改前的 {'gfserver_unhandled': …} 属**同一类**失败，不会
# 更坏；而若它是明文 ack（上述 6 个兄弟的形态），改前必然 CheckONE 失败弹
# 「程序运行错误」，现在正常。一旦有任何一条被真机调用，请求体会落
# mission_bodies.log + 变更日志，按实抓定形后再回来实现真实语义。
def _fairy_undetermined(route, req):
    """把请求体记进变更日志（将来定形用），再回明文 ack []。"""
    try:
        state.log_note("%s（形状未定，仅留痕）req=%s" % (route, str(req)[:200]))
    except Exception:
        pass
    return []


def _fairy_upgrade_key(req):
    """妖精技能训练目标 → (fairy 实例 id, slot, to_level, if_quick)。"""
    raw = req.get("fairy_with_user_id")
    if raw in (None, "", 0, "0"):
        raw = req.get("currentSelectFairy")
    key = _fairy_ref(raw)
    try:
        slot = int(req.get("upgrade_slot") or req.get("currentSlotId")
                   or req.get("slot") or 1)
    except (TypeError, ValueError):
        slot = 1
    try:
        to_level = int(req.get("skill_to_level") or req.get("to_level")
                       or req.get("target_level") or req.get("level") or 0)
    except (TypeError, ValueError):
        to_level = 0
    try:
        quick = bool(int(req.get("trainIfQuick") or req.get("if_quick")
                         or req.get("is_quick") or 0))
    except (TypeError, ValueError):
        quick = False
    return key, slot, to_level, quick


def _settle_fairy_upgrade(d, slot, force_quick=False):
    """结算一条 type=2 妖精技能训练；到点（或 force_quick）才动账。"""
    acts = _upgrade_acts(d)
    for a in list(acts):
        if _upgrade_act_type(a) != "2" or \
                str(a.get("upgrade_slot")) != str(slot):
            continue
        try:
            due = int(a.get("end_time") or 0)
            timed = int(a.get("timed") or 0)
        except (TypeError, ValueError):
            due, timed = 0, 0
        if not force_quick and due > state.now():
            return "not-due"
        paid = _pay_quick_train(d, timed) if force_quick else 0
        _apply_fairy_skill_act(d, a)
        acts.remove(a)
        return "done quick=%s timed=%d paid=%d" % (force_quick, timed, paid)
    return "no-act"


@handler("Fairy/quickUpgrade")
def fairy_quick_upgrade(uid, req):
    """妖精技能快速完成。**明文 ack**（同 Gun/quickUpgrade；已在
    PLAIN_ACK_ROUTES）。G5：按 upgrade_slot/currentSlotId 结算 type=2，
    按计时级数扣 item 8（持有点到为止），skill_lv 立即置 to_level。"""
    _key, slot, _to, _quick = _fairy_upgrade_key(req)
    res = state.mutate(lambda d: _settle_fairy_upgrade(d, slot, True),
                       "Fairy/quickUpgrade slot=%s" % slot)
    state.log_note("Fairy/quickUpgrade slot=%s -> %s" % (slot, res))
    return []


@handler("Fairy/finishUpgrade")
def fairy_finish_upgrade(uid, req):
    """妖精技能训练正常完成。**明文 ack**（同 Gun/finishUpgrade）。
    G5：到点才结算 type=2（skill_lv=to_level、移除 act）；未到点不动账。"""
    _key, slot, _to, _quick = _fairy_upgrade_key(req)
    res = state.mutate(lambda d: _settle_fairy_upgrade(d, slot, False),
                       "Fairy/finishUpgrade slot=%s" % slot)
    if res:
        state.log_note("Fairy/finishUpgrade slot=%s -> %s" % (slot, res))
    return []


@handler("Fairy/retireFairy")
def fairy_retire(uid, req):
    """妖精退役/资源回收（契约 rules 9）。**明文 ack**（兄弟 Gun/retireGun 同形）；
    形状未定 → **不改状态**：若按猜的形状删行、而客户端只是本地移除，重登会「复活」，
    比报错更难查；留待实抓定形（届时按 Gun/retireGun 口径：锁定/在队跳过 + 行移除）。"""
    return _fairy_undetermined("Fairy/retireFairy", req)


@handler("Fairy/skillUpgrade")
def fairy_skill_upgrade(uid, req):
    """妖精技能训练开始。**明文 ack**（同名兄弟 Gun/skillUpgrade 即 CheckONE）。

    G5 落账：解析 fairy_with_user_id/currentSelectFairy、
    upgrade_slot/currentSlotId、skill_to_level/to_level、trainIfQuick/if_quick；
    扣 coin1/2/3（5001 妖精组轮廓）→ 写 upgrade_act_info type=2
    （end_time=now+Σ时长、timed=计时级数）；if_quick 或全 0 秒时立即置
    skill_lv 并按 timed 扣 item 8。技能上限取 _fairy_skill_max()（回退 10）。
    """
    key, slot, to_level, quick = _fairy_upgrade_key(req)

    def apply(d):
        fairies = d.get("fairy_with_user_info") or {}
        row = fairies.get(key) if isinstance(fairies, dict) else None
        if not isinstance(row, dict):
            return "no-fairy"
        try:
            cur = int(row.get("skill_lv") or 1)
        except (TypeError, ValueError):
            cur = 1
        cap = _fairy_skill_max(_fairy_skill_group(row.get("fairy_id")))
        target = min(to_level or cur + 1, cap)
        if target <= cur:
            return "noop"
        group = _fairy_skill_group(row.get("fairy_id"))
        plan = _skill_train_plan_group(group, cur, target)
        if plan is None:
            state.log_note("Fairy/skillUpgrade 查表失败 fairy=%s group=%s "
                           "%d->%d" % (key, group, cur, target))
            return "no-cfg"
        dur, timed, coins = plan
        ui = state.ui(d)
        for ctype, cnum in coins.items():
            ck = "coin%d" % ctype
            have = int(ui.get(ck) or 0)
            take = min(have, cnum)
            ui[ck] = str(have - take)
            if take < cnum:
                state.log_note("Fairy/skillUpgrade %s 不足：需 %d 有 %d 实扣 %d"
                               % (ck, cnum, have, take))
        acts = _upgrade_acts(d)
        for a in list(acts):
            if _upgrade_act_type(a) == "2" and \
                    str(a.get("upgrade_slot")) == str(slot):
                acts.remove(a)
        if dur <= 0 or quick:
            row["skill_lv"] = str(max(cur, to_level))
            paid = _pay_quick_train(d, timed) if quick else 0
            # 立即完成不走 _apply_fairy_skill_act，任务进度在这里补记
            # （口径同该函数：upgrade + upgrade_skill）。
            _quest_tick(d, "upgrade", "upgrade_skill")
            return "done quick=%s timed=%d coins=%s paid8=%d" % (
                quick, timed, coins, paid)
        acts.append({
            "user_id": state.ui(d).get("id"),
            "gun_with_user_id": "0", "skill": "1",
            "upgrade_slot": str(slot), "fairy_with_user_id": key,
            "sangvis_with_user_id": "0",
            "end_time": str(state.now() + dur), "type": "2",
            "to_level": str(to_level), "timed": str(timed),
            "dur": str(dur), "coins": json.dumps(coins, sort_keys=True)})
        return "start group=%s %d->%d dur=%d timed=%d coins=%s" % (
            group, cur, to_level, dur, timed, coins)

    res = state.mutate(apply, "Fairy/skillUpgrade fairy=%s slot=%s %s->%s quick=%s"
                       % (key, slot, "?", to_level, quick))
    state.log_note("Fairy/skillUpgrade -> %s" % res)
    print("[fairy] skillUpgrade fairy=%s slot=%s to=%s -> %s"
          % (key, slot, to_level, res), flush=True)
    return []


@handler("Fairy/setCollect")
def fairy_set_collect(uid, req):
    """妖精收藏标记（契约 rules 16）。**明文 ack**（同族本地开关类 adjustConfirm /
    changeLock / changeSkin / modUpdate 同形）；形状未定 → 不改状态，只留痕。"""
    return _fairy_undetermined("Fairy/setCollect", req)
