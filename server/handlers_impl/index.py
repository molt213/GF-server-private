"""handlers.py Index 聚合层原文搬运（源：server/handlers.py「载具实例键归一（Index/index）」1911-1970、「GFTool 骨架（2026-11-16 拍板）」12236-12618、「制造状态对账（Index/index 登录结算）」13203-14145（含 13886 资料室「编撰作战报告」子段）、「自己的名片设置」29658-29736、「M31 剩余端点收口」31023-31157、「预设与纪录（2026-10-24，实抓+反汇编定案）」34919-35213、「路由覆盖补齐」37240-37805、「Index 族 28 条补齐（2026-11-19）」39300-40134；区间内混入的「Gun 族 12 条补齐」已归 sangvis.py、「Dorm 族 11 条补齐」已归 social.py、「Targettrain 族 7 条补齐」已归 battle_settle.py、「Commander 族 7 条」暂无归属，均未搬留在原处；跨域引用符号按总规则上提 .common，factory/train 已搬符号直接 import）。"""
import hashlib
import math
from decimal import Decimal, InvalidOperation
from unicodedata import category as _unicode_category
import json
import math
import os
import random
import re
from unicodedata import category as _unicode_category

import state
from . import zlsr_event
from .common import (_rb_tick, _achievement_reply, _achievement_tick, _NoAction, _commit_action,
                     _develop_number, _develop_reject, _change_locks, _instance_keys,
                     _worn_equip_ids, _equip_protected)

from .common import _formation_id, _gun_max_hp
from .common import _prize_for_grant, _grant_prize_assets
from .shop import _develop_finished, _fetter_id, _fetter_groups, _fetter_collected
from .common import l1, stc, handler, _arg_int, _game_config_int, _save_mails, mails_content, _client_mails, _gun_row_by_id, _career_int, _fi_int, BASE, _stc_zip_rows, _item_num, _merge_package, _package, _grant_package, _grant_prize, _new_gun_row, _gun_collect_add, _quest_period_ends, _quest_ensure_period, _quest_tick, _bj_day_start


# ------------------------------------------------- 载具实例键归一（Index/index）
# L1 的 vehicle_with_user_info 是**唯一**键 != 行 id 的 *_with_user_info 字典：
# 官方导入时把键写成了 vehicle_id（"1"/"2"），行里 id 却是实例 id（72/3643）。
# 客户端 UserInfo 按 JSON 对象键建字典，部署时 `DeploymentVehicleTeamController
# ::Init`(0x2532718) 用 spot_act_info 里的 vehicle_with_user_id（实例 id，
# 2026-10-30 11:53 实抓 vehicle_spots=[{"vehicle_with_user_id":3643}]）去查
# 该字典；键是 1/2 → 查不到 → VehicleTeam 构造返回 null →
# `NullReferenceException ... DeploymentVehicleTeamController.Init ←
# DeploymentController.RequestStartMissionHandle`（crashlog 11:53:04），
# 载具战斗停在回合 00。这里按行 id 重键（幂等）；其余 *_with_user_info 都是
# 键==id，口径一致。
VEHICLE_INFO_KEY = "vehicle_with_user_info"


def _vehicle_info_rekey(d):
    rows = d.get(VEHICLE_INFO_KEY)
    if not isinstance(rows, dict) or not rows:
        return 0
    out, moved = {}, 0
    for k, row in rows.items():
        if isinstance(row, dict) and row.get("id") not in (None, ""):
            nk = str(row.get("id"))
            if nk != str(k):
                moved += 1
            if nk in out and nk != str(k):
                # 目标键已被另一行占用：保留旧键，宁可不动也不丢行。
                out[str(k)] = row
            else:
                out[nk] = row
        else:
            out[str(k)] = row
    if moved:
        d[VEHICLE_INFO_KEY] = out
    return moved


def _vehicle_info_due(d):
    rows = d.get(VEHICLE_INFO_KEY)
    if not isinstance(rows, dict):
        return False
    for k, row in rows.items():
        if isinstance(row, dict) and row.get("id") not in (None, "") \
                and str(row.get("id")) != str(k):
            return True
    return False


def settle_vehicle_info(d):
    _vehicle_info_rekey(d)
    return 1


def settle_vehicle_info_now():
    """没差异就不写盘（与其它 settle_*_now 同口径）。"""
    if not _vehicle_info_due(state.load()):
        return 0
    return state.mutate(settle_vehicle_info,
                        "settleVehicleInfo: 载具实例键按 id 归一")


# ------------------------------------------------- 登录补发改名卡（item 13）
# 客户端 CommonChangeNameConfirmBoxController.OnClickChangeName 先取
# UserInfo.get_renameCard()（= GameData.GetItem(13)，ItemType.renameCard=13，
# 5000 表 Rename_card）；<1 直接 return 不发请求。当前官方 L1 根本没有 item13
# 行 → 改名点不动。登录结算在**完全没有** item13 行时补 1 张；已有 item13
# 行（哪怕 number=0，说明玩家已用掉）绝不再补，幂等。
RENAME_CARD_ITEM = "13"


_ATTENDANCE_INT_RE = re.compile(
    r"^[+-]?[0-9]+$")


def _attendance_whitelist_int(value, default=0):
    """签到整数按 ASCII 白名单解析；客户端 get_Int 只接收有符号 32 位。"""
    if isinstance(value, bool):
        return default
    if isinstance(value, float):
        if not (math.isfinite(value) and value.is_integer()):
            return default
    elif isinstance(value, str):
        value = value.strip(" \t\r\n")
        if not _ATTENDANCE_INT_RE.fullmatch(value):
            return default
    elif not isinstance(value, int):
        return default
    try:
        number = int(value)
    except (TypeError, ValueError, OverflowError):
        return default
    return number if -(1 << 31) <= number < (1 << 31) else default


def _rename_card_rows(d):
    """item_with_user_info 中 item_id==13 的行（list 与 dict 坏容器兼容）。"""
    items = d.get("item_with_user_info")
    if isinstance(items, dict):
        items = list(items.values())
    if not isinstance(items, (list, tuple)):
        return []
    return [it for it in items
            if isinstance(it, dict) and state._normalize_item_id(it.get("item_id"))
            == RENAME_CARD_ITEM]


def _rename_card_count(d):
    total = 0
    for it in _rename_card_rows(d):
        try:
            n = int(it.get("number") or 0)
        except (TypeError, ValueError, OverflowError):
            continue
        total += max(0, n)
    return total


def _rename_card_due(d):
    """缺 item13 行才补；已有行（number=0 也算）不补。

    2026-12-23 复核：旧实现 item_with_user_info 非 list（dict/标量）时
    直接回 False，独立调用 settle_rename_card_now() 会返回 0 且不补卡
    （正常登录链先过 settle_item_ids_now 把容器归一为 list，故不受影响）。
    这里按 state.rows_list 同口径看容器：dict 取其 dict 行、其它非 list
    视为无行 —— 有 item13 行才不补，否则需要补（补时 settle_rename_card
    会把容器归一为 list 再追加）。"""
    return not _rename_card_rows(d)


def settle_rename_card(d):
    """登录补发 1 张改名卡（item 13）；已有行即使 number=0 也不再补。

    坏容器（dict/标量）在这里归一为 list（dict 保留 dict 行并留痕），再
    判定/追加，与 state.rows_list / repair_missing_item_ids 同口径。"""
    if not _rename_card_due(d):
        return 0
    items = d.get("item_with_user_info")
    if items is None:
        items = d["item_with_user_info"] = []
    elif not isinstance(items, list):
        items = state.rows_list(d, "item_with_user_info")
        if not isinstance(items, list):
            return 0
    # 归一后的容器里若已有 item13 行（dict 坏容器带 item13 的情形在 due
    # 判定里已挡；这里兜底防止归一后重复补发）。
    if _rename_card_rows(d):
        return 0
    # 保留既有递增编号；超出道具行允许的 19 位时在本土编号段找空位。
    row_id = state.next_id(d, 'item_with_user_info')
    if state._normalize_item_id(row_id) is None:
        row_id = state._next_item_row_id(d, items)
    items.append({
        "id": row_id,
        "item_id": RENAME_CARD_ITEM,
        "number": "1",
        "last_recover_time": "0",
    })
    return 1


def settle_rename_card_now():
    """没差异就不写盘（与其它 settle_*_now 同口径）。"""
    if not _rename_card_due(state.load()):
        return 0
    changed, issued = state.mutate_if(_rename_card_due, settle_rename_card,
                                      "settleRenameCard: 补发改名卡 item13×1")
    return issued if changed else 0


def _deduct_rename_card(d):
    """扣 1 张改名卡（仅从 number>=1 的行扣，不足回 False，不扣成负数）。"""
    items = d.get("item_with_user_info")
    if isinstance(items, dict):
        state.rows_list(d, "item_with_user_info")
    rows = _rename_card_rows(d)
    for idx, it in enumerate(rows):
        try:
            n = int(it.get("number") or 0)
        except (TypeError, ValueError, OverflowError):
            n = 0
        if n < 1:
            continue
        if idx == 0 and str(it.get('item_id')) == RENAME_CARD_ITEM:
            # 公共 add_item 精确匹配字符串；前导零旧行直接原位扣。
            state.add_item(d, 13, -1)
        else:
            it["number"] = str(n - 1)
        return True
    return False


# ------------------------------------------------- GFTool 骨架（2026-11-16 拍板）
# 用户口径：三条链（普通人形 / 重型人形 / 装备）的骨架以社区模拟器 GFTool
# 为准（iop.js，sha256 9d6f5244…de5ea），星级概率换成用户自定义表（非官方）。
#
# 枪种编号：iop.js 用 HG=1 SMG=2 AR=3 RF=4 MG=5 SG=6；5005 的 col9 是
# HG=1 SMG=2 **RF=3 AR=4** MG=5 SG=6（AR/RF 互换）。已用枪名核对：
#   id 65 "HK416" → col9=4（iop 里是 AR=3）；id 48 "WA2000" → col9=3
#   （iop 里是 RF=4）。所以代码内部一律用 GFTool 口径（与下面门槛/乘数表
#   同口径），只在筛 5005 行时用 GUN_TYPE_TO_COL9 换算，否则 HG/AR/RF 的
#   门槛会套到错误枪种上。
GUN_TYPE_TO_COL9 = {1: 1, 2: 2, 3: 4, 4: 3, 5: 5, 6: 6}
GUN_COL9_TO_TYPE = dict((v, k) for k, v in GUN_TYPE_TO_COL9.items())

# 人形普通建造星级（按四项总和，降序查档）。**自定义，非官方**：官方公示
# 平均 3/10/27/60，用户要求「适当提高一些，没必要定这么死」，故中低档比
# 官方略提。每档权重和 = 1.0，直接用标准轮盘（不再走 _pick_rank 的
# 「余量归最高星」逻辑）。
GUN_STAR_TIERS = (
    (3000, {5: 0.10, 4: 0.21, 3: 0.33, 2: 0.36}),
    (2000, {5: 0.08, 4: 0.18, 3: 0.32, 2: 0.42}),
    (1200, {5: 0.06, 4: 0.15, 3: 0.30, 2: 0.49}),
    (420, {5: 0.04, 4: 0.12, 3: 0.28, 2: 0.56}),
    (200, {5: 0.02, 4: 0.08, 3: 0.25, 2: 0.65}),
    (0, {5: 0.01, 4: 0.07, 3: 0.22, 2: 0.70}),
)

# 重型人形星级档（客户端可选三档）。**自定义，非官方**（官方 15/45/40、
# 20/60/20、25/75/0）。
HEAVY_STAR_TIERS = {
    1: {5: 0.18, 4: 0.47, 3: 0.35},
    2: {5: 0.23, 4: 0.57, 3: 0.20},
    3: {5: 0.30, 4: 0.70, 3: 0.00},
}
# 档位来源已解（2026-11-17 反汇编定案）：请求里的 input_level 就是
# FactoryResourceController._currentLevel，1..3 是 special_develop_input
# （game_config "1:3,20:5,50:10"）的 1-based 条目下标 —— 档 1/2/3 = 3/5/10
# 个契约·核心。上界由 UpdateSPLevelButtonStatus 用 level == list.Count 关掉
# 加号按钮锁死为 3。取证见 tools/dis_one.py 79003/79007/79016/79044 与
# docs/re2/factory_research.md:637-671。input_level==0（普通 type!=2 分支
# get_currentLevel 返回 wzr）归一到 1 档。
HEAVY_STAR_TIER_USED = 1


def _heavy_tier_from_level(level):
    """input_level(1..3 特殊投入档下标) → HEAVY_STAR_TIERS 键。

    0/None/负数（普通批量建造）退回 HEAVY_STAR_TIER_USED，>3 钳到 3
    （客户端上界 = special_develop_input 条数 = 3）。
    """
    try:
        lv = int(level)
    except (TypeError, ValueError):
        return HEAVY_STAR_TIER_USED
    if lv < 1:
        return HEAVY_STAR_TIER_USED
    return min(lv, 3)


# 装备星级（按四项总和，降序查档）。**自定义，非官方**：官方平均
# 6.5/15/30/48.5。重型/特殊同用这张表（池里 5★ 25 件，远超 5 件门槛）。
EQUIP_STAR_TIERS = (
    (2000, {5: 0.14, 4: 0.25, 3: 0.33, 2: 0.28}),
    (1200, {5: 0.11, 4: 0.21, 3: 0.32, 2: 0.36}),
    (580, {5: 0.08, 4: 0.17, 3: 0.30, 2: 0.45}),
    (360, {5: 0.05, 4: 0.13, 3: 0.27, 2: 0.55}),
    (0, {5: 0.03, 4: 0.10, 3: 0.17, 2: 0.70}),
)

# 枪种进池门槛（iop.js makeTdoll 的 if 条件，普通池口径）。签名统一为
# (mp, ammo, mre, part, total)，键用 GFTool 枪种号。
# type6(SG) 普通池恒 False：SG 只在重型出现（5005 obtain=1 里本来也没有
# SG 行，双重保险）。
GUN_GATES = {
    1: lambda mp, ammo, mre, part, total: total <= 920,
    2: lambda mp, ammo, mre, part, total: True,
    3: lambda mp, ammo, mre, part, total: total >= 800,
    4: lambda mp, ammo, mre, part, total: mp >= 300 and mre >= 300,
    5: lambda mp, ammo, mre, part, total: (mp >= 400 and ammo >= 600
                                          and part >= 300),
    6: lambda mp, ammo, mre, part, total: False,
}
# 重型池门槛（iop.js makeTdoll_Heavy 的 if 条件，:690-837）：SG 用 ENV 给的
# 门槛；SMG/AR 恒进；RF 要 4141（人力/口粮各 4000）；MG 要 4614（人力
# 4000、弹药 6000、零件 4000）。重型池没有 HG（5005 obtain=2 无 type1 行）。
GUN_GATES_HEAVY = {
    1: lambda mp, ammo, mre, part, total: False,
    2: lambda mp, ammo, mre, part, total: True,
    3: lambda mp, ammo, mre, part, total: True,
    4: lambda mp, ammo, mre, part, total: mp >= 4000 and mre >= 4000,
    5: lambda mp, ammo, mre, part, total: (mp >= 4000 and ammo >= 6000
                                          and part >= 4000),
    6: lambda mp, ammo, mre, part, total: (mp >= 4000 and ammo >= 1000
                                          and mre >= 6000 and part >= 3000),
}


def _mul_hg(mp, ammo, mre, part, total):
    """iop.js getMul_HG（:487）：820-919→0.37、420-819→1、220-419→0.7、其余 0.37。"""
    if 820 <= total < 920:
        return 0.37
    if 420 <= total < 820:
        return 1.0
    if 220 <= total < 420:
        return 0.7
    return 0.37


def _mul_smg(mp, ammo, mre, part, total):
    """iop.js getMul_SMG（:499）：≥1800→0.9、1000-1799→1、600-999→0.6、其余 0.3。"""
    if total >= 1800:
        return 0.9
    if total >= 1000:
        return 1.0
    if total >= 600:
        return 0.6
    return 0.3


def _mul_ar(mp, ammo, mre, part, total):
    """iop.js getMul_AR（:511）：≥1000→1 否则 0.8；再 ammo<400 ×0.9、mre<400 ×0.9。"""
    m = 1.0 if total >= 1000 else 0.8
    if ammo < 400:
        m *= 0.9
    if mre < 400:
        m *= 0.9
    return m


def _mul_rf(mp, ammo, mre, part, total):
    """iop.js getMul_RF（:525）：≥1100→1、800-1099→0.7、其余 0.5；
    再 mp<400 ×0.8、mre<400 ×0.8。"""
    if total >= 1100:
        m = 1.0
    elif total >= 800:
        m = 0.7
    else:
        m = 0.5
    if mp < 400:
        m *= 0.8
    if mre < 400:
        m *= 0.8
    return m


def _mul_mg(mp, ammo, mre, part, total):
    """iop.js getMul_MG（:541）：≥1700→1 否则 0.8。"""
    return 1.0 if total >= 1700 else 0.8


def _mul_sg(mp, ammo, mre, part, total):
    """iop.js getMul_SG（:549）：≥18000→1、17000-17999→0.8、其余 0.6；
    再 ammo≤3000 ×1、3000<ammo≤5000 ×0.9、其余 ×0.8。

    注意 iop.js 的 SG 块有 bug：它调 getMul_SG 算完 mul_sg，但列表项却是用
    creatTdollInfo_SMG 压进去的，实际乘的是 SMG 乘数。这里按正确语义实现
    ——SG 用自己的乘数。
    """
    if total >= 18000:
        m = 1.0
    elif total >= 17000:
        m = 0.8
    else:
        m = 0.6
    if ammo <= 3000:
        return m
    if ammo <= 5000:
        return m * 0.9
    return m * 0.8


def _mul_smg_h(mp, ammo, mre, part, total):
    """iop.js getMul_SMG_H（:566）：基数 3，按资源段递减。"""
    if total >= 22000:
        return 3 * 0.2
    if total >= 18000:
        return 3 * 0.4
    if total >= 10000:
        return 3 * 0.6
    if total >= 7000:
        return 3 * 0.8
    return 3.0


def _mul_ar_h(mp, ammo, mre, part, total):
    """iop.js getMul_AR_H（:581）：基数 3，按资源段递减。"""
    if total >= 22000:
        return 3 * 0.15
    if total >= 18000:
        return 3 * 0.2
    if total >= 15000:
        return 3 * 0.3
    if total >= 12000:
        return 3 * 0.4
    if total >= 10000:
        return 3 * 0.6
    if total >= 7000:
        return 3 * 0.8
    return 3.0


def _mul_rf_h(mp, ammo, mre, part, total):
    """iop.js getMul_RF_H（:600）：基数 3，按资源段递减。"""
    if total >= 22000:
        return 3 * 0.25
    if total >= 18000:
        return 3 * 0.35
    if total >= 14000:
        return 3 * 0.5
    if total >= 12000:
        return 3 * 0.7
    return 3.0


def _mul_mg_h(mp, ammo, mre, part, total):
    """iop.js getMul_MG_H（:615）：基数 3，17000-17999 是满值段，其余递减。"""
    if total >= 22000:
        return 3 * 0.4
    if total >= 20000:
        return 3 * 0.6
    if total >= 18000:
        return 3 * 0.8
    if total >= 17000:
        return 3.0
    return 3 * 0.8


# 枪种乘数（乘在个体权重上；分值是模拟器作者的拟合，不是官方）。
GUN_TYPE_MUL = {1: _mul_hg, 2: _mul_smg, 3: _mul_ar,
                4: _mul_rf, 5: _mul_mg, 6: _mul_sg}
GUN_TYPE_MUL_H = {1: _mul_hg, 2: _mul_smg_h, 3: _mul_ar_h,
                  4: _mul_rf_h, 5: _mul_mg_h, 6: _mul_sg}

# GFTool 个体权重表（tools/iop_weights.json，按 5005 id 索引）。两个候选：
#   · 本地仓库：BASE=…/gfserver/server → …/gfserver/tools/iop_weights.json；
#   · 设备部署：BASE=…/files/gfserver（handlers.py 同级）→ 先试
#     …/files/tools/，再试 …/files/gfserver/tools/。
# 都不在时走中位数兜底，不抛（不会让制造整单失败）。
_IOP_WEIGHTS_CANDIDATES = (
    os.path.join(os.path.dirname(BASE), "tools", "iop_weights.json"),
    os.path.join(BASE, "tools", "iop_weights.json"),
)
_IOP_WEIGHTS = {"loaded": False, "guns": {}, "med": {}}


def _median(vals):
    if not vals:
        return None
    s = sorted(vals)
    n = len(s)
    mid = n // 2
    return float(s[mid]) if n % 2 else (s[mid - 1] + s[mid]) / 2.0


def _iop_weights():
    """iop_weights.json → {5005_id: (GFTool 枪种, 个体权重 w, 星)}（模块级缓存）。

    按 _IOP_WEIGHTS_CANDIDATES 顺序找第一个存在的文件。缺文件/坏 JSON 不抛，
    返回空 dict（调用侧全部走中位数/100 兜底）。具名键（'HK416'、'汤姆森'
    一类，112 个）无法映射成 5005 id，直接跳过。
    """
    if _IOP_WEIGHTS["loaded"]:
        return _IOP_WEIGHTS["guns"]
    guns = {}
    used = ""
    for path in _IOP_WEIGHTS_CANDIDATES:
        if not os.path.isfile(path):
            continue
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            raw = data.get("guns") if isinstance(data, dict) else None
            for k, v in (raw or {}).items():
                try:
                    gid = int(k)
                    gtype = int(v.get("type") or 0)
                    w = float(v.get("w") or 0)
                    star = int(v.get("star") or 0)
                except (TypeError, ValueError, AttributeError):
                    continue
                if gid > 0 and w > 0:
                    guns[gid] = (gtype, w, star)
            used = path
            break
        except (OSError, ValueError) as exc:
            print("[develop] iop_weights 解析失败（%s）：%s"
                  % (path, exc), flush=True)
    if not used:
        print("[develop] iop_weights 缺失（试过 %s）-> 全部走中位数兜底"
              % (list(_IOP_WEIGHTS_CANDIDATES),), flush=True)
    by_rt, by_r = {}, {}
    for gtype, w, star in guns.values():
        by_rt.setdefault((star, gtype), []).append(w)
        by_r.setdefault(star, []).append(w)
    med = {}
    for key, vals in by_rt.items():
        m = _median(vals)
        if m:
            med[key] = m
    for key, vals in by_r.items():
        m = _median(vals)
        if m:
            med[("r", key)] = m
    _IOP_WEIGHTS["guns"] = guns
    _IOP_WEIGHTS["med"] = med
    _IOP_WEIGHTS["loaded"] = True
    print("[develop] iop_weights 载入 %d 个 id（%s）"
          % (len(guns), used or "-"), flush=True)
    return guns


def _iop_gun_weight(gun_id, rank, gtype):
    """个体权重：命中用 iop w；否则同 (星, 枪种) 中位数 → 同星中位数 → 100。"""
    try:
        rec = _iop_weights().get(int(gun_id))
    except (TypeError, ValueError):
        rec = None
    if rec and rec[1] > 0:
        return float(rec[1])
    med = _IOP_WEIGHTS.get("med") or {}
    for key in ((rank, gtype), ("r", rank)):
        v = med.get(key)
        if v:
            return float(v)
    return 100.0


def _wheel(weights):
    """标准加权轮盘（权重和不必为 1）；空表/全 0 → 0。"""
    total = 0.0
    for w in weights.values():
        if w and w > 0:
            total += w
    if total <= 0:
        return 0
    x = random.random() * total
    acc = 0.0
    last = 0
    for k in sorted(weights):
        w = weights[k]
        if not w or w <= 0:
            continue
        last = k
        acc += w
        if x < acc:
            return k
    return last


def _tier_weights(tiers, total):
    """按总资源查档（tiers 已按下限降序）→ 该档星级权重表。"""
    for lo, table in tiers:
        if total >= lo:
            return table
    return tiers[-1][1]


def _pick_gun_rank(total):
    """普通人形星级：按四项总和查 GUN_STAR_TIERS 后标准轮盘。"""
    return _wheel(_tier_weights(GUN_STAR_TIERS, total))


def _pick_heavy_rank(tier=None):
    """重型人形星级：HEAVY_STAR_TIERS 档位轮盘。

    tier 缺省时用 HEAVY_STAR_TIER_USED；未知键回退到该缺省档。
    """
    table = HEAVY_STAR_TIERS.get(tier or HEAVY_STAR_TIER_USED)
    if not table:
        table = HEAVY_STAR_TIERS[HEAVY_STAR_TIER_USED]
    return _wheel(table)


def _cost_quad(costs):
    """成本四元组 → (mp, ammo, mre, part, total)；非 dict / 缺键按 0。"""
    vals = []
    for k in ("mp", "ammo", "mre", "part"):
        try:
            vals.append(max(0, int((costs or {}).get(k) or 0)))
        except (TypeError, ValueError):
            vals.append(0)
    return vals[0], vals[1], vals[2], vals[3], sum(vals)


# --------------------------------------- 制造状态对账（Index/index 登录结算）
# 导入官方存档时只带 develop_*_act_info（客户端可见的制造记录），本地移植内部键
# _*_build_pending 在导出时被清洗掉 → 导入后是空的。旧「领取全部」遍历
# pending ∪ act 的并集、_collect_equip 又从 act 兜底取 equip_id，于是把 act
# 里的记录当成品白送（不扣资源/契约，也不看倒计时）——「2 个栏位却领出 4 个」
# 就是这类不同步。这里在登录结算时把 act 行里的产物 id 补进 pending，让后续
# 领取走正常路径（_collect_gate 看倒计时 + 付费）。
# 口径：**只补不清**（pending 已有的槽一律不动），幂等，可反复调用。
OUTHOUSE_DEVELOP_ROOMS = {"101": "gun", "102": "equip"}


def _normalize_equip_acts(d):
    """develop_equip_act_info 归一成 dict（键 = str(build_slot)），返回搬了几行。

    官方存档里该键可能是 **list**，本服写入口径是 dict 键=slot；两种形状
    混存时 `acts.get(slot)` 读不到行，后续领取/开工还会把整个 list 覆盖成
    {}（丢记录）。这里只做形状归一，不删不改行内容。

    空 list（`[]`，官方存档的常见形态）**不动**：没有行可搬，也没必要为
    它写一次盘；等到真正写入制造行时 _equip_acts 会按老口径转成 dict。
    """
    acts = d.get("develop_equip_act_info")
    if not isinstance(acts, list) or not acts:
        return 0
    rows = [r for r in acts if isinstance(r, dict)
            and r.get("build_slot") not in (None, "")]
    _equip_acts(d)
    return len(rows)


def _pending_repairs(d, kind, pending):
    from .shop import _develop_uint, _gun_pending_keys
    acts = _act_rows_of(d, kind)
    for slot, row in acts:
        key = slot
        if kind == 'gun':
            keys = _gun_pending_keys(d, slot)
            if len(keys) > 1 or sum(s == slot for s, _ in acts) > 1:
                continue  # 冲突槽既不选赢家，也不制造新 pending
            if keys:
                key = keys[0]
        ident = _develop_ident(kind, row)
        if ident and not _develop_uint(pending.get(key)):
            yield key, str(ident)


def _reconcile_pending(d, kind):
    """act 行 → _*_build_pending 单向补齐（只补不清），返回补了几条。"""
    key = _pending_key(kind)
    pending = d.get(key)
    n = int(key in d and not isinstance(pending, dict))
    if not isinstance(pending, dict):
        pending = d[key] = {}
    for slot, ident in _pending_repairs(d, kind, pending):
        pending[slot] = ident
        n += 1
    return n


def _outhouse_want(d, row):
    """该 outhouse 行按制造 act 应有的 (build_num, build_starttime) 字符串。

    101 = 人形建造室 → develop_act_info 条数；
    102 = 装备制造室 → develop_equip_act_info + develop_fairy_act_info 条数
    （装备与妖精共用同一批制造栏位，见 Fairy/develop 的占用集合并）。
    build_starttime 取这些 act 里最早的 start_time（客户端按它画进度）；
    条数 0 → ("0", "0")。

    L1 里 101/102 各只有一行（一间房），而制造栏位有 max_build_slot /
    max_equip_build_slot 个，所以这里按**房间**统计全部 act 条数
    （= 正在建造的件数）；Gun/developGun 老实现是「room_id==build_slot 那一行
    build_num += 1」，只有槽 1 会命中，两者口径不同 —— 本函数按 ask 的
    「与 act 条数对齐」执行，开工/领取/登录三处都调它，保证不会再对不上。

    **102 同时也是救助站宠物房**：本服 102~105 是四个宠物房（见
    RESCUE_PET_FURNITURE，handlers.py:790），但可领养状态只由
    build_tmp_data 承载（settle_rescue_pets / _rescue_pets_due /
    _establish_build_result 都只读它，见 handlers.py:826、850、953），
    build_num/build_starttime 只被工厂建造界面读，所以这里照常对齐、不动
    build_tmp_data。
    """
    etype = str(row.get("establish_type") or "")
    kind = OUTHOUSE_DEVELOP_ROOMS.get(etype)
    if not kind:
        return None
    acts = _act_rows_of(d, kind)
    if etype == "102":
        acts = acts + _act_rows_of(d, "fairy")
    from .shop import _develop_uint
    starts = []
    for _slot, a in acts:
        st = _develop_uint(a.get('start_time'))
        if st:
            starts.append(st)
    return str(len(acts)), (str(min(starts)) if starts else "0")


def _apply_outhouse_row(d, row):
    """单行对齐 build_num/build_starttime，返回改动了几列（0/1/2）。"""
    want = _outhouse_want(d, row)
    if want is None:
        return 0
    n = 0
    if str(row.get("build_num") or "0") != want[0]:
        row["build_num"] = want[0]
        n += 1
    if str(row.get("build_starttime") or "0") != want[1]:
        row["build_starttime"] = want[1]
        n += 1
    return n


def _sync_outhouse_build(d, etype):
    """把该类型（"101"/"102"）的 outhouse 行 build_num/build_starttime 对齐 act。

    与 settle_develop_reconcile 的登录对账**同一口径**（都走 _outhouse_want），
    区别只是这里在写制造行的当下就同步，客户端不必等重登才看到正确进度。
    返回改动的列数。容器坏档（标量/None）安全返回 0；dict 坏容器按 values
    兼容读取（2026-12-22 复核：快建领取链不得因 outhouse 坏容器 500）。
    """
    rows = d.get("outhouse_establish_info") if isinstance(d, dict) else None
    if isinstance(rows, dict):
        rows = rows.values()
    elif not isinstance(rows, (list, tuple)):
        return 0
    n = 0
    for row in rows:
        if not isinstance(row, dict):
            continue
        if str(row.get("establish_type") or "") != str(etype):
            continue
        n += _apply_outhouse_row(d, row)
    return n


def _align_outhouse_build(d):
    """outhouse_establish_info 的 101/102 行 build_num/build_starttime 对齐 act 条数。

    口径见 _outhouse_want。只动这两列，幂等；返回改动列数。

    注：102 在本服救助站注释里也是宠物房（领养数据源是 build_tmp_data，不是
    build_num/build_starttime），两列只被工厂建造界面读，改它不影响领养红点。
    """
    outhouse = d.get("outhouse_establish_info")
    if not isinstance(outhouse, list):
        return 0
    n = 0
    for row in outhouse:
        if isinstance(row, dict):
            n += _apply_outhouse_row(d, row)
    return n


def settle_develop_reconcile(d):
    """登录结算：制造 act 行与 _*_build_pending / outhouse 建造列对齐（幂等）。

    · 先把 develop_equip_act_info 的形状归一成 dict（官方存档是 list）；
    · 三类制造逐条 act：pending 里该槽没有产物 id → 用 act 的
      equip_id/gun_id/fairy_id 补进去（只补不清，已有值不覆盖）；
    · outhouse_establish_info 的 101/102 行 build_num/build_starttime 与
      act 条数对齐。
    返回本次改动条数（没差异 = 0，调用方据此决定是否写盘）。
    """
    n = _normalize_equip_acts(d)
    for kind in ("gun", "equip", "fairy"):
        n += _reconcile_pending(d, kind)
    n += _align_outhouse_build(d)
    return n


def _develop_reconcile_due(d):
    """预检：不写盘也能判断有没有要对账的差异（避免每次登录都落盘）。"""
    acts = d.get("develop_equip_act_info")
    if isinstance(acts, list) and any(
            isinstance(r, dict) and r.get("build_slot") not in (None, "")
            for r in acts):
        # 官方存档形态是 list：有行要搬成 dict 才算差异（空 list / 全无
        # build_slot 的残行不动，_normalize_equip_acts 返回 0，不会空写盘）
        return True
    for kind in ("gun", "equip", "fairy"):
        pending = d.get(_pending_key(kind), {})
        if not isinstance(pending, dict):
            return True
        if any(_pending_repairs(d, kind, pending)):
            return True
    outhouse = d.get("outhouse_establish_info")
    if isinstance(outhouse, list):
        for row in outhouse:
            if not isinstance(row, dict):
                continue
            want = _outhouse_want(d, row)
            if want is None:
                continue
            if (str(row.get("build_num") or "0") != want[0]
                    or str(row.get("build_starttime") or "0") != want[1]):
                return True
    return False


def settle_develop_reconcile_now():
    """没差异就不写盘（与其它 settle_*_now 同口径）。"""
    if not _develop_reconcile_due(state.load()):
        return 0
    return state.mutate(settle_develop_reconcile,
                        "settleDevelopReconcile: 制造 act/pending/建造列对账")


def _is_additional_row(row):
    """5005 col47 is_additional 真值判定。

    两种数据形态都要识别：data/stc/5005.json 落盘是字符串 "0"/"1"，
    port 导出（tables2/5005.json）是 JSON 布尔 true/false（实测各 59 行
    真值）。布尔 True 的 str() 是 "True"，只按 "1" 比对会漏判。
    """
    try:
        v = row[47]
    except (IndexError, TypeError):
        return False
    if v is None:
        return False
    if isinstance(v, bool):
        return v
    return str(v).strip() == "1"


def _gun_row_type(row):
    """5005 行 → GFTool 枪种号（col9 是 HG/SMG/RF/AR/MG/SG 编号，AR/RF 互换）。"""
    try:
        return GUN_COL9_TO_TYPE.get(int(row[9]))
    except (IndexError, TypeError, ValueError):
        return None


def _gun_draw_rows(rows):
    from .common import _GUN_BUILD_COLUMNS, _valid_5005_rows
    return (r for r in _valid_5005_rows(rows, uint_columns=_GUN_BUILD_COLUMNS, draw=True)
            if int(r[0]) < 9000 and not _is_additional_row(r))


def roll_gun(mp, ammo, mre, part, input_level=0, build_heavy=0,
             costs=None, rate_target=None, *, tier_notes=None, selected_5068=None):
    """按 GFTool 骨架滚一个人形（5005 表）。

    2026-11-16 逻辑重写（用户拍板，骨架取自 iop.js）：
    - 星级：普通/特殊按四项总和查 GUN_STAR_TIERS（自定义，非官方）后标准
      轮盘；重型按 HEAVY_STAR_TIERS 三档 —— input_level=1/2/3 → 档 1/2/3
      （见 _heavy_tier_from_level；0/负数/非数字归 1 档，>3 钳到 3 档）。
      2026-11-18 设备日志实证 lv=1/2/3 分别落 tier=1/2/3；三档分布经
      6 万次离线抽样与配置吻合（tier3 不出 3★，5★ 18%→23%→30%）。
    - 候选枪种：满足 GUN_GATES（重型用 GUN_GATES_HEAVY）的枪种集合。普通
      池 type6(SG) 恒不进（SG 只在重型出），5005 obtain=1 本来也没有 SG 行。
    - 池：flagged 里 rank 命中、枪种在候选集内、且非联动（col47）的行。
    - 权重：_iop_gun_weight(id, rank, gtype) × GUN_TYPE_MUL[gtype](资源)。
      个体权重来自 tools/iop_weights.json（GFTool 的 creatTdollInfo_* w），
      缺文件/缺 id 时走同 (星,枪种) 中位数 → 同星中位数 → 100。
    - 空池兜底（每次打日志）：先退到同 rank 任意枪种，再退到原 flagged 池。
    - 保留 5068 narrowed 池与 _obtain_flags 过滤（未动）。
    5005 列：r[9]=type(AR/RF 与 GFTool 互换) r[10]=rank r[11]=建造秒
    r[49]=obtain_ids。
    """
    req = {"input_level": input_level, "build_heavy": build_heavy}
    formula, lv, _special = _formula_of("gun", req, costs, selected_5068=selected_5068)
    rows = list(_gun_draw_rows(_stc_rows("5005")))
    cmp_, ammo_, mre_, part_, total = _cost_quad(
        {"mp": mp, "ammo": ammo, "mre": mre, "part": part})
    heavy = bool(int(build_heavy or 0)) or formula["obtain"] == 2
    flagged = [r for r in rows
               if str(formula["obtain"]) in _obtain_flags(r, 49)]
    stc_row = formula.get("stc_5068")
    if stc_row is not None:
        ids = set(_formula_5068_gun_ids(stc_row))
        narrowed = [r for r in rows if int(r[0]) in ids]
        if narrowed:
            flagged = narrowed
        else:
            print("[develop] 5068 row=%s preview 无有效 5005 id -> 回退旧池"
                  % stc_row.get("id"), flush=True)

    # 星级
    heavy_tier = _heavy_tier_from_level(input_level) if heavy else None
    if rate_target:
        rank = next((int(r[10]) for r in flagged if int(r[0]) == rate_target), 0)
    elif heavy:
        rank = _pick_heavy_rank(heavy_tier)
    else:
        rank = _pick_gun_rank(total)

    # 候选枪种（门槛）+ 乘数
    gates = GUN_GATES_HEAVY if heavy else GUN_GATES
    muls = GUN_TYPE_MUL_H if heavy else GUN_TYPE_MUL
    args = (cmp_, ammo_, mre_, part_, total)
    cand = set()
    for t, gate in gates.items():
        try:
            if gate(*args):
                cand.add(t)
        except (TypeError, ValueError):
            continue

    def _weighted_pool(rows_in):
        w = {}
        for r in rows_in:
            gtype = _gun_row_type(r)
            if gtype not in cand:
                continue
            try:
                gid = int(r[0])
            except (IndexError, TypeError, ValueError):
                continue
            base = _iop_gun_weight(gid, rank, gtype)
            mul = muls.get(gtype)
            try:
                m = mul(*args) if mul else 1.0
            except (TypeError, ValueError):
                m = 1.0
            w[gid] = base * m
        return w

    same_rank = [r for r in flagged if int(r[10]) == rank]
    w = _weighted_pool(same_rank)
    if rate_target:
        ranks = HEAVY_STAR_TIERS[heavy_tier] if heavy else _tier_weights(GUN_STAR_TIERS, total)
        return (ranks.get(rank,0)/sum(ranks.values()) *
                w.get(rate_target,0)/sum(w.values())) if w and sum(w.values()) else 0.0
    picked_id = _wheel(w) if w else 0
    if not picked_id:
        print("[develop] 空池兜底1：rank=%s 候选枪种=%s heavy=%s 资源=%s "
              "-> 退到同 rank 任意枪种" % (rank, sorted(cand), heavy, args),
              flush=True)
        pool = same_rank
        if not pool:
            print("[develop] 空池兜底2：rank=%s 在 flagged(%d 行) 里没有 "
                  "-> 退到原 flagged 池任意 rank"
                  % (rank, len(flagged)), flush=True)
            pool = flagged or [r for r in rows if int(r[10]) == rank] or rows
        if not pool:
            return 0
        pick = random.choice(pool)
    else:
        pick = None
        for r in same_rank:
            try:
                if int(r[0]) == picked_id:
                    pick = r
                    break
            except (IndexError, TypeError, ValueError):
                continue
        if pick is None:
            pick = random.choice(same_rank)
    print("[develop] formula=%s lv=%s heavy=%s tier=%s costs=%s -> gun=%s "
          "rank=%s type=%s(GFTool) col9=%s dur=%s"
          % (formula["id"], lv, heavy,
             heavy_tier if heavy else "-", costs, pick[0],
             pick[10], _gun_row_type(pick), pick[9],
             _develop_duration("gun", pick[0])), flush=True)
    # 档位落盘：logcat 会被重启清空，复核要能从 content/player/l1.changes.log
    # 直接 grep tier=1/2/3。input_level 只能证明客户端发了档位，证明不了
    # 服务端真的按哪一档出货，所以把 tier 单独写一行到持久日志。
    note = "develop tier formula=%s lv=%s heavy=%s tier=%s -> gun=%s rank=%s" % (
        formula["id"], lv, heavy, heavy_tier if heavy else "-", pick[0], pick[10])
    if tier_notes is None:
        state.log_note(note)
    else:
        tier_notes.append(note)  # 锚定多槽仍可能整单拒绝，由调用方在提交后记录。
    return pick[0]



@handler("Gun/developGun")
def develop_gun(uid, req):
    """人形制造（建造）。请求 {mp,ammo,mre,part,build_slot,input_level}
    （M4 实抓 + RequestDevelopGun::Request 字面量定案）。扣资源 → 在
    outhouse_establish_info 对应房间写建造计时。

    单件重型：请求不含 build_heavy（RequestDevelopGun 无该字段），服务端按
    input_level>=1 派生 heavy=1（普通单件历史实抓 36/36 条 input_level=0，
    重型面板 3/3 条为 1/3），见下方实现处注释。

    响应键：`gun_id` 是客户端 RequestDevelopGun.SuccessJsonHandleData 唯一
    读取的字段（反汇编定案），客户端拿它查 5005.develop_duration 起倒计时。
    M5：gun_id 由 5005 基础池真随机滚出，暂存 L1 `_build_pending`，收集时
    落 gun_with_user_info。
    记账守卫（2026-10-19 返修）：mp/ammo/mre/part 为负或余额不足 → 整单拒绝
    （不扣资源、不写建造行），响应 gun_id=0。"""
    slot = _develop_number(req, "build_slot", minimum=1)
    heavy = _develop_number(req, "build_heavy", default=0, maximum=1)
    level = _develop_number(req, "input_level", "inputLevel", "devLevel", default=0, maximum=3)
    costs = [_develop_number(req, k, minimum=1) for k in state.WALLET_KEYS]
    if None in (slot, heavy, level, *costs):
        return dict(_develop_reject(), gun_id=0)
    slot = str(slot)
    mp, ammo, mre, part = costs
    # 重型面板「开始制造」也走本端点。单件 Gun/developGun 历史 36 条
    # input_level=0 全部是普通面板，重型面板 3 条为 1/3（special_develop_input
    # 的档位下标）→ input_level>=1 即派生 heavy，让 HEAVY_STAR_TIERS 三档在
    # 单件路径生效（2026-11-17 实机 FAIL 修复）。
    if not heavy and level >= 1:
        heavy = 1
    formula_req = dict(req)
    formula_req["build_heavy"] = heavy
    formula, lv, _special = _formula_of("gun", formula_req,
                                        {"mp": mp, "ammo": ammo,
                                         "mre": mre, "part": part})

    class _EmptyPool(Exception):
        pass

    tier_notes = []

    def apply(d):
        maximum = _fi_int(state.ui(d).get("max_build_slot")) or 6
        if int(slot) > maximum or slot in _occupied_gun_slots(d):
            raise _NoAction({"why": "slot-range", "gun_id": 0})
        ok, why = _wallet_payable(d, {"mp": mp, "ammo": ammo,
                                      "mre": mre, "part": part})
        if not ok:
            raise _NoAction({"why": why, "row": None, "gun_id": 0, "act": None})
        # 人形制造契约 item 1 × 1：不足整单拒绝（旧实现直接扣成负数）
        cok, cwhy = _contract_payable(d, 1, 1)
        if not cok:
            raise _NoAction({"why": cwhy, "row": None, "gun_id": 0, "act": None})
        gun_id = roll_gun(mp, ammo, mre, part,
                          input_level=lv, build_heavy=heavy,
                          costs={"mp": mp, "ammo": ammo,
                                 "mre": mre, "part": part})
        if type(gun_id) is not int or gun_id <= 0:
            raise _NoAction({"why": "pool", "gun_id": 0})
        from .factory import _start_gun_pending
        pending = _start_gun_pending(d)
        state.add_wallet(d, mp=-mp, ammo=-ammo, mre=-mre, part=-part)
        u = state.ui(d)
        state.add_item(d, 1, -1)   # 人形制造契约 X1
        row = state.find_slot(d, "outhouse_establish_info",
                              room_id=slot, establish_type="101")
        if row is not None:
            row["build_tmp_data"] = None
        pending[slot] = str(gun_id)
        act = {"id": state.next_id(d, "develop_act_info"),
               "develop_type": "2" if heavy else "0", "item_type": "0", "build_slot": slot,
               "start_time": str(state.now()), "gun_id": str(gun_id),
               "wish_gun": "0", "is_produce": False}
        from .factory import _rows_writable
        _acts = _rows_writable(d, 'develop_act_info')
        _acts[:] = [a for a in _acts if not isinstance(a, dict)
                    or str(a.get("build_slot") or a.get("slot")) != str(slot)]
        _acts.append(act)
        # 建造列（build_num/build_starttime）与 act 条数同步（口径同登录对账）
        _sync_outhouse_build(d, "101")
        # 任务进度（quest_progress 账本）：单件制造记 develop_gun + develop_all，
        # 重型档（input_level>=1 派生 heavy）另记 special_develop_gun。
        _quest_tick(d, "develop_gun", "develop_all")
        if heavy:
            _quest_tick(d, "special_develop_gun")
        _achievement_tick(d, "develop_gun", uid=uid)
        return {"why": "", "row": row, "gun_id": gun_id, "act": act}

    res = _commit_action(
        apply, "Gun/developGun slot=%s mp=%d ammo=%d mre=%d part=%d"
               % (slot, mp, ammo, mre, part))
    if not isinstance(res, dict):
        res = {"why": "err", "gun_id": 0}
    gun_id = int(res.get("gun_id") or 0)
    if res.get("why"):
        if res["why"] == "pool":
            # 空池是 5005/轮盘没有可发产物：不扣资源/不写盘，按正常回包 gun_id=0。
            d = state.load()
            return {"gun_id": 0,
                    "develop_act_info": d.get("develop_act_info", []),
                    "outhouse_establish_info": d.get("outhouse_establish_info", []),
                    "user_info": state.ui(d)}
        message = "制造栏位不可用。" if res["why"] == "slot-range" else "无法制造，请检查资源与契约。"
        return dict(_develop_reject(message), gun_id=0)
    state.log_note("Gun/developGun -> gun=%d" % gun_id)
    d = state.load()
    reply = {"gun_id": gun_id,
             "develop_act_info": d.get("develop_act_info", []),
             "outhouse_establish_info": d.get("outhouse_establish_info", []),
             "user_info": state.ui(d)}
    return _achievement_reply(reply)


def _occupied_gun_slots(d):
    from .shop import _gun_slot
    pending = d.get("_build_pending")
    occupied = {s for k in pending if (s := _gun_slot(k))} if isinstance(pending, dict) else set()
    acts = d.get("develop_act_info")
    rows = acts.values() if isinstance(acts, dict) else (acts if isinstance(acts, list) else ())
    for a in rows:
        if isinstance(a, dict):
            slot = _gun_slot(a.get("build_slot") or a.get("slot"))
            if slot:
                occupied.add(slot)
    return occupied


def _gun_build_limit(d):
    from .shop import _gun_slot
    # 沿用批量开工的旧档缺省值。
    return int(_gun_slot(state.ui(d).get('max_build_slot')) or 4)


def _multi_gun_slots(d, num):
    """批量建造取 num 个空槽（升序取最小的 num 个）；不够 → None。

    空槽判据与 `_multi_slots` 的 occupied 集合同口径：1..max_build_slot 里
    既不在 `_build_pending`、也没有 `develop_act_info` 行的槽。
    """
    try:
        max_slot = int(state.ui(d).get("max_build_slot") or 0)
    except (TypeError, ValueError):
        max_slot = 0
    if max_slot <= 0:
        max_slot = 4
    occupied = _occupied_gun_slots(d)
    free = [s for s in range(1, max_slot + 1) if str(s) not in occupied]
    if len(free) < num:
        return None
    return free[:num]


@handler("Gun/developMultiGun")
def develop_multi_gun(uid, req):
    """人形批量 / 重型建造（工厂批量面板 → 确认框「开始制造」）。

    请求器 = RequestBatchDevelopGun（meta 94912，本轮 `lit_slot.py --scan 94912`
    复核键序）：`mp, ammo, mre, part, input_level, build_quick, build_multi,
    build_heavy`（实抓体见设备 requests.log，如
    `{"mp":1000,...,"input_level":1,"build_quick":1,"build_multi":2,
    "build_heavy":1}`）。mp/ammo/mre/part 是**单件**成本：客户端
    SuccessJsonHandleData 用 developNum 相乘后本地扣款（94913 0x27dda24
    `msub w1, w24, w23, w21` → set_mp，其余三项同款）。

    build_heavy 不是独立档位字段，而是请求构造点
    BatchDevelopConfirmBoxController::RequestStartDevelop（meta 78256）里
    `type`（[x19+0x40]）== 2 的派生（94912 0x27dd2dc `ldr w8,[x19,#0x4c]` →
    `cmp w8,#2` → 写 1/0）。故这里直接吃请求里的 build_heavy（客户端已算好），
    缺省 0。

    重型星级档位：**input_level**（= FactoryResourceController._currentLevel，
    meta 78256 0x2aaa18c → w4）。客户端侧它是 1..3 的 1-based 特殊投入档下标
    （special_develop_input "1:3,20:5,50:10" 的第 1/2/3 条 = 3/5/10 个契约·
    核心），上界由 UpdateSPLevelButtonStatus（level == list.Count 关加号）
    锁为 3。服务端用 _heavy_tier_from_level(lv) 映射到 HEAVY_STAR_TIERS，
    lv==0（普通建造 type!=2 分支 get_currentLevel 返回 0）归一为 1 档。
    costs 不是档位：5068 dt=2 的七行四元组按枪种区分，同枪种只有一行。

    响应契约（RequestBatchDevelopGun::SuccessJsonHandleData，meta 94913，
    本轮 `dis_one.py 94913` + `lit_slot.py --scan 94913` 复核）：
      · 非快速（[0x44]=isQuick != 1）：循环 developNum 次（0x27dd58c 取
        [x27+0x48]），逐个读 `gun_ids[i]['id']`(Int) 与 `gun_ids[i]['slot']`
        (Int) → DevelopAction(0x28=gunId / 0x1c=slotId)；
      · 快速（isQuick == 1）：根数组逐行读 `gun_with_user_add` 内的
        `gun_with_user_id`、`gun_id` 字符串，转 Int64、Int32 建 Gun；并按
        `set_quickDevelop(quick - developNum*qi)` 本地扣（qi = type==2 时
        special_develop_quickInput=10，否则 1；94913 0x27dd51c/0x27dd77c）。
    该端点**不走 CheckONE**（94913 全量 661 行反汇编 grep
    `get_text|CheckONE|Decode|gzip` 零命中）→ 必须走标准 '#'+gzip 信封，
    **不能**进 PLAIN_ACK_ROUTES。

    记账：四资源 × developNum + 人形制造契约 item 1 × developNum（与客户端
    本地 msub 同口径）；快速分支产物立即落 gun_with_user_info 并扣 item 3
    × developNum × qi。出池复用 `roll_gun(..., build_heavy=heavy, costs=单件成本)`。
    """
    from .factory import _gun_rows_writable, _rows_writable, _start_gun_pending
    num = _develop_number(req, "build_multi", "developNum", minimum=1, maximum=10)
    per = _multi_costs(req, gun=True)
    lv = _develop_number(req, "input_level", default=0, maximum=3)
    quick = _develop_number(req, "build_quick", default=0, maximum=1)
    heavy = _develop_number(req, "build_heavy", default=0, maximum=1)
    if None in (num, per, lv, quick, heavy):
        return {"_multi_develop_error": "invalid-costs"}
    total = {k: v * num for k, v in per.items()}
    qi = max(1, _game_config_int("special_develop_quickInput", 10)) if heavy else 1
    tier_notes = []

    class _MultiDevelopReject(Exception):
        pass

    def apply(d):
        slots = _multi_gun_slots(d, num)
        if slots is None:
            raise _MultiDevelopReject("slot-range")
        # 快速分支预检 item 3 × num × qi：契约不足整单拒绝，
        # 不能先落行再「持有点到为止」（旧实现会白送整单）。
        if quick and not _develop_quick_ok(d, num * qi):
            raise _MultiDevelopReject("no-quick-contract")
        if not _wallet_payable(d, total)[0]:
            raise _MultiDevelopReject("no-resource")
        # 人形制造契约 item 1 × num：不足整单拒绝（旧实现直接扣成负数）
        if not _contract_payable(d, 1, num)[0]:
            raise _MultiDevelopReject("no-contract")
        pending = _start_gun_pending(d)
        state.add_wallet(d, mp=-total["mp"], ammo=-total["ammo"],
                         mre=-total["mre"], part=-total["part"])
        state.add_item(d, 1, -num)
        acts = _rows_writable(d, 'develop_act_info')
        previous_count = len(acts)
        now = state.now()
        built = []
        for s in slots:
            try:
                gid = roll_gun(per["mp"], per["ammo"], per["mre"], per["part"],
                               input_level=lv, build_heavy=heavy, costs=dict(per),
                               tier_notes=tier_notes)
            except Exception as exc:
                raise _MultiDevelopReject("pool") from exc
            if type(gid) is not int or gid <= 0:
                raise _MultiDevelopReject("pool")
            built.append((s, gid))
            pending[str(s)] = str(gid)
            acts.append({"id": state.next_id(d, "develop_act_info"),
                         "develop_type": "2" if heavy else "0", "item_type": "0",
                         "build_slot": str(s), "start_time": str(now),
                         "gun_id": str(gid), "wish_gun": "0",
                         "is_produce": False})
        _quest_tick(d, "develop_gun", "develop_all", n=num)
        if heavy:
            _quest_tick(d, "special_develop_gun", n=num)
        qrows = []
        if quick:
            # 快速分支：客户端直接按响应建 Gun 对象，服务端必须真落行，
            # 且 gun_with_user_id 与本地行 id 一致（下次全量同步才对得上）。
            guns = _gun_rows_writable(d)
            for s, gid in built:
                try:
                    grow = _new_gun_row(d, gid)
                    instance = str(grow["id"])
                    if not instance.isascii() or not instance.isdecimal() or int(instance) <= 0 or grow["gun_id"] != str(gid):
                        raise ValueError("invalid gun instance")
                    guns.append(grow)
                    _gun_collect_add(d, gid)
                except Exception as exc:
                    raise _MultiDevelopReject("pool") from exc
                qrows.append(grow)
                pending.pop(str(s), None)
            del acts[previous_count:]  # 仅移除本次追加的行，旧行原样保留
            paid, ok = _pay_quick_item(d, num * qi)
            if not ok or paid != num * qi:
                raise _MultiDevelopReject("no-quick-contract")
            # 客户端本地 set_quickDevelop(quick - developNum*qi)：qi 在 type==2
            # （重型）时取 special_develop_quickInput，否则 1。服务端只在存档
            # 里已有该字段时同步扣（缺字段不凭空造，见 open）。
            u = state.ui(d)
            if u.get("quickDevelop") is not None:
                # 镜像按本次实扣 item3 后的余额同步，不解析旧异常镜像。
                u["quickDevelop"] = str(max(0, _item_num(d, 3)))
        _achievement_tick(d, "develop_gun", len(built), uid=uid)
        return built, qrows

    try:
        built, qrows = state.mutate(
            apply, "Gun/developMultiGun n=%s costs=%s heavy=%s quick=%s lv=%s"
                   % (num, total, heavy, quick, lv))
    except _MultiDevelopReject as exc:
        return {"_multi_develop_error": str(exc)}
    for note in tier_notes:
        state.log_note(note)
    print("[develop] Gun/developMultiGun n=%s per=%s heavy=%s quick=%s lv=%s "
          "-> %s" % (num, per, heavy, quick, lv, built), flush=True)
    if quick:
        # 94913 0x27dd478：快速根数组，两个 ID 均为字符串，否则 LitJson 转换失败。
        return _achievement_reply([
            {"gun_with_user_add": {"gun_with_user_id": str(row["id"]), "gun_id": row["gun_id"]}}
            for row in qrows])
    gun_ids = [{"id": gid, "slot": s} for s, gid in built]
    d = state.load()
    return _achievement_reply({
        "gun_ids": gun_ids,
        "develop_act_info": d.get("develop_act_info", []),
        "outhouse_establish_info": d.get("outhouse_establish_info", []),
        "gun_with_user_info": d.get("gun_with_user_info", []),
        "user_info": state.ui(d)})


def _rescue_cost(row):
    """救助站领养单价 → (build_coin, gem)。

    build_tmp_data = "<furniture_id>,<build_coin>,<gem>,<establish_type>,<pet_name>"
    （handlers._rescue_build_tmp 已用官方样本 + 家具表 bonus_id 闭合验证），
    与 Friend/dormInfo 的 establish_build_result 逐字同源。
    build_coin 货币 = user_info.coin1（电池，见 Dorm/get_build_coin 注释）。
    """
    parts = str(row.get("build_tmp_data") or "").split(",")
    bc = int(parts[1]) if len(parts) >= 5 and parts[1].strip().isdigit() else 0
    gm = int(parts[2]) if len(parts) >= 5 and parts[2].strip().isdigit() else 0
    return bc, gm


# ---- 资料室「编撰作战报告」（establish_type 201）-----------------------------
# 客户端契约（2026-10-17 实抓 + 反汇编 RequestEstablishBuildStart）：
#   请求 {establish_type, num, payway, is_quick, cost_id}
#     payway = "build_coin"（电池）/ 其它币种；cost_id = 加速道具 id
#     （505=钻石、506=电池，见 game_config accelerate_write "505:300;506:7500"）。
#   响应：非加速 {}（客户端自己按本地表扣电池/全局经验并起计时器）；
#         加速 {"EstablishBuild": package}（Package::GetPackage 读 'EstablishBuild'）。
#   产物 = 礼物 200001 作战报告书或 5000 道具 46 特种作战报告书。
#   计时器长度 = 设施 205（计算机）当前等级 parameter_1（lv10 = 14400 秒），
#   客户端每帧用 Data.GetExpGiftProduceTime() 重算，所以服务端只写 start/num。
REPORT_GIFT_NORMAL = 200001
REPORT_ITEM_SP = 46


def _report_build_time(d):
    """一本作战报告书的实际撰写时长（秒）= 资料室计算机 205 当前等级参数。"""
    v = _establish_param(d, 205, 1)
    return v if v and v > 0 else 14400


def _report_quick_cost(sec):
    """加速完成费用（客户端 UI 实测：14400s → 70..72 钻石 / 1740..1785 电池）。
    钻石 = ceil(秒/200)；电池 = round(秒/8.07)（客户端本地扣的是同一批常量，
    误差 ±1 会在下次 home 刷新时被服务端值校正）。"""
    return max(1, (int(sec) + 199) // 200), max(1, int(round(int(sec) / 8.07)))


def _grant_report(d, pkg, product, num):
    if product == REPORT_ITEM_SP:
        state.add_item(d, product, num)
        pkg["item_ids"] = "%d-%d" % (product, num)
        _rb_tick(d, "write_squad_report")
    elif product == REPORT_GIFT_NORMAL:
        _chess_grant_gift(d, product, num)
        pkg["gift"] = "%d-%d" % (product, num)
        _rb_tick(d, "write_report")
    else:
        raise _NoAction(_develop_reject("报告书订单无效。"))


def _report_pay_quick(d, sec, cost_id):
    gem, power = _report_quick_cost(sec)
    if cost_id == 505:
        if _fi_int(state.ui(d).get("gem")) < gem:
            return False
        state.add_res(d, gem=-gem)
    elif cost_id == 506:
        if _item_num(d, 506) < power:
            return False
        state.add_item(d, 506, -power)
        _rb_tick(d, "consume_build_coin", n=power)
    else:
        return False
    return True


def _report_estab_row(d, etype):
    for r in d.get("outhouse_establish_info") or []:
        if str(r.get("establish_type")) == str(etype):
            return r
    return None


def _report_order(req, *, finish=False):
    """201 单独校验，拒单不能落入人形/宠物房的成功回包和清单逻辑。"""
    invalid = _develop_reject("报告书订单无效。")
    number = _develop_number(req, "num", minimum=1)
    special = _develop_number(req, "special_report", default=0, maximum=1)
    cost_id = _develop_number(req, "cost_id", default=0)
    payway = req.get("payway", "")
    flag = str(req.get("is_quick", False)).lower()
    if (flag not in ("true", "false", "1", "0") or special is None
            or ((not finish or "num" in req) and number is None)
            or cost_id not in (0, 505, 506) or payway not in ("", "gem", "gem_pay", "build_coin")):
        return invalid
    quick = flag in ("true", "1")
    method = 506 if payway == "build_coin" else 505 if payway else 0
    if (cost_id and method and cost_id != method) or (quick and not (cost_id or method)):
        return invalid
    product = REPORT_ITEM_SP if special else REPORT_GIFT_NORMAL

    def apply(d):
        row = _report_estab_row(d, "201")
        limit = _establish_param(d, 206, 1)
        if row is None or not limit:
            raise _NoAction(invalid)
        start = _develop_number(row, "build_starttime", default=0)
        count = _develop_number(row, "build_num", default=0, maximum=limit)
        tmp = row.get("build_tmp_data")
        now = state.now()
        pkg = _package()
        if finish:
            if (not start or start > now or not count
                    or tmp not in ("%d:%d" % (REPORT_GIFT_NORMAL, count), "%d:%d" % (REPORT_ITEM_SP, count))
                    or ("num" in req and number != count)
                    or ("special_report" in req and tmp != "%d:%d" % (product, count))):
                raise _NoAction(invalid)
            sec = max(0, start + _report_build_time(d) - now)
            if sec and (not quick or not _report_pay_quick(d, sec, cost_id or method)):
                raise _NoAction(_develop_reject("报告书未完成或加速费用不足。"))
            _grant_report(d, pkg, int(tmp.split(":")[0]), count)
            row.update(build_starttime="0", build_num="0", build_tmp_data=None)
            return {"outhouse_establish_info": [row], "EstablishBuild": pkg, "user_info": state.ui(d)}

        if number > limit or start != 0 or count != 0 or tmp not in (None, ""):
            raise _NoAction(invalid)
        exp = _game_config_int("squad_spreport_exp", 3000) if special else 3000
        power = _game_config_int("squad_spreport_battery", 3) if special else 3
        if (exp <= 0 or power <= 0 or _item_num(d, 507) < number * exp
                or _item_num(d, 506) < number * power):
            raise _NoAction(_develop_reject("编撰材料不足。"))
        # 先在草稿扣基本费用，加速按余量判断。任何一步拒绝都会丢弃整份草稿。
        state.add_item(d, 507, -number * exp)
        state.add_item(d, 506, -number * power)
        _rb_tick(d, "consume_build_coin", n=number * power)
        if quick:
            if not _report_pay_quick(d, _report_build_time(d), cost_id or method):
                raise _NoAction(_develop_reject("报告书加速费用不足。"))
            _grant_report(d, pkg, product, number)
            return {"EstablishBuild": pkg}
        row.update(build_starttime=str(now), build_num=str(number), build_tmp_data="%d:%d" % (product, number))
        return {}

    try:
        return _commit_action(apply, "Outhouse/report %s" % ("finish" if finish else "start"))
    except (OSError, ValueError):
        return _develop_reject("报告书保存失败，请重试。")


@handler("Outhouse/establish_build")
def establish_build(uid, req):
    """开始建造/编撰（RequestEstablishBuildStart → 'Outhouse/establish_build'）。

    报告书（201）：扣 num×3 电池 + num×3000 全局经验（客户端同步本地扣一次，
    服务端落同一笔，避免下次 home 又把经验刷回来）；写 build_starttime/num，
    计时结束后客户端打 establish_build_finish 取产物。
    加速（is_quick）：立即产出并返回 EstablishBuild 包，按剩余时间扣钻石/电池。
    """
    etype = _develop_number(req, "establish_type", minimum=1)
    if etype is None:
        return _develop_reject("设施类型无效。")
    if etype == 201:
        return _report_order(req)
    etype = str(etype)
    try:
        num = int(req.get("num") or 0)
    except (TypeError, ValueError):
        num = 0
    quick = bool(req.get("is_quick"))
    payway = str(req.get("payway") or "")
    try:
        cost_id = int(req.get("cost_id") or 0)
    except (TypeError, ValueError):
        cost_id = 0
    now = state.now()

    def apply(d):
        row = _report_estab_row(d, etype)
        pkg = _package()
        if row is None:
            return {"EstablishBuild": pkg}
        row["build_starttime"] = str(now)
        row["build_num"] = str(num)
        return {}

    res = state.mutate(apply, "Outhouse/establish_build type=%s num=%d quick=%s "
                             "payway=%s cost=%s"
                             % (etype, num, quick, payway, cost_id))
    state.log_note("Outhouse/establish_build -> %s"
                   % json.dumps(res, ensure_ascii=False)[:300])
    return res


@handler("Outhouse/establish_build_finish")
def establish_build_finish(uid, req):
    """建造完成（实抓请求 {"establish_type":103,"payway":"build_coin",
    "is_quick":false,"cost_id":0}，logs/mission_bodies.log:9580）。

    响应**必须**含 'EstablishBuild' 包：RequestEstablishBuildEnd::
    SuccessJsonHandleData（VA 0x2b130c4）= Package::.ctor(resp) +
    Package::GetPackage(name='EstablishBuild')（rtkeys 95201 实证），缺了它
    产物落不了地。客户端随后自己按本地表扣 build_coin/gem
    （UserInfo::get_buildCoin/get_gem + set_*，VA 0x2b1433c-0x2b14444），
    所以服务端只在**有产物**时动账、不重复扣。

    产物：
      · 人形建造室（establish_type 101）：仅收已到点的枪，包内 gun_id
        （成本在 Gun/developGun 已扣）；
      · 宠物房：房间行的 furniture_id / build_tmp_data 里带宠物家具
        （家具表 classes/type==299）时产出一只宠物 —— 家具实例行 + 追加进
        explore_info.pets（客户端 ExploreData::GetPets VA 0x2de19d0 用
        GameData.listFurniture 按实例 id 解析，查不到就静默丢弃）。
    """
    etype = _develop_number(req, "establish_type", default=101, minimum=1)
    if etype is None:
        return _develop_reject("设施类型无效。")
    if etype == 201:
        return _report_order(req, finish=True)
    etype = str(etype)
    quick = bool(req.get("is_quick"))
    payway = str(req.get("payway") or "")

    if etype == "101":
        from .factory import _collect_build

        def collect_guns(d):
            room = _report_estab_row(d, "101")
            selected = _develop_number(req, "build_slot", "slot", default=0, minimum=1)
            if room is None or selected is None:
                raise _NoAction(_develop_reject("暂无已完成的人形建造。"))
            pkg = _package()
            acts = dict(_act_rows_of(d, "gun"))
            pending = d.get("_build_pending") or {}
            # 一行 101 可汇总多个制造槽，room_id 不能用来枚举产物。
            for slot in sorted(_occupied_gun_slots(d), key=_fi_int):
                if not slot or (selected and slot != str(selected)):
                    continue
                # 旧 act 有计时但缺产物时，用实际待领枪号补查时长，不改写未到点槽。
                act = acts.get(slot)
                if act and not _develop_ident("gun", act):
                    gid = _fi_int(pending.get(slot))
                    if gid <= 0 or not _develop_finished("gun", gid, act.get("start_time")):
                        continue
                # 此入口没有快速制造契约结算，不能把设施的 is_quick 当作快造授权。
                gun, _, _ = _collect_build(d, slot, quick=False)
                if gun:
                    pkg["gun_id"].append(int(gun["gun_id"]))
            if not pkg["gun_id"]:
                raise _NoAction(_develop_reject("暂无已完成的人形建造。"))
            return {"outhouse_establish_info": [room], "EstablishBuild": pkg,
                    "user_info": state.ui(d)}

        return _commit_action(collect_guns, "Outhouse/establish_build_finish type=101")

    def apply(d):
        rows = [r for r in d.get("outhouse_establish_info") or []
                if str(r.get("establish_type")) == etype]
        row = rows[0] if rows else None
        pkg = _package()
        pet_ids = _pet_furniture_ids()        # 宠物房：房间行里带宠物家具 id
        # 只在**有未领取产物**（build_tmp_data 非空，形如 "40202,600,600,103,2202"，
        # 首字段 = 该房产物）时才产出；产出成功才清空 → 重复调用不会刷宠物。
        bought = False
        if row is not None and pet_ids and row.get("build_tmp_data"):
            cand = []
            for tok in str(row.get("build_tmp_data") or "").replace("|", ",").split(","):
                tok = tok.strip()
                if tok in pet_ids and tok not in cand:
                    cand.append(tok)
            fid = str(row.get("furniture_id") or "")
            if fid in pet_ids and fid not in cand:
                cand.append(fid)
            # 领养成本（build_coin = coin1 电池 / gem）：payway 选币种，
            # 付不起就整单不做（产物留在房里，下轮还能领）。
            bc, gm = _rescue_cost(row)
            u = state.ui(d)
            need, have = ((gm, int(u.get("gem") or 0)) if payway == "gem"
                          else (bc, int(u.get("coin1") or 0)))
            if cand and (need <= 0 or have >= need):
                if need > 0:
                    if payway == "gem":
                        state.add_res(d, gem=-need)
                    else:
                        state.add_res(d, coin1=-need)
                        _rb_tick(d, "consume_build_coin", n=need)
                frows = d.setdefault("furniture_with_user_info", [])
                nid = max([int(x.get("id") or 0) for x in frows]
                          + [int(d.get("furniture_id_seq") or 0)]) + 1
                inst = []
                for f in cand:
                    frows.append({"id": str(nid), "dorm": "0", "x": -1, "y": -1,
                                  "furniture_id": str(f)})
                    inst.append(str(nid))
                    nid += 1
                d["furniture_id_seq"] = nid - 1
                _refresh_dorm_meta(d)
                ex = _explore_info(d)
                ex["pets"] = list(ex.get("pets") or []) + inst
                _rb_tick(d, "adopt_pet", n=len(inst))
                # 与 _grant_package 同口径：客户端 GetPackage 逐元素读
                # dorm_with_user_id / furniture_id，纯 int 会抛
                # JsonData not a dictionary（2026-10-14 实机定案）。
                pkg["furniture"] = [{"dorm_with_user_id": int(i),
                                     "furniture_id": f}
                                    for i, f in zip(inst, cand)]
                bought = True
                state.log_note("救助站领养 furniture=%s 实例=%s 付 %s=%d"
                               % (cand, inst, payway or "build_coin", need))
            elif cand:
                state.log_note("救助站领养失败：%s 不足（需 %d 有 %d），产物保留"
                               % (payway or "build_coin", need, have))
        if row is not None and (bought or not pet_ids
                                or not row.get("build_tmp_data")):
            row["build_starttime"] = "0"
            row["build_num"] = "0"
            row["build_tmp_data"] = None
            # 102 的建造列归制造对账管：这里写 0 后立刻按 act 条数纠正，
            # 否则登录对账每次都要改回来（无谓写盘），也与 _outhouse_want
            # 的口径打架。
            if etype in OUTHOUSE_DEVELOP_ROOMS:
                _sync_outhouse_build(d, etype)
        return row, pkg

    row, pkg = state.mutate(apply, "Outhouse/establish_build_finish type=%s "
                                   "quick=%s payway=%s" % (etype, quick, payway))
    state.log_note("Outhouse/establish_build_finish -> %s"
                   % json.dumps(pkg, ensure_ascii=False))
    d = state.load()
    return {"outhouse_establish_info": [row] if row else [],
            "EstablishBuild": pkg,
            "user_info": state.ui(d)}


# ---------------------------------------------------------------- 自己的名片设置
_PROFILE_INT_MAX = 10 ** 18


def _safe_log_repr(value, limit=120):
    """日志安全 repr：大整数/坏对象的 repr 失败时回退占位，不抛异常。"""
    try:
        text = repr(value)
    except (ValueError, TypeError, OverflowError):
        return "<unrepr>"
    if len(text) > limit:
        return text[:limit] + "...(len=%d)" % len(text)
    return text


# 506 先校验 CheckONE，再按请求参数更新本地名片。拒绝时不要返回成功 ACK。


def _profile_ascii_int(value, allow_sign=False):
    """ASCII 十进制数字串 → int；非 ASCII 数字（²/①/⁰）/超长串/超范围回 None。

    str.isdigit() 对 Unicode 上标/带圈数字为 True 但 int() 抛 ValueError；
    Python 3.11+ 对超过 4300 位的 int 字符串也抛 ValueError。两者都会让
    明文 ack setter 变成 HTTP 500，必须统一转安全 int。
    """
    s = str(value).strip()
    pat = r"^-?[0-9]+$" if allow_sign else r"^[0-9]+$"
    if not re.fullmatch(pat, s):
        return None
    digits = s[1:] if (allow_sign and s.startswith("-")) else s
    if len(digits) > len(str(_PROFILE_INT_MAX)):
        return None
    try:
        n = int(s)
    except (TypeError, ValueError):
        return None
    return n if abs(n) <= _PROFILE_INT_MAX else None


def _utf8_writable(text):
    """字符串能否按 UTF-8 编码落盘（拒绝孤立代理项，避免 json.dumps/
    write_text 抛 UnicodeEncodeError 变 HTTP 500）。"""
    try:
        text.encode("utf-8")
        return True
    except (UnicodeEncodeError, AttributeError):
        return False


def _profile_int_value(req, key):
    """请求键 → int；缺键/坏值/超范围回 None（0 是合法值，不能用 or 吞掉）。"""
    if not isinstance(req, dict) or key not in req:
        return None
    val = req.get(key)
    if isinstance(val, bool):
        # bool 不是整型 id（与 _profile_medal_int 同口径）：拒绝，避免
        # team_id=True 被当成 team 1 落库。
        return None
    if isinstance(val, int):
        return val if abs(val) <= _PROFILE_INT_MAX else None
    if isinstance(val, float) and val.is_integer():
        if abs(val) > _PROFILE_INT_MAX:
            return None
        return int(val)
    if isinstance(val, str):
        return _profile_ascii_int(val, allow_sign=True)
    return None


def _write_friend_profile(updates, note):
    """把若干字段原子写入 L1 user_friend_info（空表不写盘）。"""
    if not updates:
        return 0

    def apply(d):
        fi = d.get("user_friend_info")
        if not isinstance(fi, dict):
            fi = d["user_friend_info"] = {}
        fi.update(updates)
        return len(updates)

    return state.confirmed_mutate(apply, note)


def _gun_favor_needs_migration(raw):
    """favor 缺失/None/空串/数值 0 → True；已有非零值（含 500000/1000000
    /2000000 等）→ False。非数字脏值不猜，保持原样。"""
    if raw is None:
        return True
    if isinstance(raw, bool):
        return False
    s = str(raw).strip()
    if not s:
        return True
    try:
        return Decimal(s).is_zero()
    except InvalidOperation:
        return False


def settle_login_inventory_now():
    """先修实例编号，再补缺行。已用完的卡和非零好感均保留。"""
    def repair(d):
        items = state.rows_list(d, "item_with_user_info")
        state.battlepass_points(d, merge=True)
        state.sync_battlepass_pt_item(d)
        state.repair_missing_item_ids(d)
        if not any(str(it.get("item_id")) == "3" for it in items):
            items.append(dict(id=state._next_item_row_id(d, items), item_id="3",
                              number="0", last_recover_time="0"))
        if not _rename_card_rows(d):
            state.add_item(d, 13, 1)
        for gun in state.rows_list(d, "gun_with_user_info"):
            if _gun_favor_needs_migration(gun.get("favor")):
                gun["favor"] = "500000"

    def due(d):
        items = d.get("item_with_user_info")
        guns = d.get("gun_with_user_info")
        if not isinstance(items, list) or not isinstance(guns, list):
            return True
        keys = [state._normalize_item_id(r.get("id")) for r in items if isinstance(r, dict)]
        if len(set(keys)) != len(items) or None in keys or state.battlepass_points(d)[1]:
            return True
        pt = d.get("battlepass_pt_item")
        if (isinstance(pt, dict) and "10606" in pt
                and str(pt.get("10606")) != str(state.battlepass_points(d)[0])):
            return True
        if not _rename_card_rows(d) or not any(str(r.get("item_id")) == "3" for r in items):
            return True
        return any(not isinstance(g, dict) or _gun_favor_needs_migration(g.get("favor")) for g in guns)

    return state.mutate_if(due, repair, "login inventory and favor")[0]


def _save_profile(route, edit):
    with state.account_write(), state._lock:
        d = state.load()
        fi = d.get("user_friend_info")
        if not isinstance(fi, dict):
            fi = d["user_friend_info"] = {}
        error = edit(d, fi)
        if error:
            return {"__raw_text__": "error:202|" + error}
        state.save(d, route)
    return []


def _profile_medal_int(val):
    """勋章 id 元素 → 正整数；非法/超范围回 None。"""
    if isinstance(val, bool) or val is None:
        return None
    if isinstance(val, int):
        return val if 0 < val <= _PROFILE_INT_MAX else None
    if isinstance(val, float) and val.is_integer():
        if abs(val) > _PROFILE_INT_MAX:
            return None
        n = int(val)
        return n if n > 0 else None
    if isinstance(val, str):
        n = _profile_ascii_int(val)
        if n is not None and n > 0:
            return n
    return None


def _profile_error(message):
    return {"__raw_text__": "error:202|" + message}


@handler("Friend/setCard")
def friend_set_card(uid, req):
    """5070 当前各类外观均需正数道具。请求中的外观编号 0 表示清除。"""
    error = "名片外观无效或未拥有。"
    kinds = {"headpic_id": 1, "card_id": 2, "homebg_id": 3, "frame_id": 4}

    def apply(d, fi):
        if not isinstance(req, dict):
            return error
        updates = {}
        for key, value in req.items():
            field = "card_id" if key in ("card", "id") else key
            if field not in kinds:
                continue
            if (type(value) is not int or not 0 <= value <= 2147483647
                    or (field in updates and updates[field] != value)):
                return error
            updates[field] = value
        if not updates:
            return error
        if any(updates.values()):
            items = {(r[0], r[2]): r[1] for r in _stc_zip_rows(5070) if len(r) >= 3}
            for field, value in updates.items():
                if value == 0:
                    continue
                item = items.get((value, kinds[field]))
                if type(item) is not int or item <= 0 or _item_num(d, item) <= 0:
                    return error
        for field, new in updates.items():
            if new and new != _fi_int(fi.get(field)) and field in ("card_id", "headpic_id"):
                _rb_tick(d, "friend_card_change" if field == "card_id" else "friend_headpic_change")
            fi[field] = str(new)
        return None

    return _save_profile("Friend/setCard", apply)


@handler("Friend/setDorm")
def friend_set_dorm(uid, req):
    """设置展示宿舍（请求键 dorm_id；只写 user_friend_info.dorm_id）。

    不改 homebg_id（旧实现把 dorm_id 同时写进 homebg_id 是错的）。
    成功/非法都回明文 ack []，非法不改档。
    """
    if not isinstance(req, dict):
        state.log_note("Friend/setDorm 非对象请求，不落库")
        return []
    val = _profile_int_value(req, "dorm_id")
    if val is None or val < 0:
        state.log_note("Friend/setDorm dorm_id=%s 非法，不落库"
                       % (_safe_log_repr(req.get("dorm_id")),))
        return []
    from .common import _seven_uint
    from .social import DORM_ROOMS
    with state._lock:
        d = state.load()
        ui = d.get("user_info")
        if not isinstance(ui, dict):
            return []
        # 旧档省略上限时只允许基础房；显式坏值不能当作默认值。0 表示不指定展示房。
        rooms = _seven_uint(ui.get("maxdorm", DORM_ROOMS), low=1, high=14)
        if rooms is None or val > rooms:
            return []
        fi = d.get("user_friend_info")
        if not isinstance(fi, dict):
            fi = d["user_friend_info"] = {}
        if fi.get("dorm_id") != str(val):
            fi["dorm_id"] = str(val)
            state.save(d, "Friend/setDorm dorm_id=%d" % val)
    return []


# 官方 PC 好友/名片 team_info 的 24 键（真实 L1 10 行统一键集）。setTeam 从
# 玩家 gun 源行构造时只透传这些键，避免把 is_locked/can_click/team_id/life/
# ammo/mre/equip4 等写进名片梯队（客户端对可选键有 Contains 守卫，但官方
# 样本没有这些键；is_locked=true 会让队员显示锁定/不可点，r31 审计）。
TEAM_INFO_ROW_KEYS = (
    "dodge", "equip1", "equip2", "equip3", "favor", "group_id",
    "gun_exp", "gun_id", "gun_level", "gun_with_user_id", "hit", "id",
    "if_modification", "location", "number", "position", "pow", "rate",
    "skill1", "skill2", "skin", "soul_bond", "user_id", "zone_id")


def _team_info_row(row):
    """只保留官方 team_info 的 24 键（不改字段值/类型）。"""
    return {k: row[k] for k in TEAM_INFO_ROW_KEYS if k in row}


def _profile_team_zone_id(d):
    """自己名片梯队行的 zone_id（官方 team_info 24 键之一）。

    真实 L1 的 gun_with_user_info 无 zone_id，而 user_friend_info.f_zoneid
    （真实档 "1000"）= 官方名片行 zone_id；缺失时用 "0" 补齐，保证 setTeam
    构造的每行都有 zone_id。
    """
    fi = d.get("user_friend_info") if isinstance(d, dict) else None
    raw = fi.get("f_zoneid") if isinstance(fi, dict) else None
    if raw in (None, "") and isinstance(fi, dict):
        raw = fi.get("zone_id")
    s = str(raw).strip() if raw is not None else ""
    return s or "0"


def _profile_team_rows(d, team_id, group_id):
    """按当前用户所选梯队（gun_with_user_info.team_id）构造 5 行名片梯队。

    行形状严格走 social._gun_row(strict=True)：user_id=自己的社交 id、
    group_id=请求展示组（1=昼/2=夜）、location=槽位 1..5、position 沿用
    源行（缺失才按槽位生成）。缺员槽位补 gun_id=0 的空槽行（usercard 的
    _friend_team_info 只下发 gun_id>0 的真实成员，不会伪造人形）。
    zone_id 用 user_friend_info.f_zoneid 补齐。完整成员为官方 24 键；
    空槽仅存 16 键，不伪造装备、好感、经验、等级、改造或誓约字段。
    """
    fuid = _self_friend_uid(d)
    zone_raw = _profile_team_zone_id(d)
    raw_guns = d.get("gun_with_user_info") if isinstance(d, dict) else None
    if isinstance(raw_guns, list):
        gun_rows = raw_guns
    elif isinstance(raw_guns, dict):
        gun_rows = [v for v in raw_guns.values() if isinstance(v, dict)]
    else:
        gun_rows = []
    guns = []
    for g in gun_rows:
        if not isinstance(g, dict):
            continue
        if _formation_id(g.get("team_id")) != team_id:
            continue
        if _fi_int(g.get("gun_id"), 0) <= 0:
            continue
        guns.append(g)
    if not guns:
        return None
    slots = {}
    rest = []
    for g in sorted(guns, key=lambda r: (_fi_int(r.get("location"), 99),
                                         _fi_int(r.get("position"), 99),
                                         str(r.get("id") or ""))):
        loc = _fi_int(g.get("location"), 0)
        if 1 <= loc <= 5 and loc not in slots:
            slots[loc] = g
        else:
            rest.append(g)
    for g in rest:
        for slot in range(1, 6):
            if slot not in slots:
                slots[slot] = g
                break
    rows = []
    for slot in range(1, 6):
        src = slots.get(slot)
        if src is not None:
            row = _team_info_row(_gun_row(src, user_id=fuid,
                                          group_id=group_id,
                                          idx=slot - 1, strict=True))
            # location 必须是槽位键 1..5；position 尽量沿用源行（缺失才生成）。
            row["location"] = slot
            if _fi_int(row.get("position"), 0) <= 0:
                row["position"] = slot
        else:
            row = _team_info_row(_gun_row({}, user_id=fuid,
                                          group_id=group_id,
                                          idx=slot - 1, strict=True))
            row["location"] = slot
            row["position"] = slot
        if zone_raw:
            row["zone_id"] = zone_raw
        rows.append(row)
    return rows


def _profile_sangvis_rows(d, team_id, group_id):
    """按实际融合梯队成员展开；None 表示编成记录与仓库不一致。"""
    pool = {str(s["id"]): s for s in _rows_of(d, "sangvis_with_user_info") if s.get("id")}
    rows, used_slots, used_ids = [], set(), set()
    for team in _rows_of(d, "sangvis_team_with_user_info"):
        if _formation_id(team.get("team_id")) != team_id:
            continue
        members = team.get("info") or {}
        if not isinstance(members, dict):
            return None
        for slot, member in members.items():
            if not isinstance(member, dict):
                return None
            sid = str(member.get("sangvis_with_user_id") or 0)
            if sid == "0":
                continue
            location = _fi_int(slot)
            if (sid not in pool or not 1 <= location <= 9
                    or location in used_slots or sid in used_ids):
                return None
            used_slots.add(location)
            used_ids.add(sid)
            rows.append(dict(pool[sid], group_id=str(group_id), location=str(location),
                             position=str(member.get("position") or 0), sangvis_with_user_id=sid))
    return rows


@handler("Friend/setTeam")
def friend_set_team(uid, req):
    """设置名片展示梯队（请求键 team_id + group_id）。

    team_id = 选中的梯队 id（gun_with_user_info.team_id 1..14）；
    group_id = 展示组（1=昼 / 2=夜，不是人形/融合分组）。从当前用户对应
    梯队成员构造 5 行（_gun_row strict 形状）写入 user_friend_info.team_info；
    只替换请求 group_id 那一组，另一展示组（昼/夜）的行原样保留（真实档
    team_info 为 1/2 两组各 5 行并存）。重登保持，Friend/usercard 自己名片
    读它。兼容旧请求：省略 group_id 默认昼组 1。缺失或非法 team_id 回 []；
    显式传入非法 group_id 回明文 error:202。两种拒绝均不改档。
    """
    if not isinstance(req, dict):
        state.log_note("Friend/setTeam 非对象请求，不落库")
        return []
    legacy_keys = ("team_info", "teams", "guns")
    legacy = [req[k] for k in legacy_keys if k in req] if "team_id" not in req and "group_id" not in req else []
    if legacy and (len(legacy) != 1 or not isinstance(legacy[0], list)
                   or not 1 <= len(legacy[0]) <= 5 or not all(isinstance(r, dict) for r in legacy[0])):
        return []
    # 显式坏展示位优先拒绝；只有展示位合法/省略时，坏 team_id 才保留旧 ACK。
    group_id = _profile_int_value(req, "group_id") if "group_id" in req else 1
    if group_id not in (1, 2):
        return _profile_error("请选择有效的梯队和展示位。")
    team_id = _profile_int_value(req, "team_id")
    if not legacy and (team_id is None or team_id <= 0):
        state.log_note("Friend/setTeam team_id=%s 非法，不落库"
                       % (_safe_log_repr(req.get("team_id")),))
        return []

    def apply(d, rows, sangvis):
        # user_info / user_friend_info 坏容器（None/标量/list）：归一为 dict
        # 留痕，避免 _self_friend_uid / 名片写入 AttributeError → 500。
        ui_bad = d.get("user_info")
        if not isinstance(ui_bad, dict):
            if "user_info" in d:
                state.log_note("Friend/setTeam: user_info=%s 坏档已归一为 dict"
                               % type(ui_bad).__name__)
            d["user_info"] = {}
        fi_bad = d.get("user_friend_info")
        if not isinstance(fi_bad, dict):
            if "user_friend_info" in d:
                state.log_note("Friend/setTeam: user_friend_info=%s 坏档已归一为 dict"
                               % type(fi_bad).__name__)
            d["user_friend_info"] = {}
        # gun_with_user_info 坏容器（dict/标量/None）：dict 保留 dict 行并
        # 归一为 list，标量归一为 [] 留痕，避免 TypeError 500（2026-12-22 复核）。
        guns = d.get("gun_with_user_info")
        if not isinstance(guns, list):
            src = guns
            if isinstance(guns, dict):
                guns = [v for v in guns.values() if isinstance(v, dict)]
            else:
                guns = []
            d["gun_with_user_info"] = guns
            if src is not None:
                state.log_note("gun_with_user_info=%s 坏档已归一为 list（%d 行）"
                               % (type(src).__name__, len(guns)))
        fi = d["user_friend_info"]
        fairies = [dict(f, group_id=str(group_id), fairy_with_user_id=str(f["id"]))
                   for f in _rows_of(d, "fairy_with_user_info")
                   if rows and _fi_int(f.get("team_id")) == team_id and _fi_int(f.get("id")) > 0]
        for key, group_rows, default_group in (("team_info", rows, 1),
                                               ("fairy_info", fairies, 1),
                                               ("sangvis_info", sangvis, 2)):
            kept = [r for r in _rows_of(fi, key)
                    if _fi_int(r.get("group_id"), default_group) != group_id]
            if group_rows or key in fi:
                fi[key] = sorted(kept + group_rows,
                                 key=lambda r: _fi_int(r.get("group_id"), default_group))

    with state._lock:
        d = state.load()
        if legacy:
            # 旧格式只选择真实梯队。忽略请求中的属性、位置和装备，实例与型号须一致。
            inventory = _rows_of(d, "gun_with_user_info")
            members = set()
            for selected in legacy[0]:
                instance = _profile_int_value(selected, "gun_with_user_id") if "gun_with_user_id" in selected else _profile_int_value(selected, "id")
                model = _profile_int_value(selected, "gun_id") if "gun_id" in selected else None
                if instance == 0 and model == 0:
                    continue  # 旧全队列表可含空槽
                if instance is None or instance <= 0 or instance in members:
                    return []
                matches = [g for g in inventory if _profile_int_value(g, "id") == instance]
                if len(matches) != 1:
                    return []
                gun = matches[0]
                actual_model = _profile_int_value(gun, "gun_id")
                actual_team = _formation_id(gun.get("team_id"))
                if (not actual_model or not actual_team or actual_model < 0 or actual_team < 0
                        or ("gun_id" in selected and model != actual_model)
                        or (team_id is not None and actual_team != team_id)):
                    return []
                team_id = actual_team
                members.add(instance)
            if not members:
                return []
        rows = _profile_team_rows(d, team_id, group_id)
        sangvis = _profile_sangvis_rows(d, team_id, group_id)
        if sangvis is None:
            return _profile_error("融合势力梯队已变化，请重新选择。")
        if rows and sangvis:
            return _profile_error("梯队为空或编队冲突，请重新选择。")
        if not rows and not sangvis:
            state.log_note("Friend/setTeam team_id=%d 无对应梯队成员，不落库" % team_id)
            return []
        apply(d, rows or [], sangvis)
        state.save(d, "Friend/setTeam team_id=%d group_id=%d" % (team_id, group_id))
    return []


@handler("Friend/setIntro")
def friend_set_intro(uid, req):
    """设置签名（请求键 intro）。回明文 ack []；非法不改档。"""
    if not isinstance(req, dict):
        state.log_note("Friend/setIntro 非对象请求，不落库")
        return []
    if "intro" in req:
        raw = req.get("intro")
    elif "comment" in req:
        raw = req.get("comment")           # 旧别名兼容
    else:
        state.log_note("Friend/setIntro 缺 intro，不落库")
        return []
    if not isinstance(raw, str):
        state.log_note("Friend/setIntro intro=%s 非法，不落库"
                       % (_safe_log_repr(raw),))
        return []
    if not _utf8_writable(raw):
        state.log_note("Friend/setIntro intro 含孤立代理项/不可编码，不落库")
        return []
    _write_friend_profile({"intro": raw},
                          "Friend/setIntro len=%d" % len(raw))
    return []


@handler("Friend/setMedal")
def friend_set_medal(uid, req):
    """设置展示勋章（请求键 medal_ids_arr，JSON 数组）。

    按所选 id 过滤/生成 user_friend_info.medal（{id,level,num}）与
    medal_with_user（官方形状 user_id/medal_id/level/num/first_time/
    last_time/update_time）——UserCard/_medal_rows 只读这两块。已有
    medal_with_user_info / 旧名片行里的等级、数量、时间原样沿用；没有
    记录的 id 生成 level=1/num=1 的合法行。非法/缺键/非数组回 [] 不改档。
    """
    if not isinstance(req, dict):
        state.log_note("Friend/setMedal 非对象请求，不落库")
        return []
    legacy = "medal_ids_arr" not in req and ("medal" in req or "medal_list" in req)
    raw = req.get("medal_ids_arr") if not legacy else req.get("medal", req.get("medal_list"))
    if legacy and isinstance(raw, dict):
        raw = [raw]
    if isinstance(raw, str):
        try:
            raw = json.loads(raw) if len(raw) <= 8192 else None
        except (ValueError, RecursionError):
            raw = None
    if not isinstance(raw, (list, tuple)):
        state.log_note("Friend/setMedal medal_ids_arr=%s 非法，不落库"
                       % (_safe_log_repr(req.get("medal_ids_arr")),))
        return []
    ids = []
    for item in raw:
        if isinstance(item, dict):
            val = (item.get("medal_id")
                   if item.get("medal_id") is not None else item.get("id"))
        else:
            val = item
        if (type(val) is int and val == 0) or val == "0":
            continue
        mid = _profile_medal_int(val)
        if mid is None:
            state.log_note("Friend/setMedal medal_ids_arr 元素 %s 非法，不落库"
                           % (_safe_log_repr(item),))
            return []
        if mid not in ids:
            ids.append(mid)

    def apply(d):
        fi = d.get("user_friend_info")
        if not isinstance(fi, dict):
            fi = d["user_friend_info"] = {}
        ui = d.get("user_info")
        if not isinstance(ui, dict):
            ui = {}
        self_uid = str(fi.get("f_userid") or ui.get("id") or "")
        wu_src, m_src = {}, {}

        def _collect(source, key_id, key_medal):
            if not isinstance(source, (list, tuple)):
                return
            for row in source:
                if not isinstance(row, dict):
                    continue
                mid = _fi_int(row.get(key_medal)
                              if row.get(key_medal) is not None
                              else row.get(key_id), 0)
                if mid <= 0:
                    continue
                wu_src.setdefault(mid, row)
                m_src.setdefault(mid, row)

        _collect(fi.get("medal_with_user"), "id", "medal_id")
        _collect(d.get("medal_with_user_info"), "id", "medal_id")
        _collect(fi.get("medal"), "id", "id")
        strict_owned = (not isinstance(d.get("medal_with_user_info"), (list, dict))
                        and not isinstance(fi.get("medal_with_user"), (list, tuple)))
        if strict_owned and any(mid not in wu_src and mid not in m_src for mid in ids):
            raise _NoAction({"__raw_text__": "error:202|请重新选择已获得的勋章。"})
        medals, with_user = [], []
        for mid in ids:
            w = wu_src.get(mid) or {}
            m = m_src.get(mid) or {}
            level = str(w.get("level") if w.get("level") is not None
                        else (m.get("level") if m.get("level") is not None
                              else "1") or "1")
            num_raw = w.get("num") if w.get("num") is not None else m.get("num")
            num = str(num_raw if num_raw is not None else "1")
            first_time = str(w.get("first_time") or m.get("first_time") or "")
            last_time = str(w.get("last_time") or m.get("last_time") or "")
            update_time = str(w.get("update_time")
                              if w.get("update_time") is not None
                              else (m.get("update_time") or "0"))
            medals.append({"id": mid, "level": level, "num": num})
            with_user.append({
                "user_id": str(w.get("user_id") or self_uid),
                "medal_id": str(mid),
                "level": level,
                "num": num,
                "first_time": first_time,
                "last_time": last_time,
                "update_time": update_time,
            })
        fi["medal"] = medals
        fi["medal_with_user"] = with_user
        return len(medals)

    try:
        state.mutate(apply, "Friend/setMedal ids=%s" % ids)
    except _NoAction as rejected:
        return rejected.args[0] if rejected.args else []
    return []


@handler("Friend/setMedalIsVisible")
def friend_set_medal_visible(uid, req):
    """设置勋章可见性（请求键 is_visible，bool/int；客户端 CheckONE）。

    显式判断 is_visible is not None（0/False 不能被 or 吞成 1），写
    user_friend_info.medal_is_visible 为 '0'/'1'。回明文 ack []。
    """
    if not isinstance(req, dict):
        state.log_note("Friend/setMedalIsVisible 非对象请求，不落库")
        return []
    if "is_visible" in req:
        raw = req.get("is_visible")
    elif "medal_is_visible" in req:
        raw = req.get("medal_is_visible")   # 旧别名兼容
    else:
        state.log_note("Friend/setMedalIsVisible 缺 is_visible，不落库")
        return []
    if raw is None:
        state.log_note("Friend/setMedalIsVisible is_visible=None，不落库")
        return []
    if isinstance(raw, bool):
        vis = 1 if raw else 0
    elif isinstance(raw, (int, float)):
        # JSON NaN/Infinity/-Infinity（json.loads 默认接受）int() 会抛
        # ValueError/OverflowError → 500；按非法值拒绝并回明文 ack []。
        if isinstance(raw, float) and not raw.is_integer():
            state.log_note("Friend/setMedalIsVisible is_visible=%s 非整数或非有限浮点，"
                           "不落库" % (_safe_log_repr(raw),))
            return []
        vis = 1 if int(raw) != 0 else 0
    elif isinstance(raw, str):
        s = raw.strip().lower()
        if s in ("1", "true", "yes"):
            vis = 1
        elif s in ("0", "false", "no", ""):
            vis = 0
        else:
            try:
                vis = 1 if int(s) != 0 else 0
            except ValueError:
                state.log_note("Friend/setMedalIsVisible is_visible=%s 非法，"
                               "不落库" % (_safe_log_repr(raw),))
                return []
    else:
        state.log_note("Friend/setMedalIsVisible is_visible=%s 非法，不落库"
                       % (_safe_log_repr(raw),))
        return []
    _write_friend_profile({"medal_is_visible": "1" if vis else "0"},
                          "Friend/setMedalIsVisible is_visible=%d" % vis)
    return []


# ================================================================ M31 剩余端点收口
# 这六个端点客户端一直在调（requests.log 计数：Sangvis/gashaRecover 51、
# Vehicle/taskInfo 16、Vehicle/teamUp 1、Giftbox/checkOverTime 8、Index/rank 1、
# Gun/likeList 3），但 handlers.py 里从来没注册 → 全部落到未注册兜底
# `{"gfserver_unhandled": …}`。那是**诊断载荷**，客户端会当数据取键（Friend/mall
# 的 NRE 就是这么来的）。下面按「有反汇编证据的照证据、没有的铺多别名空壳」的口径
# 收口，语义都取「本地移植里没有这份数据」的合法答案。

@handler("Sangvis/gashaRecover")
def sangvis_gasha_recover(uid, req):
    """铁血捕获的「恢复」回包（实抓请求 {"common_only":1}，51 次）。

    没有抓包样本、也没定位到请求类（URL 字面量只出现在 RequestUrls::.cctor）→
    按同族的 `Sangvis/gasha`（有真实样本 schema：event_info/item_info/
    sangvis_gasha_list 三键）回同一份结构；语义 = 当前捕获状态（=「已恢复、
    内容不变」），比未注册兜底安全得多。"""
    return sangvis_gasha(uid, req)


@handler("Index/crashLog")
def index_crash_log(uid, req):
    """客户端崩溃上报（r25 实机 4 次落到未注册兜底）。

    客户端只上报 context，不依赖响应内容；回空对象 ack，避免
    `{"gfserver_unhandled": …}` 诊断载荷污染日志/触发客户端再处理。
    """
    return {}


@handler("Index/downloadSuccess")
def index_download_success(uid, req):
    """热更资源下载成功回执（r25 实机 2 次落到未注册兜底）。

    请求体是资源 hash（可能不是 JSON 对象）；客户端不读响应数据，回
    空对象 ack 即可。5069 的唯一条件是 609 首次成功。没有可复用的逐次下载号。
    """
    with state._lock:
        d = state.load()
        if _fi_int((d.get("achievement_progress") or {}).get("download_success")) <= 0:
            _achievement_tick(d, "download_success", uid=uid)
            state.save(d, "Index/downloadSuccess")
            return _achievement_reply({})
    return {}


@handler("Index/rank")
def index_rank(uid, req):
    """排行榜（实抓请求 {"type":1,"index":0,"length":20,"sub_type":"0","condition":0}）。

    键名来自 RankingListUIController::AnalysisRankData 的反汇编字面量
    （VA 0x3abacec 起，lit_slot --scan 实证）：`rank_list`（行数组，行内
    rank/num/score/duration/last_time/user_info/server_name/reload_ratio/trial）、
    `count`、`rank_count`、`ranking_onlist_number`、`refresh_time`、`user_info`。
    本地移植没有别人的成绩 → 空榜合法；`user_info` 给自己的零成绩行，免得 UI 取键
    空引用（照 Friend/* 那次的教训）。"""
    d = l1()
    fi = d.get("user_friend_info", {}) or {}
    ui = d.get("user_info", {}) or {}
    me = {"user_id": str(ui.get("user_id") or fi.get("f_userid") or uid or ""),
          "name": fi.get("name", ""), "lv": fi.get("lv", "1"),
          "rank": 0, "score": 0, "num": 0, "last_time": 0}
    return {"rank_list": [], "count": 0, "rank_count": 0,
            "ranking_onlist_number": 0,
            "refresh_time": int(state.now()) + 7 * 86400,
            "user_info": me, "rank_info": me, **zlsr_event.rank(d, req)}


@handler("Gun/likeList")
def gun_like_list(uid, req):
    """人形「喜好」表（实抓请求 = 一个版本 hash 字面量，3 次）。

    反汇编 RequestGunLikeList::SuccessJsonHandleData（meta 95304）：整段只在
    `json.Contains("rank")` 成立时才做后续解析；不成立就整段跳过。字符面量里
    另有 Available/user_like/gun_like/gun_tag_like，但它们出现在**无条件**的
    「拼字符串」块里（il2cpp_string_new + Concat → 写静态字段），不是响应键。
    本地移植没有玩家喜好数据 → 回空对象（= 版本一致、不刷新），与未注册兜底在客户端
    侧等价，但不再回诊断载荷；真要做需要先把 rank 那支的 schema 逆向出来。"""
    return {}


@handler("Gun/like")
def gun_like(uid, req):
    """人形点赞（实抓 {"gun_id":9,"like":true}，图鉴→人形详情页底部 👍 按钮）。

    客户端 `RequestLikeGun::SuccessHandleData`(VA 0x2e9ec18) 反汇编：
      · 先 `ConnectionController::CheckONE(www.text)`，不通过就整段 return
        ——界面不刷新，且这条失败会走通用错误弹窗（用户看到的现象）；
      · 通过后只用**请求对象自身**的 gun_id/like 走本地逻辑（GunLikeLog
        打点 + 列表刷新），**响应不承载任何数据**。
    所以口径与 Gun/exchangeTeam 相同：明文 AuthCode 载荷 `[]`
    （gfserver.py PLAIN_ACK_ROUTES 里也必须有 "Gun/like"，否则会被包成
    '#'+gzip 信封，解出来不是 "[]"）。
    点赞状态由客户端本地即时切换；本地移植不做榜单，Gun/likeList 仍回空对象。
    """
    # 任务进度：5188 identity=16「点赞5个其他玩家的宿舍」（type=like）的官方
    # 文案是**其他玩家宿舍**，对应 Friend/praise（social.py::_friend_claim 的
    # praise 成功分支），不是图鉴人形详情页的 Gun/like 👍。响应形状不变，仍回明文 []。
    return []


@handler("Vehicle/taskInfo")
def vehicle_task_info(uid, req):
    """机甲（载具）解锁任务信息（实抓请求 `{}`，body=2B，mission_bodies.log:12232
    @10:39:00 起多次）。

    契约「批次2-9附」定案：客户端**只读一个键** `vehicle_unlock_task_info`
    （keyscan 96010 / RequestVehicleUnlockTask::SuccessJsonHandleData
    VA 0x237a5c8：0x237a670 get_Item('vehicle_unlock_task_info') → 0x237a6f0
    get_Count() → 0x237a704 get_Keys()），因此它必须是 **JSON 对象**
    （get_Keys 只对 Object 成立），对象内每个 value 还必须是 **String**
    （0x237a8b8 get_String → Contains('-') → 按 ','/'-' 拆两个 int → Dictionary.Add）。

    旧实现只回了 task_list/vehicle_task_list/list/task_info/info/vehicle_task
    六个别名键、**没有 vehicle_unlock_task_info** → 客户端
    `json["vehicle_unlock_task_info"]` 拿到未初始化 JsonData，对它调 .Count
    抛 `InvalidOperationException: The JsonData instance has to be initialized
    first`（crashlog:3420-3435 实证）。修法就是补这个键，回**空对象**即可：
    get_Count() 得 0 → 0x237a6f4 `cmp w0,#1 / b.lt` 直接跳过整个键循环，且空
    字典在 Count 判定之前已写进单例（0x237a6e0 `str x19,[x21,#0x138]`）。
    语义 = 「本服没有载具解锁任务进度」；对象的键值语义未证实（见本批 blocked），
    故不编数据，只给合法空对象。旧的别名键保留无害（客户端不读的键会被忽略）。
    """
    return {"vehicle_unlock_task_info": {},
            "task_list": [], "vehicle_task_list": [], "list": [],
            "task_info": {}, "info": {}, "vehicle_task": {}}


@handler("Vehicle/teamUp")
def vehicle_team_up(uid, req):
    """机甲编队组装（写端点。实抓请求含 vehicle_id/component_list/
    common_component_list，1 次）。

    没有样本 → **不落账**（瞎写 vehicle 数据会把机甲页搞坏），只回空编队表
    （多别名），语义 =「本次没有产出新的编队数据」。真要做需要先把 9270
    VehicleTeam 的字段口径逆向出来。"""
    return {"vehicle_team_list": [], "team_list": [], "list": [],
            "vehicle_teams": {}, "team_info": {}}


# ================================================================ 预设与纪录（2026-10-24，实抓+反汇编定案）
# 编成页「纪录」族 6 个端点。实抓（requests.log:165817/165876/165885，
# mission_bodies.log:18844 起）+ 运行时反汇编（tools/keyscan.py，PID 14449）：
#   · Gun/presetToTeam ← RequestApplyTeamRecord::Request（meta 94873 /
#     VA 0x27d7910）：读 team_id/preset_no/guns{gun_with_user_id,position}，
#     与实抓体逐字段一致 ⇒ Request 方法读的 JsonData 就是 POST 体；
#   · Sangvis/presetToTeam ← RequestGunApplySangvisTeamRecord::Request
#     （94876 / 0x2e97d0c）：读 team_id + team_set{sangvis_with_user_id,
#     position}，**无 preset_no** ⇒ 请求体与 Sangvis/teamSangvis 同形；
#   · Equip/preset ← CommonEquipmentRecord::RequestSaveEquipRecord::Request
#     （56300 / 0x2be688c）：读 gun_with_user_id/preset_no/equips{equip1..3}，
#     值是装备实例 id（int，0=空槽），与实抓体一致；
#   · Equip/presetList ← RequestGunEquipPresetInfo（95760/95761，
#     Request 0x2e98c4c / SuccessJsonHandleData 0x2e98df8）：响应每行读
#     gun_with_user_id / preset_no / equip1..3（'equip' 字面量 + 序号拼键），
#     ask 定案：equipN 是 "<实例id>-<equip_id>" 串、按 '-' Split 后
#     Int64/Int32.Parse，三键必须齐全可解析。
# 响应口径（实机实证族例 Gun/teamGun / Sangvis/teamSangvis / Equip/gunEquip）：
#   preset/presetToTeam 四个保存型端点 = **明文 ack []**（已登记
#   gfserver.PLAIN_ACK_ROUTES）；presetList 是唯一要回**JSON 数组**的
#   （不进 PLAIN_ACK_ROUTES）。crashlog.txt:12133 实证 presetList 未注册时
#   客户端报 "Instance of JsonData is not a dictionary"（把兜底对象当数组读）。
# L1 落点：
#   · gun_preset_info（官方键，samples.json Index/index 实证）：行
#     {user_id, preset_no, gun:{槽:"7段'-'串"}}。现存 3 行 user_id=2184747
#     是样本账号残留（本服 L1 user_info.id=9900001），保存时按 preset_no
#     整体覆盖（不分会是谁的旧行），统一写当前 uid 规范化；
#   · sangvis_preset_info（新键，官方 L1/客户端字面量表都没有铁血预设键，
#     客户端也没有解析它的代码——纯本地移植留档）；行形同 gun_preset_info，
#     预设 dict 键名按请求原样（sangvis/team_set/guns 兼容）；
#   · equip_preset_info（新键）：行 {user_id, gun_with_user_id, preset_no,
#     equips:{equip1,equip2,equip3}}（存装备实例 id，0=空槽）；
#     presetList 响应用 equip_with_user_info[id].equip_id 拼 "<id>-<equip_id>"。


def _preset_uid(d, uid):
    """当前玩家 uid：以 L1 user_info.id 为准（dispatch 的 form uid 兜底）。"""
    return str(state.ui(d).get("id") or uid or "")


def _preset_slot_key(slot):
    """预设槽键归一：gun1..gun5 / 1..5 → '1'..'5'；其它回 None。

    客户端保存 Gun/preset 时发 gun1..gun5；Index/index 重登后按数字键
    "1".."5" 解析（官方 L1 样本也是数字键）。保存/登录修正统一走这里。
    """
    s = str(slot).strip()
    if s.lower().startswith("gun"):
        s = s[3:]
    try:
        n = int(s)
    except (TypeError, ValueError):
        return None
    return str(n) if 1 <= n <= 5 else None


def _gun_preset_rows_need_fix(d):
    """gun_preset_info 里是否仍有 gunN 键/非字符串值（不做修改）。"""
    for row in d.get("gun_preset_info") or []:
        if not isinstance(row, dict):
            continue
        guns = row.get("gun")
        if not isinstance(guns, dict):
            continue
        for slot, val in guns.items():
            key = _preset_slot_key(slot)
            if key is None or key != str(slot) or not isinstance(val, str):
                return True
    return False


def _normalize_gun_preset_rows(d):
    """把 gun_preset_info 的槽键归一为数字键，返回改动行数。"""
    changed = 0
    for row in d.get("gun_preset_info") or []:
        if not isinstance(row, dict):
            continue
        guns = row.get("gun")
        if not isinstance(guns, dict):
            continue
        new = {}
        for slot, val in guns.items():
            key = _preset_slot_key(slot)
            if key is None:
                continue
            new[key] = val if isinstance(val, str) else str(val)
        if new != guns:
            row["gun"] = new
            changed += 1
    return changed


def settle_gun_presets_now():
    """登录路径的一次性修正：旧 gunN 键行归一为数字键（无需改就不写盘）。"""
    if not _gun_preset_rows_need_fix(l1()):
        return 0
    return state.mutate(
        _normalize_gun_preset_rows,
        "settleGunPresets: gun_preset_info 槽键 gunN→数字归一")


@handler("Gun/preset")
def gun_preset(uid, req):
    """保存人形编队预设（编成→纪录→保存，RequestSaveGunRecord）。

    请求（ask 定案，客户端已拼好 7 段 '-' 串）：{"preset_no":N,"guns":{...}}；
    'gun'/'team_set' 键名兼容（反汇编 RequestSaveGunRecord meta 55365 读
    'preset_no'+'guns'，另见 'gun' 字面量；一律收下）。响应明文 ack []。
    """
    try:
        preset_no = str(int(req.get("preset_no") or 0))
    except (TypeError, ValueError):
        preset_no = "0"
    slots = req.get("guns")
    if not isinstance(slots, dict):
        slots = req.get("gun")
    if not isinstance(slots, dict):
        slots = {}
    gun = {}
    for slot, val in slots.items():
        if isinstance(val, dict):
            continue                      # 形状不对的槽不落库（防脏数据）
        key = _preset_slot_key(slot)
        if key is None:
            continue                      # 只收 1..5 槽；gun1..gun5 归数字键
        gun[key] = str(val)

    def apply(d):
        rows = d.get("gun_preset_info")
        if not isinstance(rows, list):
            rows = d["gun_preset_info"] = []
        me = _preset_uid(d, uid)
        rows[:] = [r for r in rows
                   if str(r.get("preset_no") or "") != preset_no]
        rows.append({"user_id": me, "preset_no": preset_no, "gun": gun})
        return len(gun)

    n = state.mutate(apply, "Gun/preset no=%s slots=%d" % (preset_no, len(gun)))
    state.log_note("Gun/preset no=%s 落库 %d 槽（含同号旧行清除，uid 归一）"
                   % (preset_no, n))
    return []


@handler("Gun/presetToTeam")
def gun_preset_to_team(uid, req):
    """运用人形预设到梯队（编成→纪录→运用，RequestApplyTeamRecord）。

    实抓（requests.log:165817）：
      {"team_id":3,"preset_no":2,"guns":{"1":{"gun_with_user_id":0,"position":0},
       "2":{"gun_with_user_id":207741315,"position":14},…}}
    除明文 ack 外把 guns 落到 gun_with_user_info（team_id/location/position），
    跨重登生效——与 Gun/teamGun 同为「整表提交」：新表成员写入；
    原在本队但不在新表的枪 team_id/location 归 0（position 保留）。
    """
    try:
        team_id = int(req.get("team_id") or 0)
    except (TypeError, ValueError):
        team_id = 0
    slots = req.get("guns")
    if not isinstance(slots, dict):
        slots = req.get("team_set")
    if not isinstance(slots, dict):
        slots = {}
    want = {}
    for slot, val in slots.items():
        if not isinstance(val, dict):
            continue
        try:
            gid = int(val.get("gun_with_user_id") or 0)
            slot = int(slot)
            pos = int(val.get("position") or 0)
        except (TypeError, ValueError):
            continue
        if gid and 1 <= slot <= 5:
            want[str(gid)] = (slot, pos)

    def apply(d):
        moved = 0
        for g in d.get("gun_with_user_info") or []:
            gid = str(g.get("id"))
            if gid in want:
                slot, pos = want[gid]
                g["team_id"] = str(team_id)
                g["location"] = str(slot)
                if pos:
                    g["position"] = str(pos)
                moved += 1
            elif str(g.get("team_id") or 0) == str(team_id):
                g["team_id"] = "0"
                g["location"] = "0"
                moved += 1
        return moved

    n = state.mutate(apply, "Gun/presetToTeam team=%s no=%s members=%d"
                     % (team_id, req.get("preset_no"), len(want)))
    if want:
        state.log_note("Gun/presetToTeam team=%s 落队 %d 人（in=%s 清=%d）"
                       % (team_id, n, sorted(want), n - len(want)))
    return []


@handler("Sangvis/preset")
def sangvis_preset(uid, req):
    """保存铁血编队预设（RequestSaveSangvisRecord）。

    反汇编（meta 55367 / 0x2dd554c）：读 'preset_no'+'team_set'，'-' 拼
    7 段、空槽默认 '0-0-0-0-0-0-0'，另有 'sangvis' 字面量 ⇒ 请求预设 dict
    可能叫 sangvis/team_set/guns，一律收下按原样落库。L1 无铁血预设键
    （官方 L1/客户端字面量表均无），新键 sangvis_preset_info 留档。
    响应明文 ack []。
    """
    try:
        preset_no = str(int(req.get("preset_no") or 0))
    except (TypeError, ValueError):
        preset_no = "0"
    slots = None
    for key in ("sangvis", "team_set", "guns", "gun"):
        if isinstance(req.get(key), dict):
            slots = req[key]
            break
    if slots is None:
        slots = {}
    sangvis = {}
    for slot, val in slots.items():
        if isinstance(val, dict):
            sangvis[str(slot)] = {
                "sangvis_with_user_id":
                    str(val.get("sangvis_with_user_id")
                        or val.get("gun_with_user_id") or 0),
                "position": str(val.get("position") or 0)}
        else:
            sangvis[str(slot)] = str(val)

    def apply(d):
        rows = d.get("sangvis_preset_info")
        if not isinstance(rows, list):
            rows = d["sangvis_preset_info"] = []
        me = _preset_uid(d, uid)
        rows[:] = [r for r in rows
                   if str(r.get("preset_no") or "") != preset_no]
        rows.append({"user_id": me, "preset_no": preset_no,
                     "sangvis": sangvis})
        return len(sangvis)

    n = state.mutate(apply,
                     "Sangvis/preset no=%s slots=%d" % (preset_no, len(sangvis)))
    state.log_note("Sangvis/preset no=%s 落库 %d 槽" % (preset_no, n))
    return []


@handler("Sangvis/presetToTeam")
def sangvis_preset_to_team(uid, req):
    """运用铁血预设到梯队（RequestGunApplySangvisTeamRecord）。

    反汇编（meta 94876 / 0x2e97d0c）：请求体 = team_id + team_set
    {槽:{sangvis_with_user_id,position}}（无 preset_no），与
    Sangvis/teamSangvis 同形 ⇒ 同口径整表替换 sangvis_team_with_user_info
    行的 info（铁血人形无独立 team_id 字段，队伍归属只在这张表）。
    响应明文 ack []。
    """
    tid = str(req.get("team_id") or "")
    slots = req.get("team_set")
    if not isinstance(slots, dict):
        slots = req.get("guns")
    if not isinstance(slots, dict):
        slots = {}
    info = {}
    for slot, val in slots.items():
        val = val if isinstance(val, dict) else {}
        info[str(slot)] = {
            "sangvis_with_user_id":
                str(val.get("sangvis_with_user_id")
                    or val.get("gun_with_user_id") or "0"),
            "position": str(val.get("position") or "0")}

    def apply(d):
        if not tid or not info:
            return 0
        for row in d.get("sangvis_team_with_user_info") or []:
            if str(row.get("team_id") or "") != tid:
                continue
            row["info"] = info
            return 1
        return 0

    n = state.mutate(apply, "Sangvis/presetToTeam team=%s slots=%d"
                     % (tid, len(info)))
    if n:
        state.log_note("Sangvis/presetToTeam team=%s -> 已落 L1（%d 槽）"
                       % (tid, len(info)))
    else:
        state.log_note("Sangvis/presetToTeam team=%s 无匹配行（未落库）" % tid)
    return []


# ------------------------------------------------------------------ 路由覆盖补齐
#
# 2026-11-19 用 tools/route_audit.py 做四方差集（静态表 511 条 × PC 抓包 ×
# 设备请求日志 × @handler 注册表），查出「客户端真打过、服务端没有」的端点。
# 这一段集中放在文件末尾而不是插回各模块段：同一时间有工作流在改本文件中
# 上部（格纳库/制造/任务），末尾追加能避免编辑冲突；后续整理再按模块搬迁。
#
# 响应信封的判定依据是客户端回调方法名（运行时 dump 反汇编实证的规律）：
#   SuccessHandleData       → WWW::get_text → CheckONE，必须**明文** `[]`/'1'
#   SuccessJsonHandleData   → 走 #+gzip 加密 JSON 信封
# 判错必弹「程序运行错误」。


@handler("Mission/quickFixGun")
def mission_quick_fix_gun(uid, req):
    """战役内快速修复。

    客户端 RequestFixGun::SuccessHandleData（midx 109626）= get_text → CheckONE，
    **明文 ack**，与 Gun/fixGuns 同族（见 handlers.py 的 fixGuns 长注释）。
    请求体未实抓：按三种可能形态取 id（gun_with_user_id / gun_id / gun_ids /
    fix_guns），统一折算成 fixGuns 的 {if_quick:1, fix_guns:{id:1}} 复用同一
    套落账——立即满血 + 扣 1 张快速修复契约，避免两处口径漂移。
    """
    ids = []
    for key in ("gun_with_user_id", "gun_id", "gun_ids"):
        v = req.get(key)
        if isinstance(v, list):
            ids.extend(str(x) for x in v)
        elif v not in (None, ""):
            ids.append(str(v))
    fg = req.get("fix_guns")
    if isinstance(fg, dict):
        ids.extend(str(k) for k in fg)
    elif isinstance(fg, list):
        ids.extend(str(x) for x in fg)
    ids = [x for x in ids if x and x != "0"]
    if not ids:
        state.log_note("Mission/quickFixGun 无 gun id（req=%r）" % (req,))
        return []
    return gun_fix_guns(uid, {"if_quick": 1,
                              "fix_guns": {x: 1 for x in ids}})


@handler("Explore/career")
def explore_career(uid, req):
    """506 AutoFormation/OnClickEcho 分别提交 career_id=1/2，一次性回执。"""
    kind = _fi_int(req.get("career_id"))
    if kind not in (1, 2):
        return []

    def apply(d):
        key = "explore_auto_team" if kind == 1 else "explore_replay"
        if (d.get("_career_quests", {}).get("events") or {}).get(key):
            return
        if kind == 1:
            if not any(_fi_int(g.get("id")) > 0 for g in _rows_of(d, "gun_with_user_info")):
                return
        else:
            ex = d.get("explore_info") or {}
            if not any(0 < _fi_int(a.get("affair_time")) <= state.now()
                       for r in _rows_of(ex, "list") for a in _rows_of(r, "affairs")):
                return
        _rb_tick(d, key)
    state.mutate(apply, "Explore/career")
    return []


@handler("Index/setFunctionControl")
def index_set_function_control(uid, req):
    """506 空请求，按铜章累计已开放的功能表 id。不能采信客户端提供的开关。"""
    if not isinstance(req, dict):
        return _develop_reject("解锁请求无效。")
    rules = {row["function_name"]: row for row in stc("function_control_info")
             if isinstance(row, dict) and row.get("function_name") in ("spDevelop", "fairy")}
    if len(rules) != 2 or any(_fi_int(r.get("id")) <= 0 or _fi_int(r.get("need_copper_medal")) <= 0
                              for r in rules.values()):
        return _develop_reject("功能开放配置缺失。")

    def apply(d):
        missions = {str(r["mission_id"]): r for r in _rows_of(d, "mission_with_user_info")
                    if _fi_int(r.get("mission_id")) > 0 and _fi_int(r.get("is_open", 1)) == 1
                    and not _fi_int(r.get("is_close"))}
        medals = sum(_fi_int(r.get("medal1")) > 0 for r in missions.values())
        level = _fi_int(state.ui(d).get("level"))
        rec = d.setdefault("user_record", {})
        if not isinstance(rec, dict):
            raise _NoAction(_develop_reject("功能记录无效。"))
        unlocked = {int(v) for v in str(rec.get("function_unlock") or "").split(",")
                    if len(v) <= 10 and v.isascii() and v.isdigit() and 0 < int(v) <= 2147483647}
        for rule in rules.values():
            pre = str(rule.get("pre_mission") or "0")
            if (_fi_int(rule.get("turn_on")) == 1 and level >= _fi_int(rule.get("need_level"))
                    and (pre == "0" or pre in missions)
                    and 0 < int(rule["need_copper_medal"]) <= medals):
                unlocked.add(int(rule["id"]))
        value = ",".join(map(str, sorted(unlocked)))
        result = {"function_unlock": value}
        if rec.get("function_unlock") == value:
            raise _NoAction(result)
        rec["function_unlock"] = value
        return result

    return _commit_action(apply, "Index/setFunctionControl")


@handler("Manual/view")
def manual_view(uid, req):
    """506 DelayCountView 只报 manual_id，已读由 Manual/Read 独立上报。"""
    return []


@handler("Manual/Read")
def manual_read(uid, req):
    """506 RequestUnionSetManualRead(string type, int readId)，走 JSON 回调。"""
    from .quest import _MANUAL_TABLES, _manual_ids

    kind, value = req.get("type"), req.get("read_id")
    if not isinstance(kind, str) or kind not in _MANUAL_TABLES or type(value) not in (str, int):
        return []
    ident = str(value)
    with state._lock:
        d = state.load()
        book = d.setdefault("_manual_read", {})
        if not isinstance(book, dict):
            return []
        valid, seen = _manual_ids(book, kind)
        if ident in valid and ident not in seen:
            book[kind] = sorted(seen | {ident}, key=int)
            state.save(d, "Manual/Read %s %s" % (kind, ident))
    return []


@handler("Equip/retire")
def equip_retire(uid, req):
    """506 两个分解入口都按整批 CheckONE。保护件或缺表时不能确认部分成功。"""
    raw = req
    if isinstance(req, dict):
        if "equips" in req:
            raw = req["equips"]
        else:
            raw = req.get("equip_ids", req.get("equip_with_user_id"))
            if isinstance(raw, dict):
                raw = list(raw)
            elif not isinstance(raw, list):
                raw = [raw]
    keys = _instance_keys(raw, "equip_with_user_id")
    error = _develop_reject("装备不存在、已锁定或正在使用，请重新选择。")
    if not keys:
        return error

    def apply(d):
        equips = d.get("equip_with_user_info")
        if not isinstance(equips, dict):
            raise _NoAction(error)
        retired = d.setdefault("_factory_retired", {})
        batch = sorted(keys)
        if retired.get("last_equip") == batch and not any(k in equips for k in keys):
            raise _NoAction([])
        worn = _worn_equip_ids(d)
        refund = dict.fromkeys(("mp", "ammo", "mre", "part"), 0)
        for key in keys:
            row = equips.get(key)
            if (not isinstance(row, dict) or str(row.get("id", key)) != key
                    or _equip_protected(key, row, worn)):
                raise _NoAction(error)
            src = _equip_5038_row(row.get("equip_id"))
            if not src or len(src) < 32:
                raise _NoAction(_develop_reject("缺少装备分解配置。"))
            for name, value in zip(refund, src[28:32]):
                if type(value) is not int or value < 0:
                    raise _NoAction(_develop_reject("装备分解配置无效。"))
                refund[name] += value
        for key in keys:
            del equips[key]
        # 防止删掉最大号后新产物复用该号，被迟到的重发再次分解。
        retired["equip"] = max(retired.get("equip", 0), max(map(int, keys)))
        retired["last_equip"] = batch
        state.add_wallet(d, **refund)
        _quest_tick(d, "recycle", n=len(keys))
        return []

    return _commit_action(apply, "Equip/retire n=%d" % len(keys))


@handler("Fetter/index")
def fetter_index(uid, req):
    """羁绊首页。客户端 RequestFetterBaseInfo::SuccessJsonHandleData
    （midx 109600，meta 95703）解析响应；keyscan/lit_slot 在该方法里扫不到
    任何 adrp+ldr 键名字面量（2026-11-19），说明它按包含式取键或只走
    同族数据。直接复用 Fetter/orgInfo 的六键返回：多回 org_* 三个键对首页
    无害（客户端 Contains 缺省跳过），少回会被 get_Item 拿到 null。"""
    return fetter_org_info(uid, req)


def _fetter_finish(d, prize_id, note):
    # 506 从 prize.id 查 listPrize，再将同一包交给 GetPackage。
    # 已读/已领只更新了本次 load 的私有对象，缺奖包或发放失败均不提交。
    result = {"status": 1}
    if prize_id:
        pkg = _prize_for_grant(prize_id)
        if not pkg:
            return {"status": 0}
        _grant_prize_assets(d, pkg)
        pkg["id"] = prize_id
        result["prize"] = pkg
    state.save(d, note)
    return result


def _fetter_read_ids(d):
    return {_fetter_id(row.get("fetter_story_id"))
            for row in _rows_of(d, "fetter_story_with_user")}


def _fetter_total(d, gid):
    return next((r for r in _rows_of(d, "fetter_with_user")
                 if _fetter_id(r.get("fetter_id")) == gid), None)


@handler("Fetter/milestone")
def fetter_milestone(uid, req):
    """506 OnReceiveBtnClicked 发 1 起始档号，要求点数达标且该档故事全部已读。"""
    if not isinstance(req, dict):
        return {"status": 0}
    gid = _fetter_id(req.get("fetter_id"))
    tier = _fetter_id(req.get("milestone"))
    tiers = _fetter_groups().get(gid, [])
    if not 1 <= tier <= len(tiers):
        return {"status": 0}
    points, prize_id = tiers[tier - 1]
    required = {r[0] for r in _stc_zip_rows(5111) if r[1] == gid and r[3] == tier}
    with state._lock:
        d = state.load()
        row = _fetter_total(d, gid)
        if (not row or _fetter_id(row.get("milestone")) < points
                or not required or not required <= _fetter_read_ids(d)):
            return {"status": 0}
        flags = str(row.get("milestone_reward", "")).split(",")
        if len(flags) != len(tiers) or set(flags) - {"0", "1"} or flags[tier - 1] == "1":
            return {"status": 0}
        flags[tier - 1] = "1"
        row["milestone_reward"] = ",".join(flags)
        return _fetter_finish(d, prize_id, "Fetter/milestone group=%d tier=%d" % (gid, tier))


@handler("Fetter/readStory")
def fetter_read_story(uid, req):
    """5111 先校验全部角色和累计点数。复读省略 prize，不追补历史档。"""
    if not isinstance(req, dict):
        return {"status": 0}
    sid = _fetter_id(req.get("fetter_story_id", req.get("story_id")))
    stories = _stc_zip_rows(5111)
    story = next((r for r in stories if r[0] == sid), None)
    if not story:
        return {"status": 0}
    _, gid, actors, tier, prize_id, _, _ = story
    tiers = _fetter_groups().get(gid)
    if not tiers or not 0 <= tier <= len(tiers) + 1:
        return {"status": 0}
    with state._lock:
        d = state.load()
        rows = d.setdefault("fetter_story_with_user", [])
        if not isinstance(rows, list) or any(not isinstance(r, dict) for r in rows):
            return {"status": 0}
        collected = _fetter_collected(d)
        if actors and any(not a.startswith("g:") or _fetter_id(a[2:]) not in collected
                          for a in actors.split(";")):
            return {"status": 0}
        read = _fetter_read_ids(d)
        if tier:
            row = _fetter_total(d, gid)
            points = tiers[min(tier, len(tiers)) - 1][0]
            if not row or _fetter_id(row.get("milestone")) < points:
                return {"status": 0}
            # 506 第六档（111）沿用第五档点数，另要求同组所有低档剧情已读。
            if tier > len(tiers) and any(r[0] not in read for r in stories
                                         if r[1] == gid and r[3] < tier):
                return {"status": 0}
        if sid in read:
            return {"status": 1}
        uid_s = str(state.ui(d)["id"])
        sid = str(sid)
        best = 0
        for r in rows:
            try:
                best = max(best, int(r.get("id") or 0))
            except (TypeError, ValueError, AttributeError):
                continue
        rows.append({"id": str(best + 1), "user_id": uid_s,
                     "fetter_story_id": sid})
        return _fetter_finish(d, prize_id, "Fetter/readStory story=%s" % sid)


@handler("Gun/developLog")
def gun_develop_log(uid, req):
    """506 工厂面板读取根对象的 log_list。本地没有持久化的制造历史。"""
    return {"log_list": []}


@handler("Manual/counter")
def manual_counter(uid, req):
    """506 读取 manual_counter 中的 manual_id / like，不把已读当作点赞。"""
    return {"manual_counter": []}


@handler("Dorm/receive_favor")
def dorm_receive_favor(uid, req):
    """宿舍点击收好感（与 Dorm/receiveSangvisFavor 成对）。

    增量 = game_config favor_click = 2500（server/data/stc/game_config_info.json
    实测）；L1 gun_with_user_info 里 can_click 是当日可点次数（设备样本：
    328 把 = 0、33 把 = 1），收完置 0。封顶走 _favor_add 的
    favor_toplimit（誓约后 2000000，见该函数注释）。
    响应按宿舍族口径 {"status": 1}（Dorm/giftToGun 同形）；
    请求体未实抓，id 从 gun_with_user_id / gun_id / dorm_with_user_id 三处取。
    """
    key = str(req.get("gun_with_user_id") or req.get("gun_id")
              or req.get("dorm_with_user_id") or "")
    add = _game_config_int("favor_click", 2500)

    def apply(d):
        gun = _gun_row_by_id(d, key) if key else None
        if gun is None:
            return 0
        try:
            clicks = int(gun.get("can_click") or 0)
        except (TypeError, ValueError):
            clicks = 0
        if clicks <= 0:
            return 0
        _favor_add(gun, add * clicks)
        gun["can_click"] = "0"
        # 任务进度：5188 identity=20「收集5颗爱心」（type=heart_collect,
        # count=5），官方文案「收集5颗爱心」；按实际收取的 can_click 次数记，
        # clicks<=0 的失败早退与置 0 之后都不计入。
        _quest_tick(d, "heart_collect", n=clicks)
        return add * clicks

    got = state.mutate(apply, "Dorm/receive_favor gun=%s" % key)
    if got:
        state.log_note("Dorm/receive_favor gun=%s favor+%d" % (key, got))
    return {"status": 1 if got else 0}


def _equip_id_list(value):
    """请求里的装备实例 id 集合 → 去重后的字符串列表。

    Equip/changeLock 的请求体是 {"lock":[id…],"unlock":[id…]}（反汇编
    CommonEquipmentListController::RequestLockHandle meta 56098 /
    VA 0x2e7c454；与 Gun/changeLock 的 _gun_id_list 同构）。兼容字符串 /
    数字 id 与逗号串，避免单值调用漏改。
    """
    out = []
    if isinstance(value, (list, tuple)):
        for x in value:
            s = str(x).strip()
            if s and s not in out:
                out.append(s)
    elif value not in (None, ""):
        for tok in str(value).split(","):
            s = tok.strip()
            if s and s not in out:
                out.append(s)
    return out


@handler("Equip/changeLock")
def equip_change_lock(uid, req):
    """装备上锁/解锁；plain ack（RequestLockHandle CheckONE 0x2e7c454/0x2e7c51c）。

    PR5 批量严格口径：同一批 lock/unlock 全部目标必须存在且不冲突，任一
    未命中整单拒绝；重复请求无变化按明文 ack [] 幂等处理且不落盘。
    """
    return _change_locks(req, "equip_with_user_info",
                         legacy=("equip_with_user_id", "equip_id"))


@handler("Equip/produceDevelop")
def equip_produce_develop(uid, req):
    """仅兼容旧单造参数。506 定向批量的 build_slots 不能被当作单造槽 1。"""
    return start_equip_develop(uid, req)


def _quest_claim_run(uid, req, kind, claim_all=False):
    """领取 daily / weekly 一类任务。

    返回 ``(本次新领的 id 列表, 合并后的 Package, 本周期已领过的 id 列表)``。
    第三个值给响应侧用：客户端只认 ``weekly_accumulation`` 键作为「领取成功」
    信号（见 index_accomplish_daily_quest 的注释），重复请求虽然幂等不发奖，
    也必须带上该键，否则界面永远停在「可领取」。领奖成功时还会按本次实发
    10605 增量更新 quest_progress.weekly_accum（B2.3，见 _weekly_accum_apply_claim）。

    校验（表行 count 达标 + 本周期未领）与发奖都在 state.mutate 内完成：
    账本读写同一把锁，双击/并发第二次请求只会拿到空包。领奖账本写入 L1
    （_quest_claim_ledger）随 state.save 与奖励同一次原子替换落盘；旧
    data/quest_claim_ledger.json 只作迁移读取与提交后的兼容镜像，主档写失败
    不会把任务提前记为已领。
    达标口径与客户端 get_IsAccomplished 一致（current_count >= condition，
    见 _quest_done_ids）；每日只认当天抽中的那几条（池里其它任务不在列表
    上，客户端不会去领）。

    claim_all=True 时领取该类**全部**已达标且未领的任务（accomplishAllQuests
    用，它的请求体是空的）；否则只领请求里点名的那些——解析不出 id 就什么
    都不发，不把「请求畸形」当成「全领」。
    """
    table_id = 5188 if kind == "daily" else 5189
    if kind == "daily":
        # 客户端真实请求键是 daily_quest_id；其余是抓包变体/兼容别名。
        keys = ("daily_quest_id", "quest_ids", "daily_ids", "id")
    else:
        keys = ("weekly_quest_id", "quest_ids", "weekly_ids", "id")
    ids = _quest_claim_ids(req, *keys)
    # 当天抽签记录在 state 锁外取：_daily_state_get 会拿 _DAILY_LOCK，
    # 而 index_refresh_daily_quest 是 _DAILY_LOCK → state._lock 的顺序，
    # 这里反过来嵌套会死锁。
    rec = _daily_state_get(uid) if kind == "daily" else None
    only_ids = ([_career_int(x) for x in (rec.get("list") or [])]
                if rec is not None else None)
    # 静态表在锁外读（_stc_zip_rows 有自己的 mtime 缓存），apply 里只做
    # 账本判定与发奖，缩短持 state 锁的时间。
    rows = {_career_int(r.get("identity")): r
            for r in _stc_zip_rows(table_id) if isinstance(r, dict)}
    from .quest import (_quest_ledger_load_for, _quest_ledger_mirror,
                        _quest_ledger_store)
    staged = []

    def apply(_d):
        # now 在锁内取：跨日/跨周边界正好落在请求里时，账本周期判定与
        # 进度读侧必须用同一个时刻。
        now = state.now()
        # B1.1/B2.1：先对齐 quest_progress 周期（跨周会把 weekly_accum 归 0
        # 并清 item 10605）；记录发奖前 10605 计数，循环后用实际增量算 gained。
        _quest_ensure_period(_d, now)
        before_item = _weekly_accum_item_num(_d)
        ledger = _quest_ledger_load_for(_d)
        pruned = _quest_ledger_prune(ledger, now)
        bucket = ledger["claimed"][kind]
        daily_prog, weekly_prog = _quest_progress_view(_d, now)
        prog = daily_prog if kind == "daily" else weekly_prog
        if kind == "weekly":
            # weekly_complete 是派生键（已达标条数），进度账本里没有它，
            # 但 Index/Quest 下发的 progress 里有（_quest_progress_out 现算）。
            # 领 8318（5189 identity 11，count=4）必须按客户端看到的那份值判，
            # 所以这里补进 prog；本函数**不**跳过该行（列表展示时才排除它，
            # 见 _weekly_block 的 skip_type）。
            prog = dict(prog)
            prog["weekly_complete"] = _quest_complete_count(
                5189, weekly_prog, skip_type="weekly_complete")
        done = set(_quest_done_ids(table_id, prog, only_ids=only_ids))
        total = _package()
        made = []
        already = []
        for qid in (sorted(done) if claim_all else ids):
            if qid in made or qid not in done:
                continue
            if str(qid) in bucket:          # 本周期已领 → 幂等跳过
                already.append(qid)
                continue
            row = rows.get(qid)
            if not row:
                continue
            # 直接入库：_grant_package 会把 furniture/equips 回写成客户端
            # 要的对象数组形态，返回值可以直接塞进响应 Quest。
            pkg = _grant_package(_d, _quest_row_package(row))
            _merge_package(total, pkg)
            made.append(qid)
            bucket[str(qid)] = {"time": int(now)}
        if made:
            # B2.3：本周活跃度 +本次实发 10605 增量（每日 8308=10605-5，
            # 每周 8309=10605-40）。必须在账本写入 L1 **之前**调用：
            # 首次部署没有 weekly_accum 键时，_weekly_accum_value 会按账本
            # 回推基线，若账本已先写入本次新领条目，基线会把本次再算一遍。
            gained = max(0, _weekly_accum_item_num(_d) - before_item)
            _weekly_accum_apply_claim(_d, now, gained)
        if made or pruned:
            # 账本与奖励同在一次 state.save 原子替换内落盘；独立文件只在
            # 提交成功后镜像，绝不早于主档写入。
            _quest_ledger_store(_d, ledger)
            staged.append(True)
        return made, total, already

    try:
        result = state.mutate(
            apply, "Index/accomplish%sQuest 领奖 ids=%d%s"
            % (kind.capitalize(), len(ids), " all" if claim_all else ""))
    except state.CommittedAuditError:
        if staged:
            _quest_ledger_mirror()
        raise
    if staged:
        _quest_ledger_mirror()
    return result


def _quest_claim_block(uid, kind, as_array=False):
    """领奖响应里的任务块：默认与 Index/Quest 同形（accomplish_quest_list
    是逗号串），as_array=True 时改成 **int 数组**（同一批 id）。

    同一个键在两条路径上形状不同（取证：Index/Quest 的
    DailyQuestOverallInfo::.ctor 对 accomplish_quest_list 做 get_String；
    accomplishAllQuests 的 daily/weekly 子对象走 UpdateAcomplishList，
    get_Count / get_Item(int) / get_Int 逐个 HashSet.Add），所以
    accomplishAllQuests 的两个子对象要发数组。

    数组内容直接取块里那份 CSV 拆出来的 id（即**本周期已领取全集**），
    不另算一份：HashSet.Add 幂等，发全集能让客户端集合与账本对齐，避免
    它只拿到增量而把更早领过的任务又显示成「可领取」。
    """
    d = state.load()
    day_end, week_end = _quest_period_ends(state.now())
    if kind == "daily":
        block = dict(_daily_block(d, _daily_state_get(uid), day_end))
    else:
        block = dict(_weekly_block(d, uid, week_end))
    if as_array:
        block["accomplish_quest_list"] = [
            _career_int(x) for x in
            str(block.get("accomplish_quest_list") or "").split(",")
            if _career_int(x) > 0]
    return block


@handler("Index/accomplishWeeklyQuest")
def index_accomplish_weekly_quest(uid, req):
    """每周任务领奖（RequestCompleteWeeklyQuests，symmap 23726/23727）。

    请求：Request（VA 0x27ec198）与 Daily 同一模板，只写一个属性
    {"weekly_quest_id": <int>}（0x27ec248 WritePropertyName，键字面量槽
    0x7a093a8；0x27ec26c JsonWriter::Write(int) 取 this+0x38）。这里宽解析
    （quest_ids / weekly_ids / 裸数组 / 逗号串，见 _quest_claim_ids）。

    响应：SuccessJsonHandleData（VA 0x27ec398）三个键都有 JsonData::Contains
    保护，全部可选：weekly_accumulation / battlepass_pt_item / mail_list。

    **weekly_accumulation 不是可选的**：它是客户端唯一的「领取成功」信号。
    反汇编 0x027ec434 取该键字面量槽 → 0x027ec444 Contains → 0x027ec448
    tbz 跳过；键存在才一路走到 0x027ec540 的
    WeeklyQuestOverallInfo::AddCompppleteQuest（0x34bf310），把
    weekly_quest_id 加进已领集合。缺这个键，UI 一直显示「可领取」，玩家会
    反复点（2026-11-20 实机：同一条 daily 被点 30 次、账本早已记账）。
    值取 int 新总数：_weekly_accum_value(state.load())（B2.4）。反汇编
    0x27ec434 之后客户端把响应值与本地 DailyWeeklyQuestData+0x3c 比较，
    只有变大才把差值写 request+0x3c（week_add_point）并触发
    ShowDailyWeekPointReward/界面刷新；以前恒发 0 导致差值 0 → 回调早退 →
    点了没反应（重进面板才变）。10605 是官方 weekly_accumulation 道具
    （5000 表），值 = 本周已领任务累计（每日 +5 / 每周 +40）。
    battlepass_pt_item 下发当期总值。奖励已直接入库，不发 mail_list。

    幂等：data/quest_claim_ledger.json 的 weekly 桶先查后发；账本只记
    daily/weekly，生涯仍走 data/career_claim_ledger.json（不搬、不双写）。
    """
    made, pkg, already = _quest_claim_run(uid, req, "weekly")
    if made:
        state.log_note("任务奖励直发 weekly quest_ids=%s" % (made,))
    resp = {"Quest": pkg,
            "weekly": _quest_claim_block(uid, "weekly"),
            "accomplish_quest_list": [int(x) for x in made]}
    if made or already:
        d = state.load()
        resp["weekly_accumulation"] = int(_weekly_accum_value(d))
        resp["battlepass_pt_item"] = _bp_pt_view(d)
    return resp


@handler("Index/accomplishDailyQuest")
def index_accomplish_daily_quest(uid, req):
    """每日任务领奖（RequestCompleteDailyQuests，symmap 23720/23721）。

    请求：Request（VA 0x27eb650）只写一个属性 {"daily_quest_id": <int>}
    （0x27eb700 WritePropertyName，键字面量槽 0x7a50d60；0x27eb724
    JsonWriter::Write(int) 取 this+0x38）。宽解析同 _quest_claim_ids。

    响应：SuccessJsonHandleData（VA 0x27eb850）三个键都有 Contains 保护：
    weekly_accumulation / battlepass_pt_item / mail_list。解析路径与 Weekly
    逐字相同，只有 VA 不同。

    **weekly_accumulation 必须发**：0x027eb8f8 取该键槽 → 0x027eb8fc
    Contains → 0x027eb900 tbz w0,#0 跳过整段；键存在才执行到
    0x027eb9c8..0x027eb9f8：
      DailyWeeklyQuestData::get_Instance → +0x10 的 DailyQuestOverallInfo
      → AddComppleteQuest(this+0x38 = daily_quest_id)（0x2ec0528）
    这是客户端把任务从「可领取」改成「已领取」的唯一路径。缺键时服务端
    已经发过奖、账本也记了，界面却毫无变化，玩家只能反复点（2026-11-20
    实机：daily 19 被点 30 次，每次 200 / 849B）。
    值取 int 新总数：int(_weekly_accum_value(state.load()))（B2.4，与 Weekly
    同口径）。客户端拿它与本地 +0x3c 比较，变大才把差值写 request+0x3c
    （week_add_point）并触发 ShowDailyWeekPointReward；以前恒发 0，差值 0
    导致回调早退、界面不刷新（2026-12-15 设备实证点领后 UI 不动）。
    battlepass_pt_item 下发当期总值。奖励已直接入库，不发 mail_list。

    每日奖励与周期：5188 行奖励列当前全 0，奖励实际在 prize_id=8308 指向的
    5079 行（item_ids 10605-5,10606-5），由 _quest_row_package 一并展开。
    账本按「北京自然日」判周期：同一条任务次日可再领，当日重复请求回空包
    （但仍带 weekly_accumulation，让客户端的已领状态与服务端对齐）。
    """
    made, pkg, already = _quest_claim_run(uid, req, "daily")
    if made:
        state.log_note("任务奖励直发 daily quest_ids=%s" % (made,))
    resp = {"Quest": pkg,
            "daily": _quest_claim_block(uid, "daily"),
            "accomplish_quest_list": [int(x) for x in made]}
    if made or already:
        d = state.load()
        resp["weekly_accumulation"] = int(_weekly_accum_value(d))
        resp["battlepass_pt_item"] = _bp_pt_view(d)
    return resp


@handler("Index/accomplishAllQuests")
def index_accomplish_all_quests(uid, req):
    """日常 + 周常一键全领（RequestCompleteAllQuests，symmap 23714/23715）。

    请求体为空：Request（VA 0x27eaaa8）全文没有 JsonWriter::WriteObjectStart /
    WritePropertyName / Write，取 URL 槽 [x8,#0x3c8] 后直接 CreateConnection。

    响应是聚合包（SuccessJsonHandleData VA 0x27eabc0）：daily / weekly 两个
    **对象**（客户端各自只在其上取 accomplish_quest_list → UpdateAcomplishList
    → int 数组），另有 weekly_accumulation / battlepass_pt_item / mail_list
    （实领和重放均发当期 pt，实领时另发 int 周活跃总值，不发 mail_list）。
    顶层不展开 daily/weekly 的键：两块都有
    refresh_count / end_time / progress / accomplish_quest_list，展开会互相覆盖。

    生涯**不**并进来：生涯领奖走 Index/QuickGetQuestsResourceInMails +
    data/career_claim_ledger.json，两本账不共用，避免同一任务被两条路径
    各发一次。
    """
    made_d, pkg_d, already_d = _quest_claim_run(uid, {}, "daily", claim_all=True)
    made_w, pkg_w, already_w = _quest_claim_run(uid, {}, "weekly", claim_all=True)
    if made_d or made_w:
        state.log_note("任务奖励直发 all daily=%s weekly=%s"
                       % (made_d, made_w))
    total = _package()
    _merge_package(total, pkg_d)
    _merge_package(total, pkg_w)
    made = [int(x) for x in (made_d + made_w)]
    resp = {"Quest": total,
            "daily": _quest_claim_block(uid, "daily", as_array=True),
            "weekly": _quest_claim_block(uid, "weekly", as_array=True),
            "accomplish_quest_list": made}
    if made or already_d or already_w:
        d = state.load()
        resp["battlepass_pt_item"] = _bp_pt_view(d)
        if made:
            resp["weekly_accumulation"] = int(_weekly_accum_value(d))
    return resp


def _guide_course(doc):
    bits = doc.get("course") if isinstance(doc, dict) else None
    if not isinstance(bits, list) or not bits:
        raise ValueError("course")
    if any(type(x) not in (int, bool, str) or x not in (0, 1, "0", "1")
           for x in bits):
        raise ValueError("course bit")
    return [int(x) for x in bits]


def _sync_guide(req, route):
    """两个进度入口共用。普通同步只推进，清档/导入不经此接口。"""
    raw = req.get("guide")
    # 与 state.mutate 用同一把 RLock，拒绝和重放不触发 save。
    with state._lock:
        d = state.load()
        info = d.get("guide_info")
        if info is None:
            info = {}
        if not isinstance(info, dict):
            return ""
        cur = str(info.get("guide") or "")
        if raw is None or raw == cur:
            return cur
        try:
            doc = json.loads(cur) if cur else {}
            old = _guide_course(doc) if cur else []
            new = _guide_course(json.loads(raw) if isinstance(raw, str) else raw)
        except (ValueError, TypeError, RecursionError):
            state.log_note("%s 拒绝引导格式" % route)
            return cur

        # 3.0600 上报 221 位。仅兼容已见的初始短档和长档，保留长档尾部。
        lengths = (93, 221, 247) if not old else (len(old),)
        if len(old) in (93, 247):
            lengths = (len(old), 221)
        if len(new) not in lengths:
            state.log_note("%s 拒绝引导长度 %d -> %d" % (route, len(old), len(new)))
            return cur
        if len(old) == 247:
            new = new[:221]
        merged = old + [0] * max(0, len(new) - len(old))
        for i, bit in enumerate(new):
            merged[i] |= bit
        gain = sum(merged) - sum(old)
        # 只对旧长档最后一个缺位放行，按 OR 后实际增量防止回退抵消。
        last = len(old) in (221, 247) and sum(old[:221]) == 220 and gain == 1
        if ((all(new) or all(merged[:221])) and not last) or gain > max(8, len(new) // 3):
            state.log_note("%s 拒绝异常整组置1 old=%d new=%d gain=%d"
                           % (route, sum(old), sum(new), gain))
            return cur
        if not gain and old:
            return cur
        if len(old) == 247:
            merged[221:] = doc["course"][221:]  # 尾部连原有位类型也保留
        doc["course"] = merged
        result = json.dumps(doc, ensure_ascii=False, separators=(",", ":"))
        info["user_id"] = info.get("user_id") or state.ui(d).get("id")
        info["guide"] = result
        d["guide_info"] = info
        state.save(d, "%s 引导新增 %d 位" % (route, gain))
        return result


@handler("Index/guide")
def index_guide(uid, req):
    """guide 为 JSON 串或对象。始终返回当前持久化的 JSON 串。"""
    return {"guide": _sync_guide(req, "Index/guide")}


# ================================================================ Index 族 28 条补齐（2026-11-19）
#
# 与上两段同理，集中追加在文件末尾：并行工作流在改本文件上部，末尾追加避免
# 编辑冲突，后续整理再按模块搬迁。
#
# 信封判据（同上段，来自运行时 dump 反汇编实证的规律）：
#   SuccessHandleData      → WWW::get_text → ConnectionController::CheckONE
#                            （0x27ab950，只认明文 "[]"/"1"）→ 必须 return []
#                            且登记 gfserver.PLAIN_ACK_ROUTES（本段不自行接线，
#                            由接线脚本统一写入，见各 docstring 末行）
#   SuccessJsonHandleData  → JsonWWWResultHandler → '#'+gzip 加密 JSON 信封
#
# 本轮实跑过的取证命令（复核用，工具在 tools/）：
#   python -I tools/keyscan.py <meta>            # 按「最近一次定义」跟踪寄存器读键
#   python -I tools/dis_one.py <meta> [--max N]  # 按 VA 反汇编方法体
#   grep -n "Index/" tools/_simrecon_requrls_map.out   # 路由 ↔ RequestUrls 静态槽
#
# 路由槽位核对（tools/_simrecon_requrls_map.out，本轮 grep 实跑输出）：
#   0xb8 buyerAge:22 / 0x120 modName:35 / 0x128 transferZone:36 /
#   0x3f8 getGunCollect:126 / 0x408 sendGift:128 / 0x448 recoverBp:136 /
#   0x478 ifNewMail:142 / 0x488 setMailLock:144 / 0x540 japanGem:167 /
#   0x550 recoverResource:169 / 0x560 setUserName:171 / 0x568 login:172 /
#   0x578 getTime:174 / 0x580 update:175 / 0x780 checkOrder:239 /
#   0x848 logCheatContent:264 / 0x870 bannerEvent:269 / 0x8d8 changeAdjutant:282 /
#   0x8f0 rankGuns:285 / 0x968 tips:300 / 0x9d8 cheat:314 /
#   0xa98 bingGetGameSign:338 / 0xc88 quickFix:400 / 0xcd0 antiIndulgenceChange:409 /
#   0xcd8 heartBeat:410 / 0xdf8 sevenAttendance:446 / 0xe38 noticeRead:454 /
#   0xf40 questionnaire:487


def _index_game_sign(uid):
    """绑定类端点的确定性凭据串（按 uid 派生，源码里没有任何密钥字面量）。

    客户端把 `game_sign` 当**不透明字符串**存下：RequestGetBindGameSign::
    SuccessJsonHandleData（0x2e8c77c）取到后只做一次虚调用（ToString）再写字段
    （见 bingGetGameSign 的 docstring），服务端不参与校验。用 sha256 而不是
    随机数，保证同一账号重启后拿到同一串，避免客户端把「绑定状态」判成过期。
    """
    raw = "gfserver-bind-%s" % (uid,)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _index_questionnaire_token(uid, qid):
    """问卷 token（确定性派生，口径同 _index_game_sign）。"""
    raw = "gfserver-questionnaire-%s-%s" % (uid, qid)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _index_has_unread_mail():
    """mail.json 里是否存在未读邮件（if_read != "1"）。

    行 schema 与 Index/getMailList（handlers.py:2461）同源：`if_read` 是
    "0"/"1" 字符串（本档 30 封实测全部为 "0"；Index/getOneMail
    handlers.py:2619 读信时置 "1"）。
    """
    for m in _client_mails(mails_content()):
        if str(m.get("if_read") or "") != "1":
            return True
    return False


def _index_quick_fix_all(d, req):
    """一键修复：把请求里点名的四类目标全部立刻修完（写 life + 摘 act 行）。

    请求键（RequestQuickFixAll.Request meta 95635 / VA 0x2817764，本轮
    keyscan 实跑）依次是 gun_with_user_ids / sangvis_with_user_ids /
    squad_with_user_ids / vehicle_ids；每个值都用 _gun_id_list
    （handlers.py:36903）归一成去重字符串列表。

    落账口径照各族的「修复完成」实现：
      · 人形：life=FIX_LIFE_FULL（handlers.py:16354）+ fix_end_time=now，
        摘 fix_act_info 行（同 _complete_fix handlers.py:16629）；
      · 铁血：同 _sangvis_fix_settle（handlers.py:34369）——life 写大数哨兵、
        摘 sangvis_with_user_id 命中的 act 行；
      · 重装部队：life 写大数哨兵（同 _squad_complete_fix handlers.py:17423），
        摘 squad_fix_act_info 行（_squad_fix_rows handlers.py:17239）；
      · 载具：life=_vehicle_full_life(row)（handlers.py:29385），摘
        vehicle_fix_act_info 行（_vehicle_fix_rows handlers.py:29396）。
    返回实际修完的目标数（仅用于日志）。
    **不扣券**：一键修复的计费口径未实证（按目标各扣 1 张快速修复契约 4、
    按次扣、还是免费），Gun/quickFix（handlers.py:16691）扣的是单槽 1 张，
    不能直接外推；宁可不扣也不错扣，实机验证后再定形。
    """
    now = state.now()
    n = 0

    gun_ids = set(_gun_id_list(req.get("gun_with_user_ids")))
    if gun_ids:
        for g in d.get("gun_with_user_info") or []:
            if str(g.get("id")) in gun_ids:
                g["life"] = str(_gun_max_hp(g))
                g["fix_end_time"] = str(now)
                n += 1
        d["fix_act_info"] = [r for r in _fix_rows(d)
                             if str(r.get("gun_with_user_id")) not in gun_ids]

    sv_ids = set(_gun_id_list(req.get("sangvis_with_user_ids")))
    if sv_ids:
        for s in d.get("sangvis_with_user_info") or []:
            if str(s.get("id")) in sv_ids:
                s["life"] = str(FIX_LIFE_FULL)
                s["fix_end_time"] = str(now)
                n += 1
        d["fix_act_info"] = [r for r in _fix_rows(d)
                             if str(r.get("sangvis_with_user_id")) not in sv_ids]

    sq_ids = set(_gun_id_list(req.get("squad_with_user_ids")))
    if sq_ids:
        for key in list(d.get("squad_with_user_info") or {}):
            row = _squad_row(d, key)
            if row is None:
                continue
            if str(row.get("id")) in sq_ids \
                    or str(row.get("squad_id")) in sq_ids:
                row["life"] = str(FIX_LIFE_FULL)
                n += 1
        d["squad_fix_act_info"] = [
            r for r in _squad_fix_rows(d)
            if str(r.get("squad_with_user_id")) not in sq_ids]

    veh_ids = set(_gun_id_list(req.get("vehicle_ids")))
    if veh_ids:
        for iid in veh_ids:
            row = _vehicle_row_by_instance(d, iid)
            if row is None:
                continue
            row["life"] = str(_vehicle_full_life(row))
            row["fix_end_time"] = str(now)
            n += 1
        d["vehicle_fix_act_info"] = [
            r for r in _vehicle_fix_rows(d)
            if str(r.get("vehicle_with_user_id")) not in veh_ids]
    return n


@handler("Index/antiIndulgenceChange")
def index_anti_indulgence_change(uid, req):
    """防沉迷信息变更。**信封 = 明文 ack（响应必须是 "[]"）**。

    证据来源：
      · 路由：tools/_simrecon_requrls_map.out:409 `static+0xcd0
        'Index/antiIndulgenceChange'`（本轮 grep 实跑）；
      · 请求键 is_guest/is_adult/age：RequestAntiIndulgenceChange.Request
        （meta 95696 / VA 0x27d675c），本轮 keyscan 实跑依次打出
        `JsonData/get_Item KEY 'is_guest'` → 'is_adult' → 'age'；
      · 信封：SuccessHandleData（meta 95697 / VA 0x27d6990，size 0xd8），
        keyscan 全空 → 明文 ack。
    响应键：无。
    落账：**不落库**。L1 没有防沉迷/实名相关容器（本轮实跑 l1.json 的 115
    个顶层键、user_record、user_info 均无 anti*/indulgence*/is_adult 类字段），
    请求值无处安放；写新键属于契约未实证的编造，故只记日志留档。客户端每次
    启动都会重发本请求，不落库不影响其判定。
    接线：需由接线脚本把 'Index/antiIndulgenceChange' 加进
    gfserver.PLAIN_ACK_ROUTES（gfserver.py:926）。
    """
    state.log_note("Index/antiIndulgenceChange is_guest=%r is_adult=%r age=%r"
                   "（无落账点，只回 ack）"
                   % (req.get("is_guest"), req.get("is_adult"),
                      req.get("age")))
    return []


@handler("Index/bannerEvent")
def index_banner_event(uid, req):
    """活动横幅列表。响应 = 横幅行数组，空数组 = 无横幅。

    证据来源：
      · 路由：tools/_simrecon_requrls_map.out:269 `static+0x870
        'Index/bannerEvent'`（本轮 grep 实跑）；
      · 行结构：EventBannerInfo..ctor（meta 85553 / VA 0x3685ad8）keyscan 出
        id/pic/type/order/delay/start_time/end_time/extra/iftimelimit 九个
        **无 Contains 守卫**的 get_Item —— 所以响应必须是「这些行的数组」，
        且一旦给行，九键必须齐；
      · 请求体：ServerInfo::RequestEventBannerInfo（meta 111987 /
        VA 0x37fd31c）lit_slot 只见 'bannerEvent' URL 拼接片段，无 JSON 键。
    **最小安全骨架 —— 契约未实证，实机验证后再定形**：顶层容器名未知
    （契约 requiredKeys=[]），回结构合法的空数组 `[]`（= 零横幅），客户端
    Count=0 不构造任何 EventBannerInfo，不会踩九键守卫。
    实机验证点：若客户端对该路由读的是对象（如 {"banner_list": [...]}），
    空数组会走 `Instance of JsonData is not a dictionary`，届时按 crashlog 定形。
    """
    return []


@handler("Index/bingGetGameSign")
def index_bing_get_game_sign(uid, req):
    """绑定游戏凭据（B 站渠道的 game_sign）。**信封 = 标准 JSON**（'#'+gzip）。

    证据来源：
      · 路由：tools/_simrecon_requrls_map.out:338 `static+0xa98
        'Index/bingGetGameSign'`（本轮 grep 实跑）；
      · 响应键 `game_sign`：RequestGetBindGameSign.SuccessJsonHandleData
        （meta 95538 / VA 0x2e8c77c），本轮 keyscan 实跑打出
        `JsonData/get_Item KEY 'game_sign'`；dis_one 实跑显示取到后
        `ldr x9,[x8,#0x158] / blr x9` 一次虚调用（ToString）再
        `str x0,[x19,#0x38]` —— 即**不透明字符串**；缺键分支
        （0x2e8c810 tbz）跳过赋值，故不补键也不崩，但契约要求回；
      · 请求体：Request（meta 95537 / VA 0x2e8c664）keyscan 无 JSON 键。
    响应：{"game_sign": <确定性派生串>}，派生口径见 _index_game_sign
    （sha256(uid)，源码内无任何凭据字面量）。
    写法参照 Index/guildGetGameSign（handlers.py:33509，同为凭据端点）。
    """
    return {"game_sign": _index_game_sign(uid)}


@handler("Index/buyerAge")
def index_buyer_age(uid, req):
    """年龄段选择（充值档的年龄门）。**信封 = 明文 ack（响应必须是 "[]"）**。

    证据来源：
      · 路由：tools/_simrecon_requrls_map.out:22 `static+0xb8 'Index/buyerAge'`
        （本轮 grep 实跑；该槽位也被 Squad 族注释引用，见 handlers.py:17747）；
      · 请求键 `age_step`：RequestSetAge.Request（meta 94752 / VA 0x262b108），
        本轮 keyscan 实跑打出 4 次 `JsonData/get_Item KEY 'age_step'`；
      · 信封：SuccessHandleData（meta 94753 / VA 0x262b2d4），keyscan 全空
        → 明文 ack。
    响应键：无。
    落账：**不落库**。L1 user_record 有 `spendpoint_age_id`，但它是「消费点
    年龄档 id」还是本端点写入的 age_step 未取证（本轮只 grep 到该字段名，
    未找到写入点），按契约不拿它当落账点，避免写脏消费点判据；只记日志。
    接线：需由接线脚本把 'Index/buyerAge' 加进 gfserver.PLAIN_ACK_ROUTES。
    """
    state.log_note("Index/buyerAge age_step=%r（无落账点，只回 ack）"
                   % (req.get("age_step"),))
    return []


@handler("Index/changeAdjutant")
def index_change_adjutant(uid, req):
    """看板娘（副官）配置变更。**信封 = 明文 ack（响应必须是 "[]"）**。

    证据来源：
      · 路由：tools/_simrecon_requrls_map.out:282 `static+0x8d8
        'Index/changeAdjutant'`（本轮 grep 实跑）；
      · 请求键 `adjutant_multi`：RequestChangeAdjutant.Request
        （meta 94892 / VA 0x27e66a4），本轮 keyscan 实跑打出 3 次
        `JsonData/get_Item KEY 'adjutant_multi'` —— 与已实现的 Index/adjutant
        （handlers.py:27099）**同一 payload**（"single|…,combined|…" 的 9 段
        竖线串）；
      · 信封：SuccessHandleData（meta 94893 / VA 0x27e6920），keyscan 全空
        → 明文 ack。
    响应键：无。
    落账：直接复用 Index/adjutant 的解析与写盘（l1.user_adjutant_multi 的
    {single, combined} 两块），两条路由同源，避免两份解析逻辑漂移。
    接线：需由接线脚本把 'Index/changeAdjutant' 加进 gfserver.PLAIN_ACK_ROUTES。
    """
    return adjutant_set(uid, req)


@handler("Index/cheat")
def index_cheat(uid, req):
    """作弊监控上报（客户端自检命中时发）。**信封 = 明文 ack（必须是 "[]"）**。

    证据来源：
      · 路由：tools/_simrecon_requrls_map.out:314 `static+0x9d8 'Index/cheat'`
        （本轮 grep 实跑）；
      · 请求键 type/data：RequestCheatMonitoring.Request（meta 95358 /
        VA 0x27e899c），本轮 keyscan 实跑打出 `KEY 'type'` ×4 与 `KEY 'data'`；
      · 信封：SuccessHandleData（meta 95359 / VA 0x27e8bac，size 0x80），
        keyscan 全空 → 明文 ack。
    响应键：无。
    落账：只记日志（上报类不改玩家数据，同 Index/crashLog handlers.py:30177
    的口径）。明文 ack 是硬约束：回 '#'+gzip 会 CheckONE 失败弹
    「程序运行错误」。
    接线：需由接线脚本把 'Index/cheat' 加进 gfserver.PLAIN_ACK_ROUTES。
    """
    state.log_note("Index/cheat type=%r data=%r"
                   % (req.get("type"), str(req.get("data"))[:200]))
    return []


@handler("Index/checkOrder")
def index_check_order(uid, req):
    """订单查询（充值回调前的状态核对）。**信封 = 明文 ack（必须是 "[]"）**。

    证据来源：
      · 路由：tools/_simrecon_requrls_map.out:239 `static+0x780
        'Index/checkOrder'`（本轮 grep 实跑）；
      · 请求键 `order_id`：RequestCheckOrder.Request（meta 94838 /
        VA 0x27e8cec），本轮 keyscan 实跑打出 2 次
        `JsonData/get_Item KEY 'order_id'`；
      · 信封：SuccessHandleData（meta 94839 / VA 0x27e8f1c），keyscan 全空
        → 明文 ack。
    响应键：无。
    落账：只记日志。本地移植没有订单库（products.json 只是货架静态表），无从
    核对；客户端只 CheckONE、不读响应体。
    接线：需由接线脚本把 'Index/checkOrder' 加进 gfserver.PLAIN_ACK_ROUTES。
    """
    state.log_note("Index/checkOrder order_id=%r" % (req.get("order_id"),))
    return []


@handler("Index/getGunCollect")
def index_get_gun_collect(uid, req):
    """人形图鉴收集列表。**最小安全骨架 —— 契约未实证，实机验证后再定形**。

    证据来源：
      · 路由：tools/_simrecon_requrls_map.out:126 `static+0x3f8
        'Index/getGunCollect'`（本轮 grep 实跑）；
      · 未定位请求类：findmethod IllustratedList / RequestGunCollect 均 0 命中；
      · 字面量 gun_collect_info / gun_collect 存在，故响应**很可能**含
        gun_collect_info 键，但无类可证 → 按契约不硬编码键名。
    响应：结构合法的空对象 `{}`。**不编造字段值**。
    真相源已就位：L1 user_info.gun_collect（GUN_COLLECT_KEY handlers.py:11367，
    _gun_collect_ids handlers.py:11370，登录链 settle_gun_collect_now 维护），
    等拿到类/字面量证据后再按真实键名输出（大概率是 {gun_collect_info: [id…]}）。
    """
    state.log_note("Index/getGunCollect 请求（响应键名未取证，只回 {}）")
    return {}


@handler("Index/getTime")
def index_get_time(uid, req):
    """服务器时间。**最小安全骨架 —— 契约未实证，实机验证后再定形**。

    证据来源：
      · 路由：tools/_simrecon_requrls_map.out:174 `static+0x578 'Index/getTime'`
        （本轮 grep 实跑）；
      · 未定位请求类：findmethod RequestGetTime / RequestServerTime / GetTime
        均 0 命中；ProtoMsg.S_GetServerTime 是 socket 协议，不是本路由；
      · 同族热更闸门 Index/version 由网关内联实现并已回 now
        （server/gfserver.py:2624-2641，本轮读源码确认 `"now": str(now)`）。
    响应：结构合法的空对象 `{}`。**不编造时间键名**（now/server_time/timestamp
    都可能，无证据不猜）。实机验证点：若客户端取不到时间而卡加载，按
    crashlog 里的 get_Item 字面量再定形。
    """
    state.log_note("Index/getTime 请求（响应键名未取证，只回 {}）")
    return {}


@handler("Index/heartBeat")
def index_heart_beat(uid, req):
    """防沉迷心跳（游玩时长上报 + 剩余时间下发）。**信封 = 标准 JSON**。

    证据来源：
      · 路由：tools/_simrecon_requrls_map.out:410 `static+0xcd8
        'Index/heartBeat'`，紧邻 antiIndulgenceChange @0xcd0（本轮 grep 实跑）；
      · 响应键与**类型**：RequestHeartPackage.SuccessJsonHandleData
        （meta 95700 / VA 0x2e9b2e4，size 0x804），本轮 dis_one + keyscan
        实跑逐键读出：
          time              ← get_Int    （0x2e9b3e8，str w→[+0x34]）
          max_time          ← get_Int    （0x2e9b484，str w→[+0x38]）
          status            ← get_Bool   （0x2e9b520，strb→[+0x3c]）
          play_start        ← get_String （0x2e9b5c0，str x→[+0x48]）
          play_end          ← get_String （0x2e9b65c，str x→[+0x50]）
          is_legal_holidays ← get_Int    （0x2e9b6f8，str w→[+0x40]）
        六键都有 JsonData::Contains 守卫（缺键跳过），但契约列为 requiredKeys；
        客户端随后用 `[+0x34] < [+0x38]` 判「是否还有剩余时长」、用 status
        （[+0x3c]）判「是否被限制」，并把两个字符串交给
        SunBornUserCenter::SetUserCurrentPlayTime（0x2e9bad8）。
      · 请求体：RequestHeartPackage.Request（meta 95699 / VA 0x2e9b194）
        keyscan 无 JSON 键。
    响应（本地移植口径 = 不限制）：time=0 / max_time=0（`0 < 0` 不成立 → 不限时）、
    status=False（未受限）、play_start="" / play_end=""（无限制时段）、
    is_legal_holidays=0。
    **数值口径是推断**（本地移植不做防沉迷，取「零时长 + 未受限」这组自洽值），
    契约未实证，实机验证后再定形：若客户端把 max_time=0 当「已用完」而弹
    限制窗，改回 86400 量级再验。
    """
    return {"time": 0, "max_time": 0, "status": False,
            "play_start": "", "play_end": "", "is_legal_holidays": 0}


@handler("Index/ifNewMail")
def index_if_new_mail(uid, req):
    """新邮件红点查询。**信封 = 标准 JSON**（'#'+gzip）。

    证据来源：
      · 路由：tools/_simrecon_requrls_map.out:142 `static+0x478
        'Index/ifNewMail'`（本轮 grep 实跑）；
      · 请求键 data_version/ab_version：RequestNewMail.Request（meta 94761 /
        VA 0x2ea3d70），本轮 keyscan 实跑打出 `KEY 'data_version'` ×3 与
        `KEY 'ab_version'` ×4；
      · 响应键 kick/if_new_mail：RequestNewMail.SuccessJsonHandleData
        （meta 94762 / VA 0x2ea4048），本轮 dis_one 实跑：kick 用 get_Bool
        （0x2ea4120，为 true 时弹 MessageBox 并把 [x19+0x20] 清零）、
        if_new_mail 用 get_Bool（0x2ea423c，写 [x19+0x38]）；两者之前都会
        Data::RemoveAllExpiredMails（0x2ea40e4）。keyscan 实跑同样只出这两键。
    响应：{"kick": False, "if_new_mail": <mail.json 里是否有未读>}。
    if_new_mail **取真实数据**（_index_has_unread_mail，口径见该函数），
    不写死 false —— 否则玩家永远看不到邮件红点。
    落账：无（纯查询）。注意本 handler 不触发 _settle_mail_path
    （handlers.py:2461 的 Index/getMailList 才做每日答谢邮件播种），所以
    「当天新发的答谢邮件」要等一次 getMailList/home 才会被红点看到。
    """
    return {"kick": False, "if_new_mail": _index_has_unread_mail()}


@handler("Index/japanGem")
def index_japan_gem(uid, req):
    """钻石余额查询（日服口径的 gem 面板）。**信封 = 标准 JSON**。

    证据来源：
      · 路由：tools/_simrecon_requrls_map.out:167 `static+0x540 'Index/japanGem'`
        （本轮 grep 实跑）；
      · 响应键 gem/gem_pay：RequestGemInfo.SuccessJsonHandleData（meta 94800 /
        VA 0x2e895b4），本轮 dis_one 实跑两键都是 get_Int
        （0x2e8965c `str w0,[x19,#0x3c]` / 0x2e8969c），keyscan 实跑同口径；
      · 请求体：RequestGemInfo.Request（meta 94799 / VA 0x2e8941c）keyscan
        无 JSON 键。
    响应：{"gem": <user_info.gem>, "gem_pay": <user_info.gem_pay>}（都转 int，
    客户端是 get_Int）。取真实 L1 值，不编造。
    写法参照 Index/recoverEnergy（handlers.py:3817）：读 L1 真实字段回客户端。
    """
    u = l1().get("user_info") or {}      # 只读，不用 state.ui（避免动缓存对象）
    return {"gem": int(u.get("gem") or 0),
            "gem_pay": int(u.get("gem_pay") or 0)}


@handler("Index/logCheatContent")
def index_log_cheat_content(uid, req):
    """作弊内容上报（客户端把可疑内容原文传回）。**信封 = 明文 ack**。

    证据来源：
      · 路由：tools/_simrecon_requrls_map.out:264 `static+0x848
        'Index/logCheatContent'`，紧邻 crashLog 的 SendClientLog @0x850
        （本轮 grep 实跑，同族上报）；
      · 未定位请求类：findmethod UploadUserLog / RequestUpload 均 0 命中；
        DataReportUploadTool 是通用上报工具类，非本路由。
    **最小安全骨架 —— 契约未实证，实机验证后再定形**：同族 Index/crashLog
    （handlers.py:30177，实测回 {} 即可）与 Index/downloadSuccess
    （handlers.py:30187）都是「客户端不读响应」；本路由信封是明文，故回 `[]`
    并登记 PLAIN_ACK_ROUTES，**不改任何状态**，只记日志留档。
    接线：需由接线脚本把 'Index/logCheatContent' 加进 gfserver.PLAIN_ACK_ROUTES。
    """
    state.log_note("Index/logCheatContent req=%r" % (str(req)[:300],))
    return []


@handler("Index/login")
def index_login(uid, req):
    """登录握手（客户端在网关 Index/index 之后补发）。**最小安全骨架**。

    证据来源：
      · 路由：tools/_simrecon_requrls_map.out:172 `static+0x568 'Index/login'`
        （本轮 grep 实跑）；
      · 未定位请求类：findmethod RequestLogin 0 命中；SunBornUserCenter /
        TxwyAndroidUserCenter 的 Login 是 SDK 层登录，不是网关路由；
      · 主数据由网关 Index/index 内联实现（server/gfserver.py:2657，本轮读
        源码确认：outdatacode → L1 原文，含登录结算）。
    **契约未实证，实机验证后再定形**：回结构合法的空对象 `{}`。
    不返回 L1 快照 —— 那是 Index/index 的职责，重复下发会与网关那份口径
    漂移（且 2.2MB 载荷会让本请求超时）。
    """
    state.log_note("Index/login 请求（契约未取证，只回 {}）")
    return {}


@handler("Index/modName")
def index_mod_name(uid, req):
    """改名。**信封 = 明文 ack（响应必须是 "[]"）**。

    证据来源：
      · 路由：tools/_simrecon_requrls_map.out:35 `static+0x120 'Index/modName'`
        （本轮 grep 实跑）；
      · 请求键 `new_name`：RequestChangeName.Request（meta 95284 /
        VA 0x27e7cdc），本轮 keyscan 实跑打出 2 次
        `JsonData/get_Item KEY 'new_name'`；
      · 信封：SuccessHandleData（meta 95285 / VA 0x27e7e78），keyscan 全空
        → 明文 ack。
    响应键：无。
    落账：user_info.name 与 user_friend_info.name 同步写（本档实测两处同名
    '水木艚泥'；自己的名片读 user_friend_info，同 Friend/set* 族
    handlers.py:28811 起口径）。空串/非字符串不落库（不拿坏值覆盖名字）。
    改名卡：客户端改名框先查 GameData.GetItem(13)（ItemType.renameCard）；
    item13 不足 1 张时不改名、不扣卡，回明文错误
    {'__raw_text__': 'error:202|改名卡不足。'}（gfserver 按明文 text/plain
    下发）；同名也不扣卡。成功时只扣 1 张再同步两个名字，回明文 ack []。
    接线：'Index/modName' 已在 server/gfserver.py 的 PLAIN_ACK_ROUTES 中
    （沿用既有明文确认路由）。
    """
    if not isinstance(req, dict):
        return []
    name = _normalize_user_name(req.get("new_name"))
    if name is None:
        return []
    def apply(d):
        _deduct_rename_card(d)
        ui = d.get("user_info")
        if not isinstance(ui, dict):
            ui = d["user_info"] = {}
        ui["name"] = name
        fi = d.get("user_friend_info")
        if not isinstance(fi, dict):
            fi = d["user_friend_info"] = {}
        fi["name"] = name

    reason = ""

    def eligible(d):
        nonlocal reason
        if _rename_card_count(d) < 1:
            reason = "改名卡不足。"
            return False
        if name == _current_user_name(d):
            reason = "名称未变化。"
            return False
        return True

    ok, _ = state.confirmed_mutate_if(eligible, apply,
                            "Index/modName（扣改名卡 item13×1）")
    if not ok:
        return _profile_error(reason)
    return []


@handler("Index/noticeRead")
def index_notice_read(uid, req):
    """公告已读回执（重登公告窗关闭时发）。**信封 = 明文 ack（必须是 "[]"）**。

    证据来源：
      · 路由：tools/_simrecon_requrls_map.out:454 `static+0xe38
        'Index/noticeRead'`（本轮 grep 实跑）；
      · 请求键 `notice_id`：RequestReloginNoticeCallback.Request（meta 95859 /
        VA 0x281eb60），本轮 keyscan 实跑打出 4 次
        `JsonData/get_Item KEY 'notice_id'`；
      · 信封：SuccessHandleData（meta 95860 / VA 0x281ecfc，size 0x80），
        keyscan 全空 → 明文 ack。
    响应键：无。
    落账：**不落库**。L1 没有「公告已读集合」容器（本轮实跑 l1.json 顶层
    115 键中无 notice*），请求值无处安放；只记日志。本地移植公告由静态表驱动，
    重登再弹一次不影响功能。
    接线：需由接线脚本把 'Index/noticeRead' 加进 gfserver.PLAIN_ACK_ROUTES。
    """
    state.log_note("Index/noticeRead notice_id=%r（无落账点，只回 ack）"
                   % (req.get("notice_id"),))
    return []


@handler("Index/questionnaire")
def index_questionnaire(uid, req):
    """问卷 token 下发。**信封 = 标准 JSON**。

    证据来源：
      · 路由：tools/_simrecon_requrls_map.out:487 `static+0xf40
        'Index/questionnaire'`（本轮 grep 实跑）；
      · 请求键 questionnaire_id：RequestBannerToken.Request（meta 95964 /
        VA 0x27db6d8），本轮 keyscan 实跑打出
        `JsonData/get_Item KEY 'questionnaire_id'`；
      · 响应键 `token`：RequestBannerToken.SuccessJsonHandleData（meta 95965 /
        VA 0x27db8a4），本轮 keyscan 实跑打出 `KEY 'token'`（另有 '<token>'
        的 UI 占位字面量，非 JSON 键）。
    响应：{"token": <确定性派生串>}，派生口径见 _index_questionnaire_token。
    **token 的语义/格式未实证**（是否要能过问卷站校验不知道，本地移植也没有问卷
    站），故只保证「稳定的不透明字符串、同 uid + 同问卷每次一致」，不编造
    JWT/签名格式。实机验证点：若客户端把 token 拼进外部 URL，按实际报错定形。
    """
    qid = req.get("questionnaire_id")
    return {"token": _index_questionnaire_token(uid, qid)}


@handler("Index/quickFix")
def index_quick_fix(uid, req):
    """一键修复全部受损目标。**信封 = 明文 ack（响应必须是 "[]"）**。

    证据来源：
      · 路由：tools/_simrecon_requrls_map.out:400 `static+0xc88
        'Index/quickFix'`（本轮 grep 实跑）；
      · 请求键 gun_with_user_ids / sangvis_with_user_ids / squad_with_user_ids /
        vehicle_ids：RequestQuickFixAll.Request（meta 95635 / VA 0x2817764），
        本轮 keyscan 实跑按此顺序逐键打出（见 _index_quick_fix_all）；
      · 信封：SuccessHandleData（meta 95636 / VA 0x2817cd4，size 0xe90），
        keyscan 全空 → 明文 ack（不是 SuccessJsonHandleData）。
    响应键：无。
    落账：四类目标全部立刻修完（life 写满 + 摘 act 行），实现见
    _index_quick_fix_all；**不扣券**（计费口径未实证，见该函数注释）。
    参照 Gun/quickFix（handlers.py:16691）+ Index/fixUnbrokenTargets
    （handlers.py:16717）：前者证「修复完成必须写 life，只写 end_time 修不好」，
    后者证「同族盘点请求回明文 []」。
    接线：需由接线脚本把 'Index/quickFix' 加进 gfserver.PLAIN_ACK_ROUTES。
    """
    counts = (len(_gun_id_list(req.get("gun_with_user_ids"))),
              len(_gun_id_list(req.get("sangvis_with_user_ids"))),
              len(_gun_id_list(req.get("squad_with_user_ids"))),
              len(_gun_id_list(req.get("vehicle_ids"))))
    if any(counts):
        # 有目标才 mutate：state.mutate 无条件落盘 2.2MB L1，空请求不该写盘。
        n = state.mutate(lambda d: _index_quick_fix_all(d, req),
                         "Index/quickFix gun=%d sangvis=%d squad=%d vehicle=%d"
                         % counts)
        state.log_note("Index/quickFix 修完 %s 个目标（未扣券，计费口径未实证）"
                       % n)
    else:
        state.log_note("Index/quickFix 四个 id 列表皆空，不落盘（只回 ack）")
    return []


@handler("Index/rankGuns")
def index_rank_guns(uid, req):
    """梯队（人形）排行榜。**最小安全骨架 —— 契约未实证，实机验证后再定形**。

    证据来源：
      · 路由：tools/_simrecon_requrls_map.out:285 `static+0x8f0
        'Index/rankGuns'`，紧邻 rank 的 CheckRankingList @0x8e8
        （本轮 grep 实跑）；
      · 未定位请求类：findmethod InquireTeamData 0 命中；最接近的是
        RankingListUIController::RequestGetTeamData（meta 108648 /
        VA 0x3abd0f4），其 keyscan 只出 'Bg'（UI 字面量，非 JSON 键）；
      · 同族 Index/rank 已按空榜实现（handlers.py:30197），键集
        rank_list/count/rank_count/ranking_onlist_number/refresh_time/user_info
        来自 RankingListUIController::AnalysisRankData 反汇编字面量。
    响应：**直接复用 index_rank(uid, req)** 的空榜结构（空 rank_list + 自己的
    零成绩行）—— 本地移植没有别人的成绩，空榜合法，且与 Index/rank 完全同形，
    客户端用同一套解析器时不会踩键。
    ⚠ 本路由的响应键集**未单独取证**（契约 confidence=low），若实机发现
    rankGuns 读的是别的容器名，按 crashlog 定形。
    """
    return index_rank(uid, req)


@handler("Index/recoverBp")
def index_recover_bp(uid, req):
    """融合势能（BP/道具 603）恢复。**最小安全骨架 —— 契约未实证**。

    证据来源：
      · 路由：tools/_simrecon_requrls_map.out:136 `static+0x448
        'Index/recoverBp'`（本轮 grep 实跑）；
      · GameData::RecoverBPFromRequestJson（meta 88317 / VA 0x2fc2eac）存在，
        但 keyscan 无键；字面量 recover_bp_and_item603（litgrep idx 18383）
        暗示响应含 bp 与道具 603 的恢复量，但**无类可证键名**；
      · 同族 Battlepass/index 已有实现（handlers.py:9876），道具 603 的周期
        恢复也已在服务端落地（_settle_sangvis_bp 一族，handlers.py:10436 起，
        登录链 settle_sangvis_bp_now 调用）。
    响应：结构合法的空对象 `{}`。**不编造 recover_bp / item603 之类键名**。
    落账：不做 —— 603 的恢复由登录链与 Index/home 的 settle 完成，本路由再
    结算一次会造成双重入账。
    """
    state.log_note("Index/recoverBp 请求（响应键名未取证，只回 {}）")
    return {}


BASE_RESOURCE_PERIOD = 180  # 四基础资源自然恢复周期：每 3 分钟 +3/+3/+3/+1


def _base_resource_int(raw):
    """Saved integer, or None when its value cannot safely drive a grant."""
    if type(raw) not in (int, str, float):
        return None
    if isinstance(raw, float) and not raw.is_integer():
        return None  # includes +/-inf, NaN and fractional JSON numbers
    try:
        return int(raw)
    except (ValueError, OverflowError):
        return None


def _base_resource_caps(u):
    """四基础资源自然恢复软上限：(等级 + 10) × 600。

    2026-12-19 实机校准：154 级人力 51776 时顶栏进度条约 172/328 格，
    对应上限 98400 = (154+10)*600；此前按 1500+lv*300 估算成 47700，
    误把尚未满的人力当成已超软上限。四项共用同一软上限；已在软上限之上
    的存货（如本档的弹药/口粮/零件）仍不自然增长，也不会被倒扣。
    """
    lv = max(1, _base_resource_int(u.get('lv')) or 1)
    cap = (lv + 10) * 600
    return cap, cap, cap, cap


def _base_resource_due(d, now=None):
    raw_u = d.get("user_info") if isinstance(d, dict) else None
    u = raw_u if isinstance(raw_u, dict) else {}
    ts = state.now() if now is None else int(now)
    base = _base_resource_int(u.get('last_recover_time')) or 0
    if base <= 0 or base > ts:
        return True
    return (ts - base) >= BASE_RESOURCE_PERIOD


def _repair_base_resource_inputs(d):
    """Use the surviving wallet mirror; with neither balance known, don't infer idle gains."""
    u = state.ui(d)
    ex = d.get('explore_info')
    ex = ex if isinstance(ex, dict) else {}
    if 'lv' in u and _base_resource_int(u['lv']) is None:
        u['lv'] = '1'
    unknown = set()
    for key in state.WALLET_KEYS:
        a = _base_resource_int(u.get(key))
        b = _base_resource_int(ex.get(key))
        if ((u.get(key) is not None and a is None)
                or (ex.get(key) is not None and b is None)):
            known = b if b is not None else a
            if known is None:
                unknown.add(key)
            balance = str(known if known is not None else 0)
            u[key] = state.explore_info(d)[key] = balance
    return unknown


def _settle_base_resources(d, now=None):
    """按 last_recover_time 每 180 秒自然恢复四基础资源（不超过软上限，不扣减已超上限资源）。"""
    u = state.ui(d)
    unknown = _repair_base_resource_inputs(d)
    ts = state.now() if now is None else int(now)
    base = _base_resource_int(u.get('last_recover_time')) or 0
    if base <= 0 or base > ts:
        u["last_recover_time"] = str(ts)
        return 0, 0, 0, 0
    ticks = (ts - base) // BASE_RESOURCE_PERIOD
    if ticks <= 0:
        return 0, 0, 0, 0
    caps = _base_resource_caps(u)
    rates = (3, 3, 3, 1)
    deltas = []
    wallet = {}
    for k, rate, cap in zip(state.WALLET_KEYS, rates, caps):
        cur = _base_resource_int(u.get(k)) or 0
        if k not in unknown and cur < cap:
            add = min(cap - cur, ticks * rate)
        else:
            add = 0
        deltas.append(add)
        if add > 0:
            wallet[k] = add
    if wallet:
        state.add_wallet(d, **wallet)
    u["last_recover_time"] = str(base + ticks * BASE_RESOURCE_PERIOD)
    return tuple(deltas)


def settle_base_resources_now():
    """登录结算入口：到期时补算四基础资源，未到期不写盘。"""
    if not _base_resource_due(l1()):
        return (0, 0, 0, 0)
    return state.mutate(_settle_base_resources, "四基础资源自然恢复")


@handler("Index/recoverResource")
def index_recover_resource(uid, req):
    """四基础资源 + 钻石的恢复查询（客户端每 3 分钟倒计时归零自动请求）。"""
    if _base_resource_due(l1()):
        rmp, rammo, rmre, rpart = state.mutate(
            _settle_base_resources, "Index/recoverResource 自然恢复")
    else:
        rmp = rammo = rmre = rpart = 0
    u = l1().get("user_info") or {}
    return {"recover_mp": rmp, "recover_ammo": rammo, "recover_mre": rmre,
            "recover_part": rpart, "gem": int(u.get("gem") or 0)}


@handler("Index/sendGift")
def index_send_gift(uid, req):
    """⚠ 路由名与语义不符：**Index/sendGift 实际是 CDKey（兑换码）入口**。

    **最小安全骨架 —— 契约未实证，实机验证后再定形**。

    证据来源：
      · 路由字段是 CDKey：tools/_simrecon_requrls_map.out:128
        `static+0x408 'Index/sendGift'`（本轮 grep 实跑）；
      · 反证「不是送礼」：RequestSendGift 已被 Dorm/skinToGun 占用 ——
        handlers.py:33146 注释实证 RequestSendGift.Request VA 0x2629224 的端点
        字面量是 'Dorm/skinToGun'，请求键 item_id/gun_with_user_id/num；普通
        送礼走 Dorm/giftToGun（handlers.py:33082）。
      · 字面量 show_cdkey 存在（litgrep idx 18241；L1 也有 show_cdkey=1），
        但 findmethod CDKey / RequestCDKey 0 命中 → **无法确定请求键名**。
    响应：结构合法的空对象 `{}`。不实现兑换逻辑（没有兑换码库，也不知道请求
    键是 code/cdkey/cd_key 中的哪个，更不知道响应键是 package 还是 item 列表）
    —— 实机抓包定键名后再补。
    """
    state.log_note("Index/sendGift(=CDKey 入口) 收到请求（键名未取证，只回 {}）"
                   " req=%r" % (str(req)[:200],))
    return {}


@handler("Index/setMailLock")
def index_set_mail_lock(uid, req):
    """锁定/解锁单封邮件。**信封 = 明文 ack（响应必须是 "[]"）**。

    证据来源：
      · 路由：tools/_simrecon_requrls_map.out:144 `static+0x488
        'Index/setMailLock'`（本轮 grep 实跑）；
      · 请求键 `mail_id`：RequestLockMails.Request（meta 94865 / VA 0x2e9ef18），
        本轮 keyscan 实跑打出 2 次 `JsonData/get_Item KEY 'mail_id'`；
      · 信封：SuccessHandleData（meta 94866 / VA 0x2e9f134，本轮 dis_one 实跑
        确认方法名），keyscan 全空 → 明文 ack。
    响应键：无。**与已实现的 Index/lockMail（handlers.py:2602）不同**：那条回
    整包邮件（_mail_result），本路由客户端只 CheckONE、不读邮件包。
    落账：语义照 Index/lockMail —— 命中行 if_locked 在 0/1 之间翻转，并写回
    mail.json（_save_mails handlers.py:342，行 schema 见 mails_content
    handlers.py:322）。
    接线：需由接线脚本把 'Index/setMailLock' 加进 gfserver.PLAIN_ACK_ROUTES。
    """
    mid = str(req.get("mail_id") or "")

    def apply(_d):
        for m in mails_content():
            if str(m.get("id")) == mid:
                m["if_locked"] = 0 if str(m.get("if_locked")) == "1" else 1
        return True

    state.mutate(apply, "Index/setMailLock id=%s" % mid)
    _save_mails()
    return []


def _normalize_user_name(raw):
    """首次起名和大厅共用原始输入校验；控制字符不能先被 strip 吞掉。"""
    if (not isinstance(raw, str) or any(_unicode_category(ch) == 'Cc' for ch in raw)
            or not _utf8_writable(raw)):
        return None
    return raw.strip() or None


def _valid_user_name(raw):
    """首次起名另保留离线长度限制；大厅不采用此长度限制。"""
    name = _normalize_user_name(raw)
    return name if name is not None and len(name) <= 20 else None


def _current_user_name(d):
    """账号资料优先；仅缺有效旧名时回退到好友资料。"""
    for key in ('user_info', 'user_friend_info'):
        row = d.get(key)
        if isinstance(row, dict):
            current = row.get('name')
            if isinstance(current, str) and current.strip():
                return current.strip()
    return None


def has_user_name(d):
    return _current_user_name(d) is not None


@handler("Index/setUserName")
def index_set_user_name(uid, req):
    """设置初始用户名；已有名称必须走大厅改名卡入口。

    客户端 RequestSetUserNameHandle 取 WWW.get_text 后直接比较明文：
    '1' = 成功，'error:9' = 专用错误，其余 = 通用错误。所以响应必须是
    `{'__raw_text__': ...}`（明文 text/plain），**不能**进 PLAIN_ACK_ROUTES。
    请求键 name：基础校验（非空/长度/无控制字符）通过则同步写
    user_info.name 与 user_friend_info.name 并回 '1'；非法/空回 'error:9'
    且不改档（不扣改名卡：起名入口不是大厅改名）。
    证据来源：
      · 路由：tools/_simrecon_requrls_map.out:171 `static+0x560
        'Index/setUserName'`，紧邻 login @0x568 / getTime @0x578；
      · 响应口径：客户端比较明文 '1' / 'error:9'（本轮任务说明已核实）。
    """
    if not isinstance(req, dict):
        return {"__raw_text__": "error:9"}
    name = _valid_user_name(req.get("name"))
    if name is None:
        return {"__raw_text__": "error:9"}

    def apply(d):
        ui = d.get("user_info")
        if not isinstance(ui, dict):
            ui = d["user_info"] = {}
        ui["name"] = name
        fi = d.get("user_friend_info")
        if not isinstance(fi, dict):
            fi = d["user_friend_info"] = {}
        fi["name"] = name
        return name

    try:
        ok, _ = state.confirmed_mutate_if(lambda d: not has_user_name(d), apply,
                                "Index/setUserName name=%r" % name)
    except FileNotFoundError as exc:
        # L1 暂缺时不造新档；临时文件或变更日志故障仍交给错误处理。
        if exc.filename != os.fspath(state.L1_FILE):
            raise
        ok = False
    return {"__raw_text__": "1" if ok else "error:9"}


@handler("Index/sevenAttendance")
def index_seven_attendance(uid, req):
    """七日补给仅对有效活动跟踪登录并补齐 type=14 邮件。"""
    from .battle_settle import _settle_seven_login_now
    with state._lock:
        _settle_seven_login_now()
        data = state.load()  # 不用 mtime 缓存读刚刚提交的收据。
        rec = data.get("user_record")
        if not isinstance(rec, dict):
            rec = {}
        if not _attendance_has_seven_activity(data, rec):
            # 旧档曾用 seven_* 存月签，只投影跨月归一，不在查询入口写入月签。
            rec = dict(rec)
            settle_attendance_month({"user_record": rec})
    days = str(rec.get("seven_attendance_days") or "")
    return {"seven_attendance_info": [],
            "seven_attendance_days": days,
            # 客户端七日签到处理器唯一读取的键（新版)；旧键保留兼容。
            "seven_attendant": days}


@handler("Index/tips")
def index_tips(uid, req):
    """Tips（小贴士）已读列表同步。**信封 = 明文 ack（必须是 "[]"）**。

    证据来源：
      · 路由：tools/_simrecon_requrls_map.out:300 `static+0x968 'Index/tips'`
        （本轮 grep 实跑）；
      · 请求键 `tips`：RequestSetTipsReadList.Request（meta 95250 /
        VA 0x262dc0c），本轮 keyscan 实跑打出 `JsonData/get_Item KEY 'tips'`；
        dis_one 实跑显示方法体先 WriteObjectStart 再逐键写（标准「请求体 =
        一个对象」写法）；
      · 信封：SuccessHandleData（meta 95251 / VA 0x262e0b4），本轮 keyscan
        实跑只打出 'RequestSetTipsReadList:' 日志字面量，**无 JSON 键**
        → 明文 ack。
    响应键：无。
    落账：把请求里的 tips 原样存进 L1 `tips_info`（本档实测该键存在且为
    null —— 空值说明客户端能容忍它缺失/为空）。只接受 list/tuple 或 str，
    其余类型不落库（不拿未知结构覆盖）。
    ⚠ 形状推断：`tips_info` 的官方 schema 未取证（可能是 id 数组、也可能是
    {type: [id…]}），这里只存「客户端自己发来的值」，不构造任何默认结构；
    实机验证后再定形。
    接线：需由接线脚本把 'Index/tips' 加进 gfserver.PLAIN_ACK_ROUTES。
    """
    raw = req.get("tips")
    if isinstance(raw, str) and "item_change:" in raw:
        from . import minigame_t2
        return minigame_t2.va11(raw)
    if isinstance(raw, (list, tuple)):
        value = list(raw)
    elif isinstance(raw, str) and raw:
        value = raw
    else:
        state.log_note("Index/tips tips=%r 类型不支持，不落库" % (raw,))
        return []

    def apply(d):
        d["tips_info"] = value
        return len(value)

    n = state.mutate(apply, "Index/tips 写 tips_info")
    state.log_note("Index/tips 落账 %s 项（tips_info schema 未取证）" % n)
    return []


@handler("Index/transferZone")
def index_transfer_zone(uid, req):
    """跨服/换区（服务器迁移）。**信封 = 明文 ack（响应必须是 "[]"）**。

    证据来源：
      · 路由：tools/_simrecon_requrls_map.out:36 `static+0x128
        'Index/transferZone'`（本轮 grep 实跑）；
      · 请求体：RequestChangeServer.Request（meta 95277 / VA 0x27e7fdc），
        本轮 keyscan 实跑无 JSON 键（空对象）；
      · 信封：SuccessHandleData（meta 95278 / VA 0x27e8120），本轮 keyscan
        实跑只打出 'MessageBox'（UI 字面量，非 JSON 键）→ 明文 ack。
    响应键：无。
    落账：**不改状态**。本地移植只有单区（user_info.transit_zone_status 存在但
    语义未取证），换区无处可去；只记日志，客户端拿到 ack 后自行弹提示。
    接线：需由接线脚本把 'Index/transferZone' 加进 gfserver.PLAIN_ACK_ROUTES。
    """
    state.log_note("Index/transferZone 请求（单区本地移植，无迁移目标，只回 ack）"
                   " req=%r" % (str(req)[:200],))
    return []


@handler("Index/update")
def index_update(uid, req):
    """客户端热更检查（补发）。**最小安全骨架 —— 契约未实证**。

    证据来源：
      · 路由：tools/_simrecon_requrls_map.out:175 `static+0x580 'Index/update'`，
        紧邻 login @0x568 / getTime @0x578（本轮 grep 实跑）；
      · 未定位请求类：findmethod RequestUpdate 只命中 RequestUpdateAchievement /
        RequestUpdateMedal（都不是本路由）；
      · 同族热更闸门 Index/version 由网关内联实现（server/gfserver.py:2624-2641，
        回 now/tomorrow_zero/month_zero/data_version/client_version/ab_version/
        is_kick/weekday/authentication_url —— 本轮读源码确认）。
    响应：结构合法的空对象 `{}`。**不重复下发版本键**：版本闸门在 Index/version
    与 Index/index 两处已闭环，本路由键名未取证，猜键名反而可能与网关那份
    打架。实机验证点：若客户端在本路由判「是否需要下载热更包」，按 crashlog
    再定形。
    """
    state.log_note("Index/update 请求（响应键名未取证，只回 {}）")
    return {}


def _first_squad_roster(d):
    """仅在普通 1-1 已胜、1-2 尚未胜的教学阶段同步编队所需的真实库存。"""
    raw = d.get("mission_with_user_info")
    rows = raw.values() if isinstance(raw, dict) else raw if isinstance(raw, list) else ()
    wins = {str(r.get("mission_id")) for r in rows
            if isinstance(r, dict) and str(r.get("mission_id")) in ("5", "6")
            and _career_int(r.get("win_counter")) > 0}
    if wins != {"5"}:
        return {}
    return {"gf_guide_roster": d.get("gun_with_user_info") or [],
            "gf_guide_contracts": _item_num(d, 1)}


@handler("Index/home")
def home(uid, req):
    """主界面数据（schema 取自 gfport 0137 样本，411KB）。

    手机端登录后必打；`{}` 会让 HomeController.RequestHomeDataHandler 在
    Badge.UpdateBadge 上空引用（crashlog 实证）。index_getmaillist 就是
    手机端的邮件列表数据源。
    """
    # 2026-12-20 成就回首页强制结算：先按官方阈值更新进度/完成ID，并把本次
    # 新完成成就奖励加入 mail.json；后面构造 index_getmaillist 时就会带上新信，
    # 客户端 RefreshRewardMail 才可在回主界面时立即弹出。
    try:
        import achievement_system as _ach
        _ach.on_home(uid)
    except (OSError, ValueError):
        # 成就算账失败不能把主界面打成 500；写日志便于真机诊断，保留既有 home。
        import traceback
        state.log_note("achievement home sync failed: " + traceback.format_exc()[-800:])
    _settle_mail_path()          # 卡琳娜每日复位 + 格琳娜每日答谢邮件
    settle_simulation_daily_now()  # 模拟作战票每日补到 12（_settle_mail_path 已含，留显式入口）
    settle_simulation_missions_now()  # 模拟作战 mission 行播种（缺 5235 行/trial uid 不写盘）
    settle_squad_skill_now()     # 到点的重装部队技能训练结算（F 组）
    settle_gun_upgrade_now()     # 到点的人形技能训练结算（批次1-4，upgrade_act_info）
    settle_datacell_now()        # 情报中心时钟对齐（G 组）
    from .shop import settle_monthly_cards_now, take_monthly_card2_delivery_now
    settle_monthly_cards_now()
    settle_sangvis_bp_now()      # 融合势能 603 按 7200s 恢复到 6
    settle_gun_collect_now()     # 图鉴收集串迁移（持有但未收集）
    settle_blackcard_mirror_now()  # user_info.blackCardPieces/Exchange 镜像
    settle_monthly_cards_now()   # 月卡每日权益（到期才写盘，幂等；复核 Index/home 挂接）
    ensure_battlepass_row_now()  # 换期后缺当期协议行 → 建行+快照基数（复核 3）
    settle_battlepass_pt_now()   # 同一入口同步 battlepass_pt_item["10606"] 镜像
    d = l1()
    # 妖精指令 / 机动装甲能源 / 四基础资源的时间恢复：有整周期到期才落盘，否则只读快照，
    # 避免 home 每次请求都写 2.2MB 的 L1（客户端 3 分钟一次心跳就会打 home）。
    if (_recovery_due(d, "user_info", "last_ssoc_change_time", _ssoc_interval())
            or _recovery_due(d, "user_record", "last_energy_recover_time", 3600)
            or _base_resource_due(d)):
        def _settle_all_res(x):
            return _settle_ssoc(x), _settle_energy(x), _settle_base_resources(x)

        ssoc, energy, base_res = state.mutate(_settle_all_res, "Index/home 资源自然恢复")
        d = l1()
    else:
        raw_u = d.get("user_info")
        u0 = raw_u if isinstance(raw_u, dict) else {}
        raw_rec = d.get("user_record")
        rec0 = raw_rec if isinstance(raw_rec, dict) else {}
        ssoc = (0, int(u0.get("last_ssoc_change_time") or 0))
        energy = (0, int(rec0.get("last_energy_recover_time") or 0))
        base_res = (0, 0, 0, 0)
    delivery = take_monthly_card2_delivery_now()
    base_res = tuple(n + delivery.get(k, 0) for k, n in zip(state.WALLET_KEYS, base_res))
    from .quest import _career_snapshot
    d, _, visible_mails = _career_snapshot()
    u = d.get("user_info")
    if not isinstance(u, dict):
        u = {}
    response = {
        "recover_mp": base_res[0], "recover_ammo": base_res[1],
        "recover_mre": base_res[2], "recover_part": base_res[3],
        "gem": int(u.get("gem", 0)),
        "all_favorup_gun": [],
        "all_favorup_sangvis": [],
        "last_favor_recover_time": int(u.get("last_favor_recover_time", 0)),
        "recover_ssoc": ssoc[0],
        "last_ssoc_change_time": ssoc[1],
        "recover_energy": energy[0],
        "last_energy_recover_time": energy[1],
        "kick": 0,
        "friend_messagelist": [],
        "friend_applylist": [],
        "squad_data_daily": d.get("squad_data_daily", []),
        # 电池红点只按**当前宿舍房间**判断（L1 记录最后访问的 dorm_id）；
        # 口径 = _bc_collectible，且必须是 int 本身（不是 1/0）：
        # RequestHomeData::SuccessJsonHandleData(0x2E9BDE8) 把 get_Int 写进
        # Data+0xB8，侧边栏显示该数值（FUSION_BATTERY_CONTRACT §5.1）。
        "build_coin_flag": _bc_collectible(d, _dorm_current_room(d)),
        "fetter_bounty_with_user": d.get("fetter_bounty_with_user", []),
        "is_bind": u.get("is_bind", "0"),
        # RequestHomeData::SuccessJsonHandleData(0x2E9BDE8)：
        #   career_quest_grade = {"<分组id>": "<当前档位id>"}（官方样本
        #   samples.json:248183；0x2e9d43c get_Keys + 0x2e9d554 Int32::Parse）。
        #   缺组会打 "CareerQuest list not exist id:0"（_log_full.txt:3890）。
        #   weekly 是 WeeklyQuestOverallInfo 行（不是 Index/Quest 的
        #   DailyQuestOverallInfo）；`{}` 会让 Badge.UpdateBadge →
        #   DailyQuestOverallInfo.get_DailyArr 对空串 Parse 抛 FormatException
        #   （crashlog 7342-7352）。
        "career_quest_grade": _career_grades(d),
        "weekly": _weekly_row(d, uid, _quest_period_ends(state.now())[1]),
        # 前线协议 pt：按当期口径下发（10606 = 当期 pt，见 _bp_pt_view），
        # 与 Battlepass/index、服务端 _bp_level 同口径，换期后等级从 0 起。
        "battlepass_pt_item": _bp_pt_view(d),
        "index_getmaillist": visible_mails,
        **_first_squad_roster(d),
        # 自律作战到期后，客户端的首页刷新要靠这份运行行判断“有到点任务”
        # 并发起 Automission/finishAutomission。此前只在 Index/index 和
        # Start/Finish 响应里带它，Index/home 不带：从战斗/其他页面回大厅
        # 时首页拿不到最新状态，直到进入作战列表才结算（2026-12-20 真机）。
        # 这里只回真实运行行，不提前删行/发奖；让客户端按正常协议结算，
        # 避免服务端私自清行后客户端无法展示结算面板。
        "auto_mission_act_info": d.get("auto_mission_act_info", []),
        "push_message_list": [],
    }
    from .shop import take_monthly_card2_delivery_now
    for key, amount in take_monthly_card2_delivery_now().items():
        response["recover_" + key] += amount
    return response


def _attendance_period(now=None):
    """当月签到表（M17.2 用户口径：按一个月的日期排，不再用 STC 的 4×7 档期）。

    一周 = 从当月 1 日起每 7 天一格块；块内第 1 天 = 100 核心、第 4 天 = 1000
    钻石、第 5 天 = 戒指（道具 7）、第 7 天 = **黑卡 ×3**（道具 43，宿舍-采购-黑卡
    兑换人形装扮用的那张；原先发的是真核面具 100297），其余天沿用原 STC 七天奖励
    （弹药/口粮/零件/装备/采购币/铁血币）。返回按日期升序的行列表，一行一天。

    now 可由事务传入同一个时间戳；缺省才读取 state.now()，避免锁外取表、
    锁内取时跨月后响应与发奖/记录错位（2026-12-25 复现）。"""
    first, last = _attendance_month(state.now() if now is None else now)
    start_time = first.strftime("%Y-%m-%d %H:%M:%S")
    end_time = last.strftime("%Y-%m-%d %H:%M:%S")
    rows = []
    for d in range(1, last.day + 1):
        row = {"day": str(d),
               "start_time": start_time,
               "end_time": end_time,
               "attendance_type": "1"}
        idx = ((d - 1) % 7) + 1          # 一周内的第几天（1..7）
        # 只放**非空**字段：客户端 AttendanceInfo..ctor 对 prize_id/gun_id 等
        # 走 Int64.Parse，给空串会抛 FormatException（M17 实证：整格空白）。
        if idx == 1:
            row["core"] = 100
        elif idx == 2:
            row["item_ids"] = "45-200"
        elif idx == 3:
            row["prize_id"] = 2702
        elif idx == 4:
            row["gem"] = 1000
        elif idx == 5:
            row["item_ids"] = "7-1"      # 戒指（5000 表 id=7 图标 Ring）
        elif idx == 6:
            row["item_ids"] = "41-30"
        elif idx == 7:
            row["item_ids"] = "43-3"     # 黑卡 ×3（5000 表 id=43 Skin_Exchange）
        rows.append(row)
    return rows


def _attendance_reward_int(value):
    """签到奖励数值 → int：保持旧 int(float(v or 0)) 截断口径，但非数字、
    非有限浮点（inf/'1e999'/nan）与溢出回 0，不抛 OverflowError/ValueError。"""
    try:
        f = float(value)
    except (TypeError, ValueError, OverflowError):
        return 0
    if not math.isfinite(f):
        return 0
    try:
        return int(f)
    except (TypeError, ValueError, OverflowError):
        return 0



def _grant_attendance(d, row):
    """发单格奖励；有 prize_id 时整包优先，缺包由事务中止。"""
    if not isinstance(row, dict):
        state.log_note("_grant_attendance: row=%s 坏行按空处理"
                       % type(row).__name__)
        row = {}
    from .common import _item_chunks, _prize_all_row
    pid = _attendance_reward_int(row.get("prize_id"))
    if pid:
        source = _prize_all_row(pid)
        if not isinstance(source, dict):
            raise ValueError("incomplete attendance prize %d" % pid)
        # 月签的整包奖励必须同时有协议付费点数和完整道具列。
        # 通用奖包允许忽略坏列，但月签不能半发后消耗当日领取资格。
        points = source.get("bp_pay")
        items = source.get("item_ids")
        if (not re.fullmatch(r"[1-9][0-9]{0,9}", str(points))
                or int(points) > 2147483647 or not isinstance(items, str)
                or not re.fullmatch(r"[1-9][0-9]{0,9}-[1-9][0-9]{0,9}"
                                    r"(?:[,|][1-9][0-9]{0,9}-[1-9][0-9]{0,9})*", items)
                or any(max(pair) > 2147483647 for pair in _item_chunks(items))):
            raise ValueError("incomplete attendance prize %d" % pid)
        got = _grant_prize(d, pid)
        if not got or any(isinstance(entry, dict) and "prize_missing" in entry for entry in got):
            raise ValueError("unavailable attendance prize %d" % pid)
        items = source.get("item_ids")
    else:
        items = row.get("item_ids")
        _grant_attendance_inline(d, row)
    if any(iid == 43 for iid, _ in _item_chunks(items)):
        from .social import _sync_blackcard_mirror
        _sync_blackcard_mirror(d)


def _grant_attendance_inline(d, row):
    wallet = {}
    for k in ("mp", "ammo", "mre", "part"):
        v = _attendance_reward_int(row.get(k))
        if v:
            wallet[k] = v
    if wallet:
        state.add_wallet(d, **wallet)
    res = {}
    for k in ("gem", "core"):
        v = _attendance_reward_int(row.get(k))
        if v:
            res[k] = v
    if res:
        state.add_res(d, **res)
    for tok in str(row.get("item_ids") or "").split(","):
        if "-" not in tok:
            continue
        iid, num = tok.split("-", 1)
        try:
            state.add_item(d, int(iid), int(num))
        except ValueError:
            pass
    # 行带 gun_id 时按普通新人形发一份（并入图鉴集合）。
    gid = _attendance_reward_int(row.get("gun_id"))
    if gid > 0:
        rows = d.get("gun_with_user_info")
        if not isinstance(rows, list):
            src = rows
            if isinstance(rows, dict):
                rows = [v for v in rows.values() if isinstance(v, dict)]
            else:
                rows = []
            d["gun_with_user_info"] = rows
            if src is not None:
                state.log_note("_grant_attendance: gun_with_user_info=%s 坏档"
                               "已归一为 list（%d 行）"
                               % (type(src).__name__, len(rows)))
        rows.append(_new_gun_row(d, gid))
        _gun_collect_add(d, gid)


def _attendance_all_rows():
    """STC attendance_info 全量行（4 档期 × 7 天 = 28，客户端签到窗是 4×7 网格）。"""
    import datetime
    rows = list(stc("attendance_info"))

    def key(r):
        try:
            s = int(datetime.datetime.strptime(
                str(r.get("start_time")), "%Y-%m-%d %H:%M:%S").timestamp())
        except Exception:
            s = 0
        return (s, int(r.get("day") or 0))

    rows.sort(key=key)
    return rows


def _attendance_date(ts):
    import datetime
    return (datetime.datetime(1970, 1, 1, tzinfo=datetime.timezone.utc)
            + datetime.timedelta(seconds=int(ts))).astimezone(
                datetime.timezone(datetime.timedelta(hours=8)))


def _attendance_month(ts):
    import calendar
    now = _attendance_date(ts)
    days = calendar.monthrange(now.year, now.month)[1]
    first = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    last = now.replace(day=days, hour=23, minute=59, second=59, microsecond=0)
    return first, last


def _attendance_has_seven_activity(d, rec):
    from .common import _seven_activity
    # 活动身份与补给结算共用服务器范围；旧月签锚点不是活动证据。
    return _seven_activity(rec) is not None or isinstance(d.get("seven_login_supply"), dict)


def _attendance_month_ctx(now=None):
    """北京时间口径的 (日界 epoch, 当月第几天, 当月 1 日 00:00 epoch)。"""
    now = int(state.now() if now is None else now)
    day_start = _bj_day_start(now)
    bj = _attendance_date(now)
    month_start = day_start - (bj.day - 1) * 86400
    return day_start, bj.day, month_start


def _attendance_safe_int(value, default=0):
    """签到 user_record 字段安全解析（ASCII 白名单，坏值/非有限浮点回 default）。"""
    return _attendance_whitelist_int(value, default)


_SPEND_POINT_RE = re.compile(
    r"^[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?$")


def _attendance_spend_point(rec):
    """校验 user_record.seven_spend_point 可被客户端 get_Double 解析。

    客户端 RequestAttendanceInfoHandle 在 user_record_up.get_Count()>=1 时
    会对 seven_spend_point 调 LitJson.JsonData::get_Double（VA 0x5c2bbc0）：
    JSON null/对象/数组走 InvalidCastException，空串/非数字串走
    Convert.ToDouble 的 FormatException。user_record_up 现在恒非空，旧档
    坏值不再被跳过，因此这里做可转 float 校验：数值/可转字符串保持原值
    （如 "777"/"222" 不重写），不可转回退 "0" 并留痕。
    返回 (值, 是否发生回退)。

    2026-12-23 复核：Python float() 比 C# Convert.ToDouble 宽（接受下划线
    "1_0"=10.0、Unicode 空白等），会接受客户端必然抛 FormatException 的
    "1_0" 原样下发。改为 ASCII 十进制/小数/指数白名单（可带首尾空白与正负号，
    与 C# NumberStyles.Float 同口径），下划线/NaN/Infinity/Unicode 数字一律
    按坏值回退 "0"。
    """
    raw = rec.get("seven_spend_point", "0") if isinstance(rec, dict) else "0"
    ok = False
    if isinstance(raw, bool) or raw is None:
        ok = False
    elif isinstance(raw, (int, float)):
        try:
            ok = math.isfinite(float(raw))
        except (TypeError, ValueError, OverflowError):
            ok = False
    elif isinstance(raw, str):
        s = raw.strip(" \t\r\n")
        if s and s.isascii() and _SPEND_POINT_RE.match(s):
            try:
                ok = math.isfinite(float(s))
            except (TypeError, ValueError, OverflowError):
                ok = False
    if ok:
        return raw, False
    return "0", True


def _attendance_month_update(rec, now=None):
    """返回 (当前月锚点, 是否重置进度)，无差异返回 None。"""
    if not isinstance(rec, dict):
        return None
    try:
        day_start, _date_no, month_start = _attendance_month_ctx(now)
    except (TypeError, ValueError, OverflowError):
        return None
    period = _attendance_stored_number(rec, "seven_period_start")
    count, _, claimed, _ = _attendance_claim_evidence(rec, day_start)
    if claimed >= month_start:
        # 锚点也参与旧 C+1 的解释；不能写入新锚点而把已认可的 N 重解释为 N-1。
        if (0 < period < month_start and count == 1
                and _attendance_stored_number(rec, "attendance_claim_day") == claimed):
            return month_start, False  # 首格不受 C+1 影响，替换已有旧锚点。
        return None
    if period == month_start:
        return (month_start, True) if claimed else None
    explicit = _attendance_stored_number(rec, "attendance_claim_day")
    old_anchor = (0 < period < month_start and _bj_day_start(period) == period
                  and _attendance_date(period).day == 1)
    if old_anchor and month_start <= explicit <= day_start:
        # 最早旧档只记领取日；仅当补回 C+1 锚点即能验证当月证据时旧值可迁移。
        projected = dict(rec, seven_period_start=str(month_start))
        if _attendance_claim_evidence(projected, day_start)[2] == explicit:
            return month_start, False
    if claimed or old_anchor or (0 < explicit < month_start and _bj_day_start(explicit) == explicit):
        # 归属确属旧月才清除；没有时标的高游标本身不足以证明归属。
        return month_start, True
    return None


def _attendance_month_reset_needed(rec, now=None):
    update = _attendance_month_update(rec, now)
    return update is not None and update[1]


def settle_attendance_month(d, now=None):
    """登录链跨月归一签到锚点和进度（幂等，无差异返回 0）。"""
    rec = d.get("user_record")
    if not isinstance(rec, dict) or rec.get("attendance_claim_ym"):
        return 0  # 新账用领取月归属，不把独立七日补给字段写成月签字段。
    update = _attendance_month_update(rec, now)
    if update is None:
        return 0
    month_start, reset = update
    if reset:
        rec['attendance_type1_day'] = '1'
        # 旧月归属已经确认：不能留下旧领取日/T，把归一后的 1 重新当成已领格。
        rec.pop('attendance_claim_day', None)
        rec.pop('attendance_type1_time', None)
        if not _attendance_has_seven_activity(d, rec):
            rec["seven_attendance_days"] = ""
    if not _attendance_has_seven_activity(d, rec):
        rec["seven_period_start"] = str(month_start)
        return 1
    return int(reset)


def settle_attendance_month_now():
    """登录链：跨月归一旧月签锚点；同一锁内取时、判断、提交。"""
    with state._lock:
        d = state.load()
        now = state.now()
        rec = d.get("user_record")
        if (not isinstance(rec, dict) or rec.get("attendance_claim_ym")
                or _attendance_month_update(rec, now) is None):
            return 0
        active = _attendance_has_seven_activity(d, rec)
        if active:
            # 有独立七日账时由登录投影解释旧月记录，不写旧月锚点。
            return 0
        return state.mutate(lambda current: settle_attendance_month(current, now),
                            "settleAttendanceMonth: 跨月签到进度归一")


def _attendance_stored_number(rec, key):
    value = rec.get(key)
    if value is None or value == "":
        return 0
    # 服务器时间不受客户端 Int32 限制；只对下发的时间做投影。
    from .common import _seven_uint
    number = _seven_uint(value, high=253402271999)
    return -1 if number is None else number


def _attendance_claim_evidence(rec, day_start):
    """登录迁移、投影和领取共用的 (N, T, 可信领取日, 领取月)。"""
    count, claimed, next_time = (_attendance_stored_number(rec, key) for key in
                                 ("attendance_type1_day", "attendance_claim_day", "attendance_type1_time"))
    marker = rec.get("attendance_claim_ym")
    # 旧档 T 是次日零点。先减一天再判月份，否则上月最后一次领取会占用本月第一格。
    if claimed == 0 and next_time > 86400:
        claimed = next_time - 86400
    blocked = max(0, count), max(0, next_time), 0, None
    if (count <= 0 or not 0 < claimed <= day_start or _bj_day_start(claimed) != claimed
            or next_time not in (0, claimed + 86400)):
        return blocked
    previous = _attendance_date(claimed)
    previous_ym = previous.strftime("%Y-%m")
    # 已验证的领取日 + 对应月首日锚点 + 未带新账月份，才识别为旧 C+1。
    legacy_month_start = claimed - (previous.day - 1) * 86400
    if (marker in (None, "") and _attendance_stored_number(rec, "seven_period_start") == legacy_month_start
            and 2 <= count <= previous.day + 1):
        count -= 1
    if count > previous.day or marker not in (None, "", previous_ym):
        return blocked
    return count, claimed + 86400, claimed, previous_ym


def _attendance_progress(rec, day_start, ym):
    """返回本月已领数 N、下次可签时间 T 和今日是否可领。只读，异常时保留证据。"""
    count, next_time, claimed, previous_ym = _attendance_claim_evidence(rec, day_start)
    if claimed:
        return (count, next_time, claimed < day_start) if previous_ym == ym else (0, next_time, True)
    if (count in (0, 1) and all(_attendance_stored_number(rec, key) == 0 for key in
                                 ("attendance_claim_day", "attendance_type1_time"))
            and _attendance_stored_number(rec, "attendance_type1_day") in (0, 1)
            and rec.get("attendance_claim_ym") in (None, "")):
        return 0, 0, True
    return count, next_time, False


def _attendance_display_day(count, days, next_time, end):
    """506 勾选 d < P 或 (T > E 且 P == 1)。P 仅用于响应，永不写进 L1。"""
    if count <= 0:
        return 0
    if count >= days and next_time > end:
        return 1
    # 仅异常满格且缺少跨月 T 时用 D+1，保留全勾而不伪造下次可签时间。
    return min(count, days) + 1


def prepare_attendance_login(text):
    """仅投影登录回包的 P/T，不改缓存原文或存档，不提前签入。"""
    data = json.loads(text)
    rec = data.get("user_record")
    if not isinstance(rec, dict):
        rec = data["user_record"] = {}
    day_start = _bj_day_start(state.now())
    first, last = _attendance_month(day_start)
    count, next_time, _ = _attendance_progress(rec, day_start, first.strftime("%Y-%m"))
    cursor, wire_time = _attendance_wire_progress(count, last.day, next_time, int(last.timestamp()))
    # 506 登录仍以 Int32 读取已经下线的 type2 时间，不能透传服务端原值。
    type2 = rec.get("attendance_type2_time")
    try:
        type2_time = _attendance_wire_time(int(type2))
    except (TypeError, ValueError, OverflowError):
        type2_time = 0
    from .common import _seven_uint
    # 分别校验两个键：禁用/不完整的活动也不能透传坏类型。只保留旧档的数字字符串形态。
    for key, high in (("seven_type", 2147483647), ("seven_start_time", 253402271999)):
        raw = rec.get(key)
        value = _attendance_wire_time(_seven_uint(raw, high=high) or 0)
        rec[key] = str(value) if isinstance(raw, str) and _seven_uint(raw, high=high) is not None else value
    for key, value in (("attendance_type1_day", cursor), ("attendance_type1_time", wire_time),
                       ("attendance_type2_time", type2_time)):
        rec[key] = value if type(rec.get(key)) is int else str(value)
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"))


def _attendance_wire_time(value):
    return min(max(0, value), (1 << 31) - 1)


def _attendance_wire_progress(count, days, next_time, end):
    # 旧端用实际收到的 T 判断跨月。截断后条件不成立时用 D+1 表示全勾。
    wire_time = _attendance_wire_time(next_time)
    return _attendance_display_day(count, days, wire_time, end), wire_time


@handler("Index/attendance")
def attendance(uid, req):
    """每日签到（M17 真数据版）。

    原生回调从顶层 attendance_typeN 数组逐行建格，进度另读顶层 attendantN 对象。

    领取语义：当日首次调用发放本月累计进度的下一格，断签不跳格，
    并把 user_record.attendance_type1_time 推到次日 00:00（北京）——客户端
    Data::NeedsAttendance 用它判"当天是否还需要弹签到窗"，所以当天只弹一次。
    活动签到（type2）按用户要求下线，回空列表。"""
    from .battle_settle import _settle_seven_login_now
    from .common import _seven_activity

    class _Unchanged(Exception):
        pass

    def apply(d):
        # 同一锁/同一服务器时间用于月表、资格、奖励及响应游标。
        now = state.now()
        day_start = _bj_day_start(now)
        first, last = _attendance_month(now)
        ym = first.strftime("%Y-%m")
        rows = _attendance_period(now)
        rec = d.get("user_record")
        if not isinstance(rec, dict):
            rec = {}
        has_seven = _attendance_has_seven_activity(d, rec)
        count, next_time, eligible = _attendance_progress(rec, day_start, ym)
        signed = 0
        if eligible and count < len(rows):
            _grant_attendance(d, rows[count])
            count += 1
            signed = count
            next_time = day_start + 86400
            rec.update(attendance_type1_day=str(count), attendance_claim_day=str(day_start),
                       attendance_claim_ym=ym, attendance_type1_time=str(next_time),
                       attendance_type2_time=str(next_time))
            d["user_record"] = rec
        cursor, wire_time = _attendance_wire_progress(count, len(rows), next_time, int(last.timestamp()))
        snap = (signed, cursor, wire_time, rows, dict(rec), has_seven)
        if not signed:
            raise _Unchanged(snap)  # 无领取，不触发 state.mutate 的无条件保存。
        return snap

    with state._lock:
        try:
            snap = state.mutate(apply, "Index/attendance")
        except _Unchanged as exc:
            snap = exc.args[0]
        signed, cursor, next_time, all_rows, rec_now, has_seven = snap
        if has_seven:
            # 独立补给也可从签到页补办；月签发奖失败时不触碰补给账。
            _settle_seven_login_now()
            current = state.load().get("user_record")
            if isinstance(current, dict):
                rec_now = current
    if signed:
        state.log_note("Index/attendance granted day=%d" % signed)
    seven_type = _attendance_whitelist_int(rec_now.get("seven_type"), 3)
    activity = _seven_activity(rec_now)
    seven_start_time = (_attendance_wire_time(activity[1]) if activity else
                        _attendance_whitelist_int(
                            rec_now.get("seven_start_time" if has_seven else "seven_period_start"),
                            _attendance_whitelist_int(rec_now.get("seven_start_time"), 1641484800)))
    seven_attendance_days = str(rec_now.get("seven_attendance_days") or "")
    seven_spend_point, spend_point_bad = _attendance_spend_point(rec_now)
    if spend_point_bad:
        state.log_note("Index/attendance seven_spend_point=%s 非数字，回退 '0'"
                       % _safe_log_repr(rec_now.get("seven_spend_point")))
    # 形状（既有 RequestAttendanceInfoHandle 契约）：
    #   attendance_typeN  = LIST，逐项 → new AttendanceInfo(项)
    #   attendantN        = **DICT**（顶层，未加 Contains 保护被直接 get_Item
    #                       → 回数组会抛 "Instance of JsonData is not a dictionary"
    #                       把整个处理器打断 = 格子全空，M17 实证）
    #   项内键 = day/start_time/end_time/attendance_type/[prize_id]，与 STC 列同名。
    # seven_* 属于七日补给，不能用月签日期覆盖活动起点和登录天数。
    # 活动签到（期间限定，attendance_type2）按用户要求**下线**：回空列表，客户端
    #   的 type2 分支有 Count>=1 保护 → 不构造、左侧"活动签到"入口也随之消失。
    user_record_up = {
        "seven_type": seven_type,
        "seven_start_time": seven_start_time,
        "seven_spend_point": seven_spend_point,
        "seven_attendance_days": seven_attendance_days,
    }
    return {"gf_signed_day": signed,
            "attendance_info": all_rows, "seven_attendance_info": [],
            "list": all_rows, "listAttendanceInfo": all_rows,
            "user_record_up": user_record_up,
            **user_record_up,
            "attendance_type1": all_rows,
            "attendant1": {"attendance_type1_day": cursor,
                           "attendance_type1_time": _attendance_wire_time(next_time)},
            "attendance_type2": [],
            "attendant2": {}}


@handler("Fetter/orgInfo")
def fetter_org_info(uid, req):
    """羁绊/组织信息：L1 里同名块直出。"""
    d = l1()
    # 关于 org_info_with_user（据点总览 → 内部一览 的入口门槛）：
    # MotherBaseController::OnOrgMapClicked（VA 0x374ac08）先查
    # GameData.dicOrganizationStaffInfo（GameData+0x660），key 不存在就只发一次
    # RequestFetterGetOrgInfo 然后 return，**不加载界面**。
    # 2026-11-11 实测：服务端构造这个键（数组里放 {user_id,max_gun,max_fairy,
    # max_squad,max_sangvis,npc}）会被客户端 SuccessJsonHandleData 在
    # LitJson.JsonData.get_Item 抛
    #   InvalidOperationException: Instance of JsonData is not a dictionary
    # npc 放 [1] 和放 [] 都抛，说明它期望的形状与按字段名推测的不同（不是
    # 「npc 元素类型错」这种局部问题）。在反汇编出真实形状之前**不构造**，
    # 只透传 L1 里已有的值，避免每次 orgInfo 响应都污染客户端日志。
    # 图鉴入口（IllustratedBook/.../Btn_OrgMap → GotoScene(10101)）不查这个字典，
    # 是进入内部一览的可用路径。
    resp = {
        "fetter_with_user": d.get("fetter_with_user", []),
        "fetter_story_with_user": d.get("fetter_story_with_user", []),
        "fetter_bounty_with_user": d.get("fetter_bounty_with_user", []),
        "org_bounty_with_user": _org_bounty_claimed(d),
        "org_department_info": d.get("org_department_info", []),
    }
    if d.get("org_info_with_user"):
        resp["org_info_with_user"] = d["org_info_with_user"]
    return resp

_PRIVATE_L1_KEYS = frozenset({
    "_career_quests", "_target_train", "_manual_read", "_gf_bingo", "_gf_bikini_vote",
    "_gf_rogue_card", "gf_zlsr", "_gf_breakout", "gf_ct", "gf_event_run", "va11_reward_steps",
    "_achievement_meta", "main_quest_mailed", "quest_progress", "_build_pending", "_equip_build_pending",
    "_fairy_build_pending", "_factory_retired", "_equip_rescue_ts", "battlepass_pt_base",
    "_squad_guide_paid", "_quick_develop_paid",
    "attendance_claim_day", "attendance_claim_ym", "_mall_purchases", "_explore_mall_month",
    "_monthlycard2_pending_days", "_monthlycard2_base_pending", "_monthlycard_held_days",
    "_bp_wallet_revision",
    "_gf_first_recharge", "_gf_theater", "theater_vote",
})


def _strip_private_l1(d):
    """只清理解析后的响应副本。嵌套副本同样按键处理，奖包的 user_exp 仍公开。"""
    changed = False
    pending = [d]
    while pending:
        node = pending.pop()
        if isinstance(node, list):
            pending.extend(node)
        elif isinstance(node, dict):
            for key in node.keys() & _PRIVATE_L1_KEYS:
                del node[key]
                changed = True
            user = node.get("user_info")
            if isinstance(user, dict) and "user_exp" in user:
                del user["user_exp"]
                changed = True
            pending.extend(node.values())
    return changed


def _login_cache_data(d):
    """同一份登录副本生成公开缓存，另返本次活动、签到所需原值。"""
    from .common import migrate_buggy_commander_experience
    # 首页成就结算晚于登录。只在副本上修正可确定的旧经验。
    migrate_buggy_commander_experience(d)
    inputs = {k: d[k] for k in ("_gf_breakout", "gf_ct") if k in d}
    rec = d.get("user_record")
    claims = ({k: rec[k] for k in ("attendance_claim_day", "attendance_claim_ym") if k in rec}
              if isinstance(rec, dict) else {})
    # 旧档可能只有累计积分，尚无当期行和基数。可选投影失败也须保留当期口径。
    seasonal = ("battlepass_pt_base" in d or "battlepass_pt_item" in d
                or any(isinstance(row, dict) and str(row.get("item_id")) == "10606"
                       for row in d.get("item_with_user_info") or []))
    if seasonal:
        _login_battlepass_points(d)
    from .explore import _theater_login
    from .shop import _project_sangvis_chips
    theater = "_gf_theater" in d
    _theater_login(d)
    _project_sangvis_chips(d)
    _strip_private_l1(d)
    if claims:
        inputs["user_record"] = {**rec, **claims}
    return inputs, seasonal or bool(inputs) or theater


def _login_raw_projection(d):
    """登录响应原文副本：套用非协议投影，但保留协议内部键供后续唯一一次投影。

    `load_l1_text(for_projection=True)` 需要返回仍带 battlepass_pt_base /
    _battlepass_pt_closed 等内部证据的原文，否则后续
    patch_battlepass_pt_login_text / prepare_battlepass_login 无法区分手选期、
    结期冻结和基数，会把当期 pt 重算成 0。公开缓存仍走 `_login_cache_data`
    完全清理后的副本，不放回任何内部键。
    """
    from .common import migrate_buggy_commander_experience
    from .explore import _theater_login
    from .shop import _project_sangvis_chips
    migrate_buggy_commander_experience(d)
    _theater_login(d)
    _project_sangvis_chips(d)
    return d


def _login_public_data(text, *, battlepass=False):
    d = json.loads(text)
    if not isinstance(d, dict):
        raise ValueError("invalid login projection")
    if battlepass or "battlepass_pt_base" in d:
        _login_battlepass_points(d)
    if "_gf_theater" in d:
        from .explore import _theater_login
        _theater_login(d)
    _strip_private_l1(d)
    record = d.get("user_record")
    if isinstance(record, dict):
        record["function_unlock"] = str(record.get("function_unlock") or "")
    d.setdefault("targettrain_collect_user_info", [])
    return d


def _login_battlepass_points(d):
    """506 从背包和协议读同一物品。剥离当期基数之前，先把两处都投影成当期总值。"""
    from .shop import _BP_CLOSED_PT, _BP_OPENING, _BP_TEMP_BASE, _BP_SELECTED_LIVE, _MONTHCARD_HELD
    view = d["battlepass_pt_item"] = _bp_pt_view(d)
    for key in (_BP_TEMP_BASE, _BP_CLOSED_PT, _BP_OPENING, _BP_SELECTED_LIVE, _MONTHCARD_HELD,
                'battle_defeat_pending', '_battle_terminal_loss', '_bp_wallet_revision'):
        d.pop(key, None)
    amount = view["10606"]
    items = d.get("item_with_user_info")
    if isinstance(items, list):
        found = False
        visible = []
        for it in items:
            if isinstance(it, dict) and state._normalize_item_id(it.get("item_id")) == "10606":
                if found:
                    continue
                it = dict(it, item_id="10606", number=amount)
                found = True
            visible.append(it)
        d["item_with_user_info"] = visible
        if not found and int(amount) > 0:
            # 仅补登录副本；不改变服务端全局余额或建行基数。
            visible.append({"id": state.next_id(d, "item_with_user_info"), "item_id": "10606",
                            "number": amount, "last_recover_time": "0"})


def prepare_battlepass_login(text):
    d = _login_public_data(text, battlepass=True)
    return json.dumps(d, ensure_ascii=False, separators=(",", ":"))


def prepare_adjutant_login(text):
    """Supply a roster-based default only when the user has no saved selection."""
    import json
    d = json.loads(text)
    multi = d.get("user_adjutant_multi") or {}
    rec = d.get("user_record") or {}
    if multi.get("single") or multi.get("combined") or rec.get("adjutant_multi") or rec.get("adjutant"):
        return text
    guns = [g for g in d.get("gun_with_user_info") or [] if isinstance(g, dict)
            and str(g.get("gun_id")).isascii() and str(g.get("gun_id")).isdigit() and int(g["gun_id"]) > 0]
    if not guns:
        return text
    gun = min(guns, key=lambda g:(str(g.get("team_id"))!="1",str(g.get("location"))!="1"))
    row = dict(index="0",target_type="1",target_id=str(gun["gun_id"]),skin_id=str(gun.get("skin") or 0),
               is_sexy="0",mod=str(gun.get("if_modification") or 0),background="0",adjutant_skin="0")
    d["user_adjutant_multi"] = {"single":[row],"combined":[]}
    return json.dumps(d,ensure_ascii=False,separators=(",",":"))
