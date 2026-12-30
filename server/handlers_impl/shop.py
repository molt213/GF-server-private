"""shop.py：商城/商店/养成设施域——原文搬运自 server/handlers.py 的分节「部门悬赏领取/商城/商城购买/拆解·内核商店/芯片（S8）/后勤（写）/5068 公式池/建筑升级（S9）/组件强化（含 Gun memoir 子段）」；_item_chunks/_ensure_plain_ack/_stc_rows 定义上提 .common，跨域符号一律从 .common 取用。"""
import json
import logging
import math
import os
import random
import re
import struct
import sys
import time
from contextvars import ContextVar
from functools import wraps

import state
from .common import _rb_tick

from .common import l1, stc, handler, ui, _cache, _lock, _item_chunks, _ensure_plain_ack, _stc_rows, _stc_zip_rows, _package, _grant_package, _prize_package, _merge_package, _game_config_str, _game_config_int, _quest_tick, BP_PRICE_FILE, BP_REWARD_FILE, BP_UNLOCK_ITEM, BP_PT_ITEM, MAX_COST_FILE, PRODUCTS_FILE, STC_DIR
from .common import (
    _PKG_KEYS, MALL_SAMPLE_FILE, MALL_KEEP_TOKEN_FILE, MALL_AB_FILE,
    MALL_GEM_TARGET_CLS, PRIZE_FILE, _new_gun_row,
    _gun_collect_add, _int_csv, _uniform_ids,
    _item_num, _grant_prize, _prize_all_row, _package_has_content,
    _scale_prize_package, _bj_day_start, sync_battlepass_pt_item,
    _pkg_vehicle_component_ids, _pkg_has_multi_pool, _package_has_grantable_content,
    _positive_package_id, _prize_for_grant, _grant_prize_assets, _request_uint,
)


# ---------------------------------------------------------------- 部门悬赏领取
#
# 客户端契约（2026-11-10 在运行中的客户端上 dump libil2cpp 后反汇编：
# RequestFetterReceiveOrgBounty::SuccessJsonHandleData VA 0x2b20df8、
# RequestFetterReceiveOrgBountyAll::SuccessJsonHandleData VA 0x2b214c0）：
#   · receiveOrgBounty：先读 status（==1 才成功），再读 prize；prize 是
#     **单个 package 对象**，必须含 id（5114 行 id，客户端用
#     get_Item('id').get_Long 取，无 Contains 守卫）与奖励字段；随后客户端
#     调 Package.GetPackage(prize, 'fetter') 弹奖励框。'fetter' 是
#     Package::GetPackage 的 **source 参数**，不是响应键（keyscan 把这次
#     get_Item 误记成了响应键）。
#   · receiveAllOrgBounty：status == 1 时客户端**直接 return**（不弹奖励）；
#     status != 1（或缺键）才把整个响应当 Package 构造，再
#     GetPackage(response, 'fetterOrg')，然后遍历 get_org_bounty_ids 逐个
#     get_Int 更新本地列表。'fetterOrg' 同样只是 source 参数。所以成功响应
#     必须是 status=0 + 顶层 package 字段 + get_org_bounty_ids。
#
# 5114 列序（typed_inventory.v2.tsv:81476）：id / org_id / reward / quantity /
# organization_level。quantity = 该行奖励的发放份数（ask 的 quantityVerdict
# 已论证）；可叠乘量走 _scale_package 放大，唯一物（家具/枪/装备/妖精/制服）
# 只发 1 份——本服家具按 furniture_id 唯一且重复会分解（handlers.py:1718-1740），
# 未实机验证前不按份数复制家具。
ORG_BOUNTY_TABLE_ID = 5114
ORG_BOUNTY_MAX_QTY = 9999


def _org_bounty_table():
    """5114 行 → {str(id): {id,org_id,reward,quantity,organization_level}}。"""
    out = {}
    for row in _stc_zip_rows(ORG_BOUNTY_TABLE_ID):
        if not isinstance(row, dict):
            continue
        try:
            rid = int(row.get("id") or 0)
            org = int(row.get("org_id") or 0)
            reward = int(row.get("reward") or 0)
            qty = int(row.get("quantity") or 1)
            lv = int(row.get("organization_level") or 0)
        except (TypeError, ValueError):
            continue
        if rid <= 0 or org <= 0:
            continue
        out[str(rid)] = {"id": rid, "org_id": org, "reward": reward,
                         "quantity": max(1, min(qty, ORG_BOUNTY_MAX_QTY)),
                         "organization_level": lv}
    return out


def _org_bounty_user_row(d, bounty_id):
    """L1 org_bounty_with_user 里 org_bounty_id == bounty_id 的行。"""
    for row in d.get("org_bounty_with_user") or []:
        if isinstance(row, dict) and str(row.get("org_bounty_id")) == str(bounty_id):
            return row
    return None


def _org_bounty_claimed(d):
    """只回 get_time != 0 的行——客户端把「出现过的行」一律当已领取。

    2026-11-11 反汇编实证：GameData::ReadUserInfo（VA 0x210c6d4）在
    0x211cc4c 无条件 List<int>.Add(listOrgRewardReceived, org_bounty_id)，
    RequestFetterBaseInfo::SuccessJsonHandleData（VA 0x2b1cdac）同样；
    两处都**不读 get_time**（整个 .so 元数据里没有代码引用该键）。
    OrganizationSkillsRewardController::InitRewardList（0x2770380）逐行
    listOrgRewardReceived.Contains(5114.id) 决定 received。所以下发全量 123 行
    会让每个等级都判成已领；只下发已领行才会让未领等级出现「领取」按钮。
    L1 本体不动（领奖逻辑仍要按 org_bounty_id 找到未领行）。
    """
    return [r for r in (d.get("org_bounty_with_user") or [])
            if isinstance(r, dict) and str(r.get("get_time") or "0") != "0"]


def _org_department_level(d, org_id):
    """L1 org_department_info 里该部门的当前等级；查不到回 0。"""
    for row in d.get("org_department_info") or []:
        if not isinstance(row, dict):
            continue
        if str(row.get("department_id")) != str(org_id):
            continue
        try:
            return int(row.get("level") or 0)
        except (TypeError, ValueError):
            return 0
    return 0


def _org_bounty_eligible(d, info):
    """等级校验：L1 部门等级已知时只发 organization_level <= 当前等级 的行。"""
    cur = _org_department_level(d, info["org_id"])
    return cur <= 0 or info["organization_level"] <= cur


def _grant_org_bounty_reward(d, prize_id, quantity):
    """发一条 5114 奖励，返回用于响应展示的 package。

    quantity = 发放份数：资源/core/gem/道具串等可叠乘量用 _scale_package
    放大；家具等唯一物保持 1 份（见上方注释）。5079 无行时退回 _grant_prize。
    """
    qty = max(1, min(int(quantity or 1), ORG_BOUNTY_MAX_QTY))
    pkg = _scale_package(_prize_package(prize_id), qty)
    if (any(pkg.get(k) for k in _PKG_KEYS)
            or pkg.get("commander_uniform") or pkg.get("equips")):
        _grant_package(d, pkg)
    else:
        _grant_prize(d, prize_id, qty)
    return pkg


@handler("Fetter/receiveOrgBounty")
def fetter_receive_org_bounty(uid, req):
    """领取单个部门悬赏（请求 {"id": 5114 行 id}）。"""
    # 客户端实际发的键名在旧日志里是 department_id/level（见 requests.log 的兜底行），
    # 单条领取没抓到过真实样本，所以三个常见写法都兼容。
    raw = req.get("id")
    if raw in (None, "", 0, "0"):
        raw = req.get("bounty_id")
    if raw in (None, "", 0, "0"):
        raw = req.get("org_bounty_id")
    try:
        bounty_id = int(raw or 0)
    except (TypeError, ValueError):
        bounty_id = 0
    if bounty_id <= 0:
        return {"status": 0}
    info = _org_bounty_table().get(str(bounty_id))
    if info is None:
        state.log_note("Fetter/receiveOrgBounty 未知 id=%s" % bounty_id)
        return {"status": 0}

    def apply(d):
        row = _org_bounty_user_row(d, bounty_id)
        if row is None or str(row.get("get_time") or "0") != "0":
            return None
        if not _org_bounty_eligible(d, info):
            return None
        pkg = _grant_org_bounty_reward(d, info["reward"], info["quantity"])
        pkg["id"] = bounty_id
        row["get_time"] = str(state.now())
        # 顶层 id/fetter 是 keyscan 口径（客户端实际只读 status/prize）；
        # 多给两个 org 块供兜底，形状与 Fetter/orgInfo 同名键一致。
        return {"status": 1, "prize": pkg, "id": bounty_id,
                "fetter": d.get("fetter_with_user", []),
                "org_bounty_with_user": _org_bounty_claimed(d),
                "org_department_info": d.get("org_department_info", [])}

    resp = state.mutate(apply, "Fetter/receiveOrgBounty id=%d" % bounty_id)
    if resp is None:
        state.log_note("Fetter/receiveOrgBounty 拒绝 id=%d（不存在/已领/等级不足）"
                       % bounty_id)
        return {"status": 0}
    state.log_note("Fetter/receiveOrgBounty id=%d reward=%d qty=%d ok"
                   % (bounty_id, info["reward"], info["quantity"]))
    return resp


@handler("Fetter/receiveAllOrgBounty")
def fetter_receive_all_org_bounty(uid, req):
    """一键领取某部门当前等级内全部悬赏（请求 {"id":101-108,"lev":N}）。

    只处理 L1 已存在的行（当前 123 行；5114 比它多 5 行正好是下一级），
    不自动补行。响应把本次发的奖励合并成一个 package，另带
    get_org_bounty_ids；status=0 才能让客户端走奖励弹框（见上方契约）。
    """
    # 实机抓到客户端发的是 {"department_id":104,"level":0}（requests.log 旧兜底行），
    # 与类型字段名 id/lev 不同，两种都接受。
    raw = req.get("id")
    if raw in (None, "", 0, "0"):
        raw = req.get("department_id")
    try:
        dept_id = int(raw or 0)
    except (TypeError, ValueError):
        dept_id = 0
    raw = req.get("lev")
    if raw in (None, ""):
        raw = req.get("level")
    try:
        lev = int(raw or 0)
    except (TypeError, ValueError):
        lev = 0
    if dept_id <= 0:
        return {"status": 1, "get_org_bounty_ids": []}

    def apply(d):
        dept_lv = _org_department_level(d, dept_id)
        limit = lev if lev > 0 else dept_lv
        if dept_lv > 0 and limit > 0:
            limit = min(limit, dept_lv)
        agg = _package()
        # receiveAll 的客户端路径是 `new Package(response)` 再
        # GetPackage('fetterOrg')，先把 _empty_package 的构造器键集补齐
        # （guns/equips/fairys/gun_with_user_id/...），再叠发奖字段。
        agg.update(_empty_package())
        got_ids = []
        for info in sorted(_org_bounty_table().values(),
                           key=lambda x: (x["organization_level"], x["id"])):
            if info["org_id"] != dept_id:
                continue
            if limit > 0 and info["organization_level"] > limit:
                continue
            row = _org_bounty_user_row(d, info["id"])
            if row is None or str(row.get("get_time") or "0") != "0":
                continue
            pkg = _grant_org_bounty_reward(d, info["reward"], info["quantity"])
            _merge_package(agg, pkg)
            row["get_time"] = str(state.now())
            got_ids.append(info["id"])
        if not got_ids:
            return None
        return agg, got_ids

    res = state.mutate(apply, "Fetter/receiveAllOrgBounty dept=%d lev=%d"
                             % (dept_id, lev))
    if res is None:
        state.log_note("Fetter/receiveAllOrgBounty 无可领 dept=%d lev=%d"
                       % (dept_id, lev))
        return {"status": 1, "get_org_bounty_ids": []}
    agg, got_ids = res
    state.log_note("Fetter/receiveAllOrgBounty dept=%d -> %s"
                   % (dept_id, got_ids))
    resp = dict(agg)
    # status 必须 !=1：客户端 receiveAll 的 status==1 分支直接 return。
    resp["status"] = 0
    resp["get_org_bounty_ids"] = got_ids
    return resp


def _fetter_bounty_row(d, bounty_id):
    """L1 fetter_bounty_with_user 里 fetter_bounty_id == bounty_id 的行。"""
    for row in _rows_of(d, "fetter_bounty_with_user"):
        if str(row.get("fetter_bounty_id")) == str(bounty_id):
            return row
    return None


@handler("Fetter/receiveBounty")
def fetter_receive_bounty(uid, req):
    """领取单条羁绊悬赏。

    信封：**明文 ack**——客户端 RequestFetterReceiveBounty::SuccessHandleData
    （midx 109613 / meta 95713）走 WWW::get_text → CheckONE，只认 "[]"，
    解析不了响应体；故 handler 必须 return []，且路由需登记进
    server/gfserver.py 的 PLAIN_ACK_ROUTES（gfserver.py:926-…；dispatch 分支
    gfserver.py:2826-2833），否则会按 '#'+gzip 下发 → 弹「程序运行错误」。
    写法照抄 Gun/offSpecialEffect（handlers.py:3047-3063）。
    请求键：**无法确认**——keyscan 109612 --all 只输出
    '== method 109612 va=0x35b0f24 size=0xa8'，lit_slot --scan 109612/109611
    均零字面量。按 Fetter/receiveOrgBounty（handlers.py:4518-4531）的宽容
    策略依次试 fetter_bounty_id / bounty_id / id，取不到就只回 ack。
    响应键：无（明文 []）。
    状态：.tmp/dev/l1.json 的 fetter_bounty_with_user 共 37 行，形状
    {id,user_id,fetter_bounty_id,value,is_received}，当前 37 行 is_received
    全为 '1'；这里把命中行的 is_received 置 '1'（幂等）。
    发奖：fetter_bounty 奖励表 id 未反汇编出来（本 ask 只给了 org 侧 5114 表），
    未确定前**不发奖**，只落领取标记——客户端不解析响应体，不会报错。
    """
    raw = req.get("fetter_bounty_id")
    if raw in (None, "", 0, "0"):
        raw = req.get("bounty_id")
    if raw in (None, "", 0, "0"):
        raw = req.get("id")
    try:
        bounty_id = int(raw or 0)
    except (TypeError, ValueError):
        bounty_id = 0
    if bounty_id <= 0:
        return []

    def apply(d):
        row = _fetter_bounty_row(d, bounty_id)
        if row is None:
            return None
        if str(row.get("is_received") or "0") == "1":
            return "exists"
        row["is_received"] = "1"
        return "set"

    res = state.mutate(apply, "Fetter/receiveBounty id=%d" % bounty_id)
    if res is None:
        state.log_note("Fetter/receiveBounty 未知 fetter_bounty_id=%d" % bounty_id)
    else:
        state.log_note("Fetter/receiveBounty id=%d -> %s" % (bounty_id, res))
    # 明文 ack：客户端 CheckONE 只认 "[]"（见 docstring），不能带别的键
    return []


# ---------------------------------------------------------------- 商城

MAX_LIMIT_KEYS = ("maxequip", "maxgun", "maxteam", "max_build_slot",
                  "max_equip_build_slot", "max_fix_slot", "maxdorm",
                  "max_gun_preset", "max_fairy", "max_upgrade_slot",
                  "max_sangvis")

# max_limit 的**上限口径**（官方实抓样本 samples.json Mall/staticTables）。
# 根因（2026-10-24 反汇编 InitConstructionGoodsData VA 0x3807f68 定案）：
# 客户端把 staticTables 下发的 max_limit 存进 MallData 静态字段，然后每种
# ConstructionType 的可买判定是 `current >= cap → 整个不建`（如
# 0x038080b4-0x038080c0 ldr w8,[static+0x20]; cmp w19,w8; b.ge skip）。
# 官方 max_limit 是上限（maxgun=1200/maxequip=1500/maxdorm=14/...）；旧代码
# 原样回 user_info 的当前值 → current>=cap 恒真 → 基建页四样全被滤光。
# 上限值同时是 Mall/gemToMax 的服务端扣费上限（与客户端显示同口径）。
MAX_LIMIT_CAPS = {
    "maxgun": "1200", "maxequip": "1500", "maxteam": "14",
    "max_build_slot": "16", "max_equip_build_slot": "16",
    "max_fix_slot": "8", "maxdorm": "14", "max_gun_preset": "6",
    "max_fairy": "500", "max_upgrade_slot": "4", "max_sangvis": "500",
}

# ConstructionType 枚举 → user_info 字段（typed_inventory.v2.tsv :48657-48667：
# maxGun=1 maxEquip=2 maxTeam=3 maxBuildSlot=4 maxFixSlot=5 maxEquipBuildSlot=6
# maxDorm=7 maxTeamRecord=8 maxFairy=9 maxUpgradeSlot=10 maxSangvisSlot=11）
GEM_TO_MAX_FIELDS = {
    1: "maxgun", 2: "maxequip", 3: "maxteam", 4: "max_build_slot",
    5: "max_fix_slot", 6: "max_equip_build_slot", 7: "maxdorm",
    8: "max_gun_preset", 9: "max_fairy", 10: "max_upgrade_slot",
    11: "max_sangvis",
}


def _mall_ab_policy():
    """诊断：按 classification 分臂的换算策略（data/_mall_ab.json）。

    形如 {"1001": "gem", "1002": "both", "1003": "keep", "default": "gem"}。
    用于二分「客户端到底看哪个字段决定活动页在不在」——文件缺失时 default=gem。
    """
    try:
        with open(MALL_AB_FILE, encoding="utf-8") as f:
            return json.load(f)
    except OSError:
        return {}


def _gem_convert(r):
    """把「活动」页的代币价商品改写成钻石价并搬进「礼包 → 特惠礼包」（用户要求，2026-10-08）。

    活动页（classification 1001~1008）的商品原本 pay_type=1 + itemprice=
    "道具id-数量"（真核面具/蚀心面具/各种活动代币），玩家在本地移植拿不到这些代币。
    这里把价格 1:1 折成钻石：数量 → gemprice，pay_type/itemprice 清 0。

    客户端价格显示走 gemprice（MallGood 解析 + MallGoodController.SetGemPriceText，
    与 5001~5004「消耗品」页同口径），且 MallTopController 顶栏那排货币条是
    **按当前页商品的价格货币生成的**（MallController.UpdateMallTopItemInfo(type)
    → 每件货币建一个 MallItemIconController）——代币价清空后顶栏那堆货币自动消失，
    只剩右上角钻石数（礼包页实测就是这样）。

    **必须同时改 classification_id**：客户端的「活动」页是**按货币分子页**的
    （真核面具/勋章兑换/零态潮汐…，每页一种代币），2026-10-08 实机二分：
      · 只把 cls 1001 改成钻石价 → 该子页（真核面具）从导航栏消失，其余子页仍在；
      · 全量改钻石价 → 整个「活动」页从导航栏消失，且点进去 OnClickExchange 死循环
        （子页列表为空，客户端反复点下一个）；
      · 保留代币价再加 gemprice（both 臂）→ 子页同样全空（有 gemprice 就没有货币归属）。
    也就是说：带钻石价的商品在「活动」页里没有任何子页可放。所以统一搬进
    礼包→特惠礼包（3002，本身就是钻石价页、顶栏无货币条），商品照常显示、照常售卖。

    诊断开关：data/_mall_keep_token 存在时不转换（A/B 对照用）；
    data/_mall_ab.json 可按 classification 分臂（见 _mall_ab_policy）。
    """
    if os.path.exists(MALL_KEEP_TOKEN_FILE):
        return r
    policy = _mall_ab_policy().get(str(r.get("classification_id")),
                                   _mall_ab_policy().get("default", "gem"))
    if policy == "keep":
        return r
    if str(r.get("pay_type")) != "1":
        return r
    ip = str(r.get("itemprice") or "")
    if "-" not in ip:
        return r
    try:
        cnt = int(ip.rsplit("-", 1)[1])
    except ValueError:
        return r
    r["gemprice"] = str(max(cnt, 1))
    if policy != "both":          # both = 保留代币价，只加钻石价（诊断用）
        r["pay_type"] = "0"
        r["itemprice"] = "0"
        r["classification_id"] = MALL_GEM_TARGET_CLS
    return r


# 月卡商品 id → 客户端月卡槽位（MallGoodController 的 payToMonthly 分支按
# month_card_type=monthlycardN 调 UpdateMonthlyCardRestTime；官方 5137 表同形）。
_MONTHCARD_TYPE_BY_ID = {
    "98007": "monthlycard1",
    "98008": "monthlycard2",
    "98009": "monthlycard3",
}


@handler("Mall/staticTables")
def mall_static_tables(uid, req):
    """商城静态表。样本 schema（gfport 0135 响应，2.15MB）。

    mall_list 逐行来自静态表 mall_info，补两个动态列 end_time/rest_num=-1；
    max_limit / monthlycard 取玩家 L1；max_cost_list 读 content/mall（见下）。

    **type=9 的行必须丢掉**：客户端 RequestMallListHandler 会把它们建成
    MallGood，但随后 MallController.CreateGood 必炸 NullReferenceException
    （2026-10-08 二分实证：sample 3651 行 + 我方 311 行 type=9 → 必炸；
    去掉 type=9 即恢复）。官方服务端同样一行 type=9 都不下发。CreateGood 一炸，
    紧随其后的 LoadNpc() 就不会执行 → 商店里格林娜整只消失、货架也只剩零星几个。

    活动页代币价统一改钻石价，见 _gem_convert。
    """
    # 月卡每日权益：商城静态表请求时若到期即幂等结算（必须在任何只读
    # 响应构造之前；无到期不写盘）。登录链另有 settle_monthly_cards_now。
    with state._lock:
        settle_monthly_cards_now()
        player = state.load()
    u = _shop_ui(player, "Mall/staticTables")
    if os.path.exists(MALL_SAMPLE_FILE):
        # 诊断开关：直接回放实抓的官方响应（samples.json 的 Mall/staticTables），
        # 用来区分「我们的数据不对」和「客户端渲染层坏了」。文件删掉即恢复。
        with open(MALL_SAMPLE_FILE, encoding="utf-8") as f:
            return json.load(f)
    mall_list = {}
    i = 0
    ev_shop_rows = []
    ev_shop_ids = set()
    try:
        import event_control
        ev_shop_rows = event_control.active_shop_rows()
        ev_shop_ids = {str(r.get("id")) for r in ev_shop_rows}
    except Exception:
        ev_shop_rows = []
        ev_shop_ids = set()
    for row in stc("mall_info"):
        if str(row.get("type")) == "9":
            continue
        if str(row.get("id")) in ev_shop_ids:
            continue
        r = _gem_convert(dict(row))
        mc_type = _MONTHCARD_TYPE_BY_ID.get(str(r.get("id")))
        if mc_type:
            r["month_card_type"] = mc_type
        r["end_time"] = -1
        r["rest_num"] = -1
        mall_list[str(i)] = r
        i += 1
    ev_end_ts = state.now() + 30 * 86400
    for row in ev_shop_rows:
        r = dict(row)
        r["end_time"] = ev_end_ts
        r["rest_num"] = -1
        mall_list[str(i)] = r
        i += 1
    return {
        "mall_list": mall_list,
        "increase_gem_order": [],
        # 官方表原样下发（48 行）。2026-10-24 实机 A/B 定案：把单行字段
        # （maxgun/maxequip/max_fairy/max_sangvis 的 max_num=0 哨兵行）按
        # 「max_num=当前值」合成后，基建页整屏空白（连多行字段也不渲染）；
        # 换回官方原表 + max_limit 上限口径后基建页 10 项全出。客户端按
        # 「max_num>当前值 的最小行」（target 语义）自己选行，0 哨兵行它认得。
        "max_cost_list": max_cost_list(),
        # 上限口径（官方样本同形）：客户端用它做「current >= cap → 不建商品」
        # 的过滤（0x3807f68 反汇编），发当前值会把基建页全滤光
        "max_limit": dict(MAX_LIMIT_CAPS),
        "pointmall_quota": {},
        "pointmall_type23_quota": [],
        # 前线协议 pt：当期口径（_bp_pt_view），与 Battlepass/index 同步。
        "battlepass_pt_item": _bp_pt_view(player),
        "mall_score": {},
        "monthlycard1_end_time": u.get("monthlycard1_end_time", "0"),
        "monthlycard2_end_time": u.get("monthlycard2_end_time", "0"),
        "monthlycard3_end_time": u.get("monthlycard3_end_time", "0"),
        "gem_mall_ids": (
            (l1().get("user_record") if isinstance(l1().get("user_record"), dict)
             else {}).get("gem_mall_ids", "")),
    }


# ---------------------------------------------------------------- 商城购买

def prize_rows():
    """奖池表（data/stc/prize_info.json，mtime 热加载）。

    从客户端表 5079（11552 行）抽出的发奖用列：
      [id, mp, ammo, mre, part, gun_id, item_ids]
    列位来历：mall_info 商品的 prize_id 指向这张表；列 10 = 枪 id 已实弹互验
    （160→16 M1928A1 / 161→20 Vector / 165→53 NTW-20 / 114→1006 Theresa，
    与商品 icon profilePic_rank5_* / profilePic_Theresa_origin 完全对应），
    列 12 = 道具 "id-数量,..."（与 item_ids 同格式），列 3..6 = 四资源。
    """
    with _lock:
        mtime = os.path.getmtime(PRIZE_FILE)
        rec = _cache.get("prize")
        if not rec or rec[0] != mtime:
            with open(PRIZE_FILE, encoding="utf-8") as f:
                _cache["prize"] = (mtime, {str(r[0]): r for r in json.load(f)})
        return _cache["prize"][1]


# 月卡商品固定 id 白名单：mall_info 34 列没有「月卡时长」语义，只能按
# 上一轮约定的占位商品 id 识别（98007/98008/98009 = monthlycard1/2/3）。
_MONTHCARD_IDS = {"98007": "1", "98008": "2", "98009": "3"}
_MONTHCARD_DAYS = 30


def _mall_effective_num(good, num):
    """商品购买份数归一：月卡商品强制 1 份。

    月卡列没有「批量时长」语义：_grant_good 的月卡分支只把到期日顺延
    30 天并结算一次当日权益，但购买端点按 gemprice×num 扣钻。num>1 会
    扣多份钻石却只得到一份权益；按 1 份计价与发放，避免扣价/延期不一致。
    """
    n = max(1, _max_cost_int(num, 1))
    if str((good or {}).get("id")) in _MONTHCARD_IDS and n != 1:
        state.log_note("Mall 月卡商品 %s num=%d 归一为 1"
                       % ((good or {}).get("id"), n))
        return 1
    return n
# 官方 5137 type=5 月卡每日权益（北京日界结算）：
#   monthlycard1（行 202）每日 gem=30；
#   monthlycard2（行 201）每日 mp/ammo/mre=500、part=300；
#   monthlycard3（自律月卡）无道具/资源权益：权益是自律单次 number 上限
#   3→5（train._auto_mission_max_number 按 monthlycard3_end_time 判定）。
_MONTHCARD_DAILY = {
    "1": {"gem": 30},
    "2": {"mp": 500, "ammo": 500, "mre": 500, "part": 300},
    "3": {},
}
# 入账与客户端交付是两件事。商城列表不消费资源增量，保留尚未交付的天数。
_MONTHCARD2_PENDING = "_monthlycard2_pending_days"
_MONTHCARD2_BASE_PENDING = "_monthlycard2_base_pending"


def _mc_int(row, key):
    """L1 user_info 字段 → int（字段缺失/坏值/非有限浮点回 0）。"""
    try:
        return int((row or {}).get(key) or 0)
    except (TypeError, ValueError, OverflowError):
        return 0


def _shop_ui(d, why=""):
    """L1 user_info dict；非 dict 坏档（None/标量/list）按空 dict 处理并留痕。

    2026-12-22 复核：_monthly_cards_due/_mall_gem_balance 等只读路径旧实现
    `(d.get('user_info') or {}).get(...)` 对真值非 dict 抛 AttributeError
    → 登录/首页/静态表/Mall/quickBuy 500。只读按空处理、不写盘。
    """
    u = d.get("user_info") if isinstance(d, dict) else None
    if isinstance(u, dict):
        return u
    if isinstance(d, dict) and "user_info" in d:
        state.log_note("%suser_info=%s 坏档按空处理"
                       % ((why + ": ") if why else "", type(u).__name__))
    return {}


_MONTHCARD_HELD = '_monthlycard_held_days'


def _monthly_capacity(d, n):
    """整份权益有空间才交付；同时检查客户端会读取的两份余额。"""
    u = _shop_ui(d, 'monthly capacity')
    ex = d.get('explore_info')
    capacity = 2147483647
    for key, amount in _MONTHCARD_DAILY[n].items():
        balance = _mc_int(u, key)
        if n == '2' and isinstance(ex, dict):
            balance = max(balance, _mc_int(ex, key))
        capacity = min(capacity, (2147483647 - balance) // amount)
    return max(0, capacity)


def _monthly_cards_due(d, now=None):
    """是否有到期未结算的月卡当日权益（只读检查，供 *_now 无差异不写盘）。"""
    now = int(state.now() if now is None else now)
    today = _bj_day_start(now)
    u = _shop_ui(d, "_monthly_cards_due")
    held = d.get(_MONTHCARD_HELD)
    if isinstance(held, dict) and any(_mc_int(held, n) > 0 and _monthly_capacity(d, n) for n in ('1', '2')):
        return True
    for n in ("1", "2", "3"):
        end = _mc_int(u, "monthlycard%s_end_time" % n)
        if end <= now:
            continue
        last = _mc_int(u, "last_monthlycard%s_recover_time" % n)
        if last <= 0 or _bj_day_start(last) < today:
            return True
    return False


def settle_monthly_cards(d, now=None):
    """月卡每日权益幂等结算（北京时间日界，见 common._bj_day_start）。

    对 N=1..3：若 monthlycardN_end_time > now 且 last_monthlycardN_recover_time
    的日界早于今日日界（或 <=0）→ 发当日权益并推进 last_..._recover_time 到
    今日日界 epoch；同一自然日重复调用不发、已过期不发。续费顺延
    max(cur, now)+30 天逻辑在购买路径（_grant_good）里直接赋值 end_time。
    N=3 无资源可发，只推进 recover 记账（自律次数上限由 train 按 end_time 判）。
    返回本次实际结算明细列表（供日志/购买回包把权益并入 prize Package）。
    """
    from .index import _base_resource_due, _repair_base_resource_inputs, _settle_base_resources

    now = int(state.now() if now is None else now)
    today = _bj_day_start(now)
    u = state.ui(d)
    # 购买已续期、或其他入口已持有效卡时，先在这一份状态上补自然恢复，
    # 避免月卡把钱包提前抬过软上限。两笔增量分开记，交付时一起消费。
    end = _mc_int(u, "monthlycard2_end_time")
    last = _mc_int(u, "last_monthlycard2_recover_time")
    held = d.get(_MONTHCARD_HELD)
    if not isinstance(held, dict):
        held = {}
    if (end > now and (last <= 0 or _bj_day_start(last) < today)) or _mc_int(held, '2') > 0:
        if _base_resource_due(d, now):
            amounts = _settle_base_resources(d, now)
            if any(amounts):
                pending = _monthly_card2_base_pending(d)
                d[_MONTHCARD2_BASE_PENDING] = {
                    k: pending.get(k, 0) + amount
                    for k, amount in zip(state.WALLET_KEYS, amounts)}
        else:
            # A monthly increment still needs a finite wallet before the next tick.
            _repair_base_resource_inputs(d)
    granted = []
    for n in ("1", "2", "3"):
        end = _mc_int(u, "monthlycard%s_end_time" % n)
        last = _mc_int(u, "last_monthlycard%s_recover_time" % n)
        due = end > now and (last <= 0 or _bj_day_start(last) < today)
        if due:
            u["last_monthlycard%s_recover_time" % n] = str(today)
        days = int(due) + max(0, _mc_int(held, n))
        if not days:
            continue
        count = min(days, _monthly_capacity(d, n))
        if count < days:
            held[n] = days - count
        else:
            held.pop(n, None)
        if not count:
            continue
        benefit = {k: v * count for k, v in _MONTHCARD_DAILY[n].items()}
        if n == '2':
            state.add_wallet(d, **benefit)
            d[_MONTHCARD2_PENDING] = _monthly_card2_pending_days(d) + count
        elif benefit:
            state.add_res(d, **benefit)
        granted.append(dict(benefit, monthlycard=n))
    if held:
        d[_MONTHCARD_HELD] = held
    else:
        d.pop(_MONTHCARD_HELD, None)
    return granted


def settle_monthly_cards_now():
    """登录/首页/商城静态表入口：到期才结算月卡每日权益（无到期不写盘）。

    返回本次结算的月卡张数（0 = 无需结算）。
    """
    with state._lock:
        now = state.now()
        # 用锁内的实际存档预检，不读 mtime 缓存；无待发权益不进入写事务。
        if not _monthly_cards_due(state.load(), now):
            return 0
        ok, res = state.mutate_if(lambda d: _monthly_cards_due(d, now),
                                  lambda d: settle_monthly_cards(d, now),
                                  "settleMonthlyCards: 月卡每日权益")
    n = len(res) if ok else 0
    if n:
        state.log_note("settleMonthlyCards: 结算 %d 张月卡 -> %s"
                       % (n, json.dumps(res, ensure_ascii=False)))
    return n


def _monthly_card2_pending_days(d):
    try:
        return max(0, int(d.get(_MONTHCARD2_PENDING) or 0))
    except (TypeError, ValueError, OverflowError):
        return 0


def _monthly_card2_base_pending(d):
    pending = d.get(_MONTHCARD2_BASE_PENDING)
    if not isinstance(pending, dict):
        return {}
    return {k: amount for k in state.WALLET_KEYS
            if (amount := _request_uint(pending, (k,), low=1)) is not None}


def _take_monthly_card2_delivery(d):
    days = _monthly_card2_pending_days(d)
    base = _monthly_card2_base_pending(d)
    d.pop(_MONTHCARD2_PENDING, None)
    d.pop(_MONTHCARD2_BASE_PENDING, None)
    return {k: days * amount + base.get(k, 0)
            for k, amount in _MONTHCARD_DAILY["2"].items() if days or k in base}


def take_monthly_card2_delivery_now():
    """首页按增量消费；登录用完整钱包取代增量，购买用 Package。"""
    ok, result = state.mutate_if(
        lambda d: _MONTHCARD2_PENDING in d or _MONTHCARD2_BASE_PENDING in d,
        _take_monthly_card2_delivery, "月卡2已结算物资交付")
    return result if ok else {}


def _pkg_merge_full(dst, src):
    """把 prize 全列 Package 并入商城奖包（兼容入口）。

    _merge_package 已统一下沉 gem_pay/sangvis 合并（2026-12-22 复核），这里
    直接复用同一实现，避免商城与任务/生涯/活动合并口径分叉。
    """
    if not isinstance(src, dict):
        return dst
    return _merge_package(dst, src)


def _mall_gem_balance(d):
    """当前宝石余额（坏值/坏 user_info 安全回 0；供扣钻前置判断，不改档）。"""
    u = d.get("user_info") if isinstance(d, dict) else None
    return _mc_int(u, "gem") if isinstance(u, dict) else 0


def _mall_buy_response(pkg, guns=()):
    """status 购买成功响应：固定 {'status':1, 'prize':[Package]}。

    MallGood.RequestBuyGoodHandle 读 status==1 后把 prize 数组逐元素交
    Package.GetPackage(...) 入账/展示；元素必须是 Package 对象（dict），
    不能是 int/字符串（旧注释里「塞 prize int 抛 JsonData not initialized」
    的坑）。ask 契约要求成功响应始终包含 prize：月卡 card3（98009）或同日
    续费等没有新增权益字段时也回一个全零字段的 Package，不能省略 prize 键。
    """
    reply = {"status": 1, "prize": [pkg if isinstance(pkg, dict) else _package()]}
    if guns:
        reply["gf_gun_add_list"] = guns
    return reply


def _grant_good_with_guns(d, good, num):
    """锁内取本单真实新增人形，补给 3060 回调，不重复发奖或发送旧实例。"""
    pkg = _grant_good(d, good, num)
    guns = [{"id": str(row["gun_with_user_id"]), "gun_id": str(row["gun_id"])}
            for row in pkg.get('guns', [])]
    return pkg, guns


def _mall_good_grantable(good):
    """mall_info 行是否有可落账内容；【单价/空奖】在扣钻前拒绝。

    复核 1 的「扣钻不发奖」根因之一是不支持的商品仍按 status=1 扣钻。
    校验商品列与奖池合并后的净包，而不是只看奖池行是否存在；无可发内容
    或存在多值选择池时拒绝。空奖包只允许明确购买月卡时单独结算权益。
    """
    if not isinstance(good, dict):
        return False
    pkg, selection_pool = _mall_good_package(good, 1)
    return not selection_pool and (str(good.get("id")) in _MONTHCARD_IDS
                                   or _package_has_grantable_content(pkg))


def _mall_good_package(good, num):
    """按 mall_info 行发奖，返回实际发放内容的 Package（dict；供响应 prize）。

    口径（保持原有发放行为，并合并成一个 Package 只经 _grant_package 落账一次）：
      · mp/ammo/mre/part 列 × num → add_wallet（explore_info 同步）；
      · gem 列 × num → user_info.gem；
      · item_ids × num → item_with_user_info（含 10606 时由 _grant_package
        同步 battlepass_pt_item["10606"]）；
      · gift × num → gift_with_user_info（5087 礼物表）；
      · prize_id → 5079 全列奖包（prize_all；缺行回退 prize_info 7 列）× num
        合并进同一包（_pkg_merge_full），**不再走 _grant_prize**，避免双发；
      · 月卡 id（98007/98008/98009）→ 按 1 份发放（num 归一 1，避免多扣
        钻石却只延长一次 30 天），把 monthlycardN_end_time 推到
        max(当前, now)+30 天（绝对时间戳直接赋值，不能 add_res 相加），并在
        本次 mutate 内结算购买当日权益（settle_monthly_cards），权益字段
        并入返回 pkg，让客户端购买后立即看到钻石/资源到账；last_recover 已是
        今日时 settlement 不重复发。
      · prize_id 指向多值 sangvis/vehicle_component/gun_id 选择池时拒绝整包
        合并（与 _grant_prize 同口径，避免响应仍带整池 id 而服务端未落行）。
    """
    n = _mall_effective_num(good, num)
    pkg = _package()
    for k in ("mp", "ammo", "mre", "part"):
        try:
            pkg[k] = int(good.get(k) or 0) * n
        except (TypeError, ValueError):
            pkg[k] = 0
    try:
        gv = int(good.get("gem") or 0) * n
    except (TypeError, ValueError):
        gv = 0
    if gv:
        pkg["gem"] = int(pkg.get("gem") or 0) + gv
    items = []
    for iid, cnt in _item_chunks(good.get("item_ids")):
        items.append("%d-%d" % (iid, cnt * n))
    if items:
        pkg["item_ids"] = ",".join(items)
    gifts = []
    for gid, cnt in _item_chunks(good.get("gift")):
        if gid:
            gifts.append("%d-%d" % (gid, cnt * n))
    if gifts:
        pkg["gift"] = ",".join(gifts)
    # mall_info 的 bp_pay/skin 列（2026-12-21 复核 1）：以前只拷贝资源/道具/
    # 礼物/奖池，这两列既不入账也不进 prize → 扣钻后 bp_pay/skin 静默丢失。
    # 98039（prize 7547 带 bp_pay=60）、23（bp_pay=3）、405（skin=205）是实例。
    try:
        bp = int(good.get("bp_pay") or 0) * n
    except (TypeError, ValueError):
        bp = 0
    if bp:
        pkg["bp_pay"] = int(pkg.get("bp_pay") or 0) + bp
    skin_id = _positive_package_id(good.get("skin"))
    if skin_id:
        pkg["skin"] = str(skin_id)
    selection_pool = False
    pid = str(good.get("prize_id") or "0").strip()
    if pid and pid not in ("0", "None"):
        if _prize_all_row(pid) is None and prize_rows().get(pid) is None:
            state.log_note("mall 商品 id=%s prize_id=%s 奖池缺行，仅发商品列"
                           % (good.get("id"), pid))
        else:
            prize_pkg = _prize_package(pid)
            if _pkg_has_multi_pool(prize_pkg):
                selection_pool = True
                state.log_note("mall 商品 id=%s prize_id=%s 含多值选择池，"
                               "跳过整包发放" % (good.get("id"), pid))
            else:
                _pkg_merge_full(pkg, _scale_prize_package(prize_pkg, n))
    return pkg, selection_pool


class _InvalidPackageInventory(ValueError):
    """The instance map cannot be normalized without losing old rows."""


def _normalize_package_inventory(d, pkg):
    for field, key in (("equip_ids", "equip_with_user_info"),
                       ("fairy_ids", "fairy_with_user_info")):
        if not pkg.get(field) or key not in d:
            continue
        source = d[key]
        if isinstance(source, dict):
            entries = source.items()
        elif isinstance(source, list):
            entries = ((None, row) for row in source)
        else:
            raise _InvalidPackageInventory("invalid inventory: " + key)
        by_id = {}
        for prior_key, row in entries:
            ident = (_request_uint(row, ("id",), low=1, high=2147483646)
                     if isinstance(row, dict) else None)
            if (ident is None or str(ident) in by_id or
                    (prior_key is not None and _request_uint({"id": prior_key}, ("id",)) != ident)):
                raise _InvalidPackageInventory("invalid or conflicting instance in " + key)
            by_id[str(ident)] = row
        d[key] = by_id


def _mall_report_audit(label, exc):
    # Report independently of the L1 audit file that just failed.
    try:
        print('!! %s 审计追加失败：%s' % (label, exc), file=sys.stderr, flush=True)
    except (OSError, ValueError):
        pass  # A closed diagnostic stream cannot invalidate a completed purchase.


def _mall_post_commit_note(note):
    try:
        state.log_note(note)
    except OSError as exc:
        _mall_report_audit('商城补充日志（已提交）', exc)


def _mall_mutate(valid, apply, label):
    try:
        return state.mutate_if(valid, apply, label)
    except _InvalidPackageInventory:
        return False, None
    except state.CommittedAuditError as exc:
        if not hasattr(exc, 'result'):
            raise
        _mall_report_audit(label + '（已提交）', exc)
        return exc.result


def _grant_good(d, good, num):
    """发放商城奖包和月卡当日权益；空包不触发其它库存的同步。"""
    pkg, _ = _mall_good_package(good, num)
    _normalize_package_inventory(d, pkg)
    if _package_has_grantable_content(pkg):
        before = _package_instance_ids(d)
        _grant_package(d, pkg)
        _project_package_instances(d, pkg, before)
    # 月卡：先写到期末期（直接赋值），再结算当日权益（同一 mutate 内原子）。
    mc = _MONTHCARD_IDS.get(str(good.get("id")))
    if mc:
        key = "monthlycard%s_end_time" % mc
        u = state.ui(d)
        cur = _mc_int(u, key)
        now = int(state.now())
        new_end = max(cur, now) + _MONTHCARD_DAYS * 86400
        u[key] = str(new_end)
        for benefit in settle_monthly_cards(d, now):
            if "gem" in benefit:
                pkg["gem"] = int(pkg.get("gem") or 0) + benefit["gem"]
        if mc == '2':
            # 卡2购买 Package 交付已入账但未发送的物资（含前置自然恢复）；
            # 后续首页只交付新恢复，不再叠加这笔增量。其他月卡不消费它。
            for k, amount in _take_monthly_card2_delivery(d).items():
                pkg[k] = int(pkg.get(k) or 0) + amount
    return pkg


def _positive_count(value):
    if not re.fullmatch(r"[1-9][0-9]*", str(value)):
        raise ValueError("positive integer required")
    return int(value)


@handler("Mall/gemToGiftbag")
def mall_gem_to_giftbag(uid, req):
    """钻石购买商品（客户端 MallGoodController.BuyGiftbag → Mall/gemToGiftbag）。

    请求 {"mall_id": N, "num": M}（2026-10-08 实机实抓）。
    status==1 时返回本次实际入账的 Package 对象数组 prize；客户端按 num 逐项
    读对象，不能用 [prize_id] 代替。gf_gun_add_list 仍用于交接本次创建的人形实例。

    num>1 的批量折扣（GetBatchGemPrice）未复刻：本服商品 discount=1.00，
    num=1 时与客户端算法同值。
    """
    if not isinstance(req, dict):
        return {"status": 0}
    mid = str(req.get("mall_id") or "")
    try:
        num = _positive_count(req.get("num", 1))
    except ValueError:
        return {"status": 0}
    good = None
    is_event_token_good = False
    try:
        import event_control
        ev_good = event_control.active_shop_row_by_id(mid)
        if ev_good is not None:
            good = ev_good
            is_event_token_good = True
    except Exception:
        pass
    if good is None:
        for row in stc("mall_info"):
            if str(row.get("id")) == mid:
                good = _gem_convert(dict(row))
                break
    if good is None:
        return {"status": 0}
    if not _mall_good_grantable(good):
        state.log_note("Mall 商品 %s 无可发内容/奖池缺行，拒绝（不扣钻）" % mid)
        return {"status": 0}
    num = _mall_effective_num(good, num)

    ip = str(good.get("itemprice") or "").strip()
    if is_event_token_good and str(good.get("pay_type")) == "1" and "-" in ip:
        c_head, c_tail = ip.split("-", 1)
        try:
            cost_item_id = int(c_head)
            cost_total = int(c_tail) * num
        except ValueError:
            return {"status": 0}

        # 余额前置判断：不足时直接拒绝，不调用 state.mutate（避免无改动仍
        # 重写 L1 与追加 changes.log 的写入副作用）。
        if cost_total > 0 and _item_num(state.load(), cost_item_id) < cost_total:
            return {"status": 0}

        def apply_token(d):
            if cost_total > 0:
                state.add_item(d, cost_item_id, -cost_total)
            return _grant_good_with_guns(d, good, num)

        bought, result = _mall_mutate(
            lambda d: cost_total <= 0 or _item_num(d, cost_item_id) >= cost_total,
            apply_token, "Mall/gemToGiftbag token id=%s num=%d item=%d-%d"
            % (mid, num, cost_item_id, cost_total))
        if not bought:
            return {"status": 0}
        pkg, guns = result
        _mall_post_commit_note("Mall/gemToGiftbag token id=%s -> %s"
                               % (mid, json.dumps(pkg, ensure_ascii=False)))
        return _mall_buy_response(pkg, guns)

    price = int(good.get("gemprice") or 0) * num
    if _mall_gem_balance(state.load()) < price:
        return {"status": 0}

    def apply(d):
        if price:
            state.add_res(d, gem=-price)
        return _grant_good_with_guns(d, good, num)

    bought, result = _mall_mutate(lambda d: _mall_gem_balance(d) >= price, apply,
                                 "Mall/gemToGiftbag id=%s num=%d price=%d" % (mid, num, price))
    if not bought:
        return {"status": 0}
    pkg, guns = result
    _mall_post_commit_note("Mall/gemToGiftbag id=%s -> %s"
                           % (mid, json.dumps(pkg, ensure_ascii=False)))
    # 2026-12-21 契约更正：客户端 RequestBuyGoodHandle 拿到 status==1 后读
    # 可选 prize 数组，逐元素 Package.GetPackage(prize[i], 'Mall') 做本地
    # 入账/展示/特效，再本地扣钻。只回 status 会让服务端已发奖、客户端不更新
    # （重登才见）。prize 元素必须是真实 Package 对象（dict），不能是 int/
    # 字符串（旧注释 2026-10-08 的坑是塞了 int；现在发 _grant_good 返回的包）。
    return _mall_buy_response(pkg, guns)


@handler("Mall/gemToItem")
def mall_gem_to_item(uid, req):
    """钻石购买道具（客户端 PassOrderBuyLevelController.BuyMallGood →
    Mall/gemToItem）。前进协议「购买等级」按钮走这条。

    实抓（logs/server_stdout.log:5877-5879，2026-10-13）：
    `POST /index.php/1000Mall/gemToItem body={"mall_id":35,"num":6,"is_special":1}`
    ——紧邻其前还有一次 `Mall/staticTables req={"is_special":1}`（同一按钮拉商品）。
    当时服务端没注册这条 → 兜底对象 `{"gfserver_unhandled":"Mall/gemToItem"}` →
    客户端 MallGood.RequestBuyGoodHandle 取不到 status==1 → 购买失败。

    商品：mall_info 35/36（type=1 = GoodType.gemToItem，item_ids="10606-5"，
    gemprice="20"，classification_id=5004）。客户端把「买几级」折成 num：
    10606 每级 30 点（_bp_level 的 battlepass_lvup_exp=30），一件给 5 点 →
    num = 6×级数，本地按 num×gemprice 扣钻（6 件 = 120 钻）。
    `is_special` 只影响客户端拉哪张商品表（staticTables），价格口径不变，
    这里收下不解读。

    口径逐行对齐 mall_gem_to_giftbag：查行 → price=gemprice×num →
    余额不足回 status=0 → 扣钻 + _grant_good（item_ids "10606-5" →
    10606 += 5×num；_grant_package 同步 battlepass_pt_item["10606"] =
    item 10606 总量，item 10606 是协议点数的唯一真源）。

    响应 status==1 时带 prize=[Package]（_grant_good 返回的实际发放包）：
    MallGood.RequestBuyGoodHandle 用 status 判成功，同时读可选 prize 数组
    交 Package.GetPackage 做本地入账/展示；prize 必须是 Package 对象（dict），
    不能是 int/字符串（旧注释 2026-10-08 的坑是塞 [prize_id] int）。
    """
    if not isinstance(req, dict):
        return {"status": 0}
    mid = str(req.get("mall_id") or "")
    num = max(1, _max_cost_int(req.get('num'), 1))
    good = None
    is_event_token_good = False
    try:
        import event_control
        ev_good = event_control.active_shop_row_by_id(mid)
        if ev_good is not None:
            good = ev_good
            is_event_token_good = True
    except Exception:
        pass
    if good is None:
        for row in stc("mall_info"):
            if str(row.get("id")) == mid:
                good = _gem_convert(dict(row))
                break
    if good is None:
        return {"status": 0}
    if not _mall_good_grantable(good):
        state.log_note("Mall 商品 %s 无可发内容/奖池缺行，拒绝（不扣钻）" % mid)
        return {"status": 0}
    num = _mall_effective_num(good, num)

    ip = str(good.get("itemprice") or "").strip()
    if is_event_token_good and str(good.get("pay_type")) == "1" and "-" in ip:
        c_head, c_tail = ip.split("-", 1)
        try:
            cost_item_id = int(c_head)
            cost_total = int(c_tail) * num
        except ValueError:
            return {"status": 0}

        if cost_total > 0 and _item_num(state.load(), cost_item_id) < cost_total:
            return {"status": 0}

        def apply_token(d):
            if cost_total > 0:
                state.add_item(d, cost_item_id, -cost_total)
            return _grant_good(d, good, num)

        bought, pkg = _mall_mutate(
            lambda d: cost_total <= 0 or _item_num(d, cost_item_id) >= cost_total,
            apply_token, "Mall/gemToItem token id=%s num=%d item=%d-%d"
            % (mid, num, cost_item_id, cost_total))
        if not bought:
            return {"status": 0}
        _mall_post_commit_note("Mall/gemToItem token id=%s -> %s"
                               % (mid, json.dumps(pkg, ensure_ascii=False)))
        return _mall_buy_response(pkg)

    price = int(good.get("gemprice") or 0) * num
    if _mall_gem_balance(state.load()) < price:
        return {"status": 0}

    def apply(d):
        if price:
            state.add_res(d, gem=-price)
        return _grant_good(d, good, num)

    bought, pkg = _mall_mutate(lambda d: _mall_gem_balance(d) >= price, apply,
                              "Mall/gemToItem id=%s num=%d price=%d" % (mid, num, price))
    if not bought:
        return {"status": 0}
    _mall_post_commit_note("Mall/gemToItem id=%s -> %s"
                           % (mid, json.dumps(pkg, ensure_ascii=False)))
    return _mall_buy_response(pkg)


@handler("Mall/gemToMax")
def mall_gem_to_max(uid, req):
    """上限扩充购买（客户端 MallGood::RequestBuy → Mall/gemToMax）。

    实抓（requests.log:165689，2026-10-24）：`POST /index.php/1000Mall/gemToMax
    body={"type":10,"num":1}` ——未注册时落兜底对象 → 客户端 CheckONE 失败弹
    「程序运行错误」，这就是「解锁宿舍报错」「买基建报错」的根。

    响应协议（MallGood::RequestBuyConstructionHandle 0x3809a28 反汇编定案）：
      WWW::get_text → ConnectionController::CheckONE（0x03809ae0）→「== []」
      才算成功，客户端随后按 ConstructionType 跳表**本地加 step×num** 并本地
      扣钻；CheckONE 不过 → MallGood::ConnectionAlert。所以：
        · 成功必须回明文 []（gfserver.py PLAIN_ACK_ROUTES 已注册本路由）；
        · 失败（余额不足/已到上限/类型或行非法）回 {"status":0} → 客户端弹
          ConnectionAlert（不扣钻不加档）。
    服务端必须真扣钻真加档，否则重登回涨（同 gemToGiftbag 的本地扣款结论）。

    行查找（content/mall/max_cost_list.json，行语义=max_num 买到后的值，见
    max_cost_list docstring 的反汇编定案；与基建页显示同口径——实机 A/B：
    max_build_slot=6 显示 680 档=官方 max_num 8 行）：
      · 单行字段（maxgun/maxequip/max_fairy/max_sangvis，max_num=0 哨兵）：
        直接用该行，可重复买；
      · 多行字段：取 **max_num > 当前值** 的最小行（下一档）；
      · 扣费 = 该行 cost × num，加档 = 该行 step × num；
      · 上限 = MAX_LIMIT_CAPS[field]（=官方 max_limit，=该字段最后一行的
        max_num；maxdorm 上限 14）。
    type=7（maxdorm）买入后同步给新房间补 dorm_build_coin / dorm_score_info /
    墙(207)地板(204)行（与 Dorm 线迁移同一套函数，幂等）。
    """
    req = req if isinstance(req, dict) else {}
    ctype = _max_cost_int(req.get('type'))
    num = max(1, _max_cost_int(req.get('num'), 1))
    field = GEM_TO_MAX_FIELDS.get(ctype)
    if field is None:
        return {"status": 0, "error": "bad_type"}

    cap = _max_cost_int(MAX_LIMIT_CAPS.get(field), 0)
    rows = [r for r in max_cost_list()
            if str(r.get("max_type")) == str(ctype)]
    rows.sort(key=lambda r: _max_cost_int(r.get('max_num'), 0))

    def plan(d):
        # 档位、价格、余额和上限必须来自同一份锁内存档。
        cur = _max_cost_int(_shop_ui(d, 'Mall/gemToMax').get(field), 0)
        row = next((r for r in rows if len(rows) == 1 or
                    _max_cost_int(r.get('max_num'), 0) > cur), None)
        if row is None:
            return {"status": 0, "error": "no_row_or_capped"}
        gain = _max_cost_int(row.get('step'), 0) * num
        cost = _max_cost_int(row.get('cost'), 0)
        price = cost * num
        if gain <= 0 or price < 0:
            return {"status": 0, "error": "bad_row"}
        if cap and cur + gain > cap:
            return {"status": 0, "error": "cap"}
        if _mall_gem_balance(d) < price:
            return {"status": 0, "error": "gem"}
        return cur, gain, cost, price

    decision = None

    def validate(d):
        nonlocal decision
        decision = plan(d)
        return not isinstance(decision, dict)

    def apply(d):
        cur, gain, cost, price = decision
        u = state.ui(d)
        if price:
            state.add_res(d, gem=-price)
        u[field] = str(cur + gain)
        if ctype == 7:
            # 新宿舍房号：电池容器 + 舒适度块 + 墙/地板行（幂等，一次补齐）
            _ensure_bc(d)
            _ensure_room_decoration(d)
            _refresh_dorm_meta(d)
        return cur, u[field], cost

    bought, result = _mall_mutate(validate, apply,
                                  "Mall/gemToMax type=%d num=%d" % (ctype, num))
    if not bought:
        return decision
    cur, new_val, cost = result
    _mall_post_commit_note("Mall/gemToMax type=%d num=%d %s %d->%s (cost=%d x%d)"
                   % (ctype, num, field, cur, new_val, cost, num))
    # 明文 ack：客户端 CheckONE 只认 "[]"（见 docstring），成功不能带别的键
    return []


@handler("Mall/gemToResource")
def mall_gem_to_resource(uid, req):
    """资源速购（客户端 QuickPurchaseBox → Mall/gemToResource）。

    实抓（requests.log:165753，2026-10-24）：
    `POST /index.php/1000Mall/gemToResource body={"mall_id":1,"num":1,
    "is_special":1}` ——未注册时落兜底 → 速购框无响应/报错。

    商品：mall_info 里 id==mall_id 且 type=="2" 的行（1 号 = 180 钻 1500 人力）。
    price = gemprice × num，扣钻 + _grant_good（mp/ammo/mre/part 列 × num，
    与 gemToGiftbag 同一发放口径）。余额不足回 {"status":0}（客户端
    RequestBuyGoodHandle 的 status==1 分支才本地扣款）。成功带
    {'status':1,'prize':[Package]}（RequestBuyGoodHandle 读 prize 数组做本地
    入账/展示，元素必须是 Package 对象）。
    is_special 只影响客户端拉表参数，这里收下不解读。
    type==9 的丢弃逻辑（mall_static_tables）与此无关，不动。
    """
    if not isinstance(req, dict):
        return {"status": 0}
    mid = str(req.get("mall_id") or "")
    num = max(1, _max_cost_int(req.get('num'), 1))
    good = None
    for row in stc("mall_info"):
        if str(row.get("id")) == mid and str(row.get("type")) == "2":
            good = _gem_convert(dict(row))
            break
    if good is None:
        return {"status": 0}
    if not _mall_good_grantable(good):
        state.log_note("Mall/gemToResource 商品 %s 无可发内容/奖池缺行，拒绝（不扣钻）"
                       % mid)
        return {"status": 0}
    num = _mall_effective_num(good, num)
    price = int(good.get("gemprice") or 0) * num
    if _mall_gem_balance(state.load()) < price:
        return {"status": 0}

    def apply(d):
        if price:
            state.add_res(d, gem=-price)
        return _grant_good(d, good, num)

    bought, pkg = _mall_mutate(lambda d: _mall_gem_balance(d) >= price, apply,
                              "Mall/gemToResource id=%s num=%d price=%d" % (mid, num, price))
    if not bought:
        return {"status": 0}
    _mall_post_commit_note("Mall/gemToResource id=%s -> %s"
                           % (mid, json.dumps(pkg, ensure_ascii=False)))
    return _mall_buy_response(pkg)


def _mall_req_ids(req):
    """请求里的订单 → [(mall_id(str), num)]（键名与容器形状都做兼容）。

    RequestClothes（clsfields meta 12067，字段 mallList）与
    RequestBuyVehicleSkin（meta 12217，字段 mallList）是旧键；客户端
    RequestClothes 的订单字段也可能是 mall_ids（同 RequestPushChoosedSkinInfo
    的 mall_ids）→ 新旧键一起认，且吃以下形状：
      · list：元素是 dict{id|mall_id, num} 或裸 id；
      · dict：单行对象（含 id/mall_id）或 {id: num} 表；
      · 逗号串 / 单值数字串（如 "1211,1212"）；
      · JSON 字符串（先 json.loads）。
    解析不出回 []，调用方一律回 status=0（不猜、不改档）。
    口径参照 _sangvis_mall_parse（handlers.py:7937），但**不接受 itemId**：
    该字段语义未实证（OneClickBuyPackage 的 itemId 更可能是道具 id），
    拿它当 mall_info.id 会错扣钻石。
    """
    sources = []
    if isinstance(req, dict):
        for key in ("mall_ids", "mall_list", "mallList", "mall_data", "mallData"):
            if req.get(key) is not None:
                sources.append(req.get(key))
    elif isinstance(req, (list, tuple)):
        sources.append(req)
    out = []

    def add(mid, num=1):
        s = str(mid if mid is not None else "").strip()
        if not s.isdigit():
            return
        try:
            n = int(num)
        except (TypeError, ValueError):
            n = 1
        out.append((s, max(1, n)))

    def add_value(value):
        if isinstance(value, dict):
            mid = value.get("id")
            if mid is None:
                mid = value.get("mall_id")
            if mid is None:
                mid = value.get("mallId")
            add(mid, value.get("num") or 1)
        elif isinstance(value, (list, tuple)):
            for item in value:
                add_value(item)
        elif isinstance(value, str):
            for token in value.split(","):
                add(token, 1)
        else:
            add(value, 1)

    for raw in sources:
        if isinstance(raw, str):
            text = raw.strip()
            if not text:
                continue
            try:
                parsed = json.loads(text)
            except (TypeError, ValueError):
                parsed = None
            if isinstance(parsed, (list, dict)):
                raw = parsed
            else:
                raw = [token.strip() for token in text.split(",") if token.strip()]
        before = len(out)
        if isinstance(raw, (list, tuple)):
            for item in raw:
                add_value(item)
        elif isinstance(raw, dict):
            if any(k in raw for k in ("id", "mall_id", "mallId")):
                add_value(raw)
            else:
                for mid, num in raw.items():
                    add(mid, num)
        if len(out) > before:
            break
    if not out and isinstance(req, dict):
        mid = req.get("id")
        if mid is None:
            mid = req.get("mall_id")
        if mid is not None:
            add(mid, req.get("num") or 1)
    return out


def _mall_info_row(mall_id):
    """mall_info 按 id 取行（**不**限定 type，由调用方判 type / 奖励列）。

    与 mall_gem_to_giftbag（handlers.py:6265-6268）同一查行口径：逐行
    字符串比 id，命中后 _gem_convert（活动页代币价→钻石价）再交调用方。
    无行回 None。
    """
    mid = str(mall_id or "")
    for row in stc("mall_info"):
        if str(row.get("id")) == mid:
            return _gem_convert(dict(row))
    return None


def _mall_ids_of(value):
    """mall_ids 列表 → [int,…]（list / "1,2" / {"1":…} 都吃）。

    RequestPushChoosedSkinInfo 的 mall_ids 字段是数组，但元素形态（裸 id /
    对象）未做键名级实证 → 三种形状都收；非法项丢弃（不猜值）。
    """
    if isinstance(value, dict):
        value = list(value.keys())
    if isinstance(value, (list, tuple)):
        out = []
        for v in value:
            if isinstance(v, dict):
                v = v.get("id") if v.get("id") is not None else v.get("mall_id")
            s = str(v if v is not None else "").strip()
            if s.isdigit() and int(s) > 0:
                out.append(int(s))
        return out
    return [i for i in _int_csv(value) if i > 0]


@handler("Mall/buyUniform")
def mall_buy_uniform(uid, req):
    """钻石购买指挥官制服（客户端 RequestClothes → Mall/buyUniform）。

    信封：**json**（RequestClothes 有 __Hotfix0_SuccessJsonHandleData；
    findmethod midx=109380/109381..ctor、109382.Request、
    109383.SuccessJsonHandleData；clsfields meta 12067 fields=6：
    mallList / jsonData / _c__Hotfix0_ctor / _c__Hotfix1_ctor /
    __Hotfix0_Request / __Hotfix0_SuccessJsonHandleData）。
    URL 实证：tools/_simrecon_requrls_map.out:135 `static+0x440
    'Mall/buyUniform'`；按 (0x440-0x378)/8+111=136 映射到 RequestUrls 字段
    索引 136 = GemBuyClothes（该偏移→索引映射由 5 条已实现路由交叉验证：
    0x378→111 GetMallList = mall_static_tables handlers.py:6041、
    0x418→131 GemBuyConstruction = mall_gem_to_max handlers.py:6363、
    0x420→132 GemBuyGiftbag = mall_gem_to_giftbag handlers.py:6244、
    0x430→134 GemBuyRes = mall_gem_to_resource handlers.py:6451、
    0x438→135 GemBuyItem = mall_gem_to_item handlers.py:6295）。

    请求键：`mall_ids` / `mall_list`（RequestClothes 字段；JSON 键名与容器
    形状见 _mall_req_ids）。requiredKeys 空 → 解析不出按 status=0。
    响应键：**无实证** —— keyscan 109383 --all 只打出无关 UI 路径串
    'Img_Tips'（symmap 方法归属错位）→ 按同族购买端点 mall_gem_to_giftbag
    （handlers.py:6244；MallGood::RequestBuyGoodHandle 以 status==1 为成功
    判据）的 status 口径回 `{"status":1}` / `{"status":0}`。实机验证后再定形。

    落账：商品 = mall_info 里 id==mall_id 且 prize 带制服的 type=66 行
    （实测 120/120 行的 prize_all.commander_uniform 非空，且这些行没有任何
    其它奖励列）；制服 id 经 _uniform_ids（handlers.py:5921，表
    chess_uniform_prize 319 行，91211→"1211" 实测）解析。落账行形状逐键照
    _grant_package 的制服分支（handlers.py:4711-4722；L1
    commander_uniform_info 42 行同形）：{user_id, commander_uniform_id,
    color_get:[], get_color_num:"0", create_time}。整单校验全部通过后在同一
    state 事务内按总价扣钻并发放全部订单；任一失败整单拒绝且零变动。
    幂等：已拥有同 id 时整单拒绝、不扣钻、回 status=0（重复购买不该白扣）。
    """
    pairs = _mall_req_ids(req)
    if not pairs:
        state.log_note("Mall/buyUniform 无可解析 mall_list req=%r"
                       % (str(req)[:200],))
        return {"status": 0}
    order = []
    seen_mids = set()
    seen_uniforms = set()
    have = {str(r.get("commander_uniform_id"))
            for r in (l1().get("commander_uniform_info") or [])
            if isinstance(r, dict)}
    total_price = 0
    for mid, num in pairs:
        if mid in seen_mids:
            state.log_note("Mall/buyUniform id=%s 同单重复，整单拒绝" % mid)
            return {"status": 0}
        seen_mids.add(mid)
        good = _mall_info_row(mid)
        if good is None:
            return {"status": 0}
        uids = _uniform_ids(good.get("prize_id"))
        if not uids:
            state.log_note("Mall/buyUniform id=%s 非制服商品 prize_id=%s"
                           % (mid, good.get("prize_id")))
            return {"status": 0}
        cu_id = str(uids[0])
        if cu_id in seen_uniforms or cu_id in have:
            state.log_note("Mall/buyUniform id=%s 制服 %s 重复/已拥有，整单拒绝"
                           % (mid, cu_id))
            return {"status": 0}
        seen_uniforms.add(cu_id)
        price = int(good.get("gemprice") or 0) * num
        total_price += price
        order.append((mid, num, cu_id, price))
    if _mall_gem_balance(state.load()) < total_price:
        state.log_note("Mall/buyUniform 余额不足 total=%d" % total_price)
        return {"status": 0}

    def validate(d):
        if _mall_gem_balance(d) < total_price:
            return False
        owned = {str(r.get("commander_uniform_id"))
                 for r in (d.get("commander_uniform_info") or [])
                 if isinstance(r, dict)}
        return not any(cu_id in owned for _, _, cu_id, _ in order)

    def apply(d):
        u = state.ui(d)
        if total_price:
            state.add_res(d, gem=-total_price)
        rows = d.get("commander_uniform_info")
        if not isinstance(rows, list):
            rows = d["commander_uniform_info"] = []
        owner = str(u.get("id") or 0)
        created = str(int(state.now()))
        granted = []
        for mid, num, cu_id, price in order:
            rows.append({"user_id": owner,
                         "commander_uniform_id": cu_id,
                         "color_get": [], "get_color_num": "0",
                         "create_time": created})
            granted.append(cu_id)
        return granted

    ids_txt = ",".join(mid for mid, _, _, _ in order)
    uniforms_txt = ",".join(cu_id for _, _, cu_id, _ in order)
    bought, granted = _mall_mutate(
        validate, apply,
        "Mall/buyUniform ids=%s uniforms=%s price=%d"
        % (ids_txt, uniforms_txt, total_price))
    if not bought:
        return {"status": 0}
    state.log_note("Mall/buyUniform ids=%s -> commander_uniform %s"
                   % (ids_txt, ",".join(granted or [])))
    return {"status": 1}


@handler("Mall/buyVehicleSkin")
def mall_buy_vehicle_skin(uid, req):
    """钻石购买载具皮肤（客户端 RequestBuyVehicleSkin → Mall/buyVehicleSkin）。

    信封：**json**（clsfields meta 12217 fields=4：mallList /
    _c__Hotfix0_ctor / __Hotfix0_Request / __Hotfix0_SuccessJsonHandleData；
    findmethod midx=109332.ctor / 109333.Request / 109334.SuccessJsonHandleData）。
    URL 实证：tools/_simrecon_requrls_map.out:502 `static+0xfb8
    'Mall/buyVehicleSkin'`；同一映射 (0xfb8-0x378)/8+111=503，RequestUrls
    字段索引 503 打印即 BuyVehicleSkin（与路由字面量完全同名，独立佐证
    映射成立）。

    请求键：`mall_list`（RequestBuyVehicleSkin 字段 mallList；形状见
    _mall_req_ids）。requiredKeys 空。
    响应键：**无实证**（keyscan 109334 --all 无输出）→ 按同族购买端点
    mall_gem_to_giftbag（handlers.py:6244）的 status 口径。实机验证后再定形。

    落账：查 mall_info 行 → price=gemprice×num → 余额不足 status=0 →
    扣钻 + _grant_good（handlers.py:6186，与 gemToGiftbag 同口径）。
    **载具皮肤列（mall_info.skin）不落账**：_grant_good 不消费该列；
    L1 vehicle_with_user_info.skin 是实例**当前装备值**（实测 3643→10063），
    而 skin.json（972 行，id 1..50006）里查无 10063 这类载具皮肤 id →
    拥有清单落在哪张表无实证 → 带 skin 列的商品一律不成交（status=0 +
    留痕），避免白扣钻。商品没有任何可发奖励列时同样不成交。
    """
    pairs = _mall_req_ids(req)
    if not pairs:
        state.log_note("Mall/buyVehicleSkin 无可解析 mall_list req=%r"
                       % (str(req)[:200],))
        return {"status": 0}
    mid, num = pairs[0]
    good = _mall_info_row(mid)
    if good is None:
        return {"status": 0}
    if str(good.get("skin") or "0") not in ("0", ""):
        state.log_note("Mall/buyVehicleSkin id=%s skin=%s 载具皮肤入账表未实证，"
                       "不成交" % (mid, good.get("skin")))
        return {"status": 0}
    if not any(str(good.get(k) or "0") not in ("0", "")
               for k in ("mp", "ammo", "mre", "part", "gem", "item_ids",
                         "gift", "prize_id")):
        state.log_note("Mall/buyVehicleSkin id=%s 无可发奖励列，不成交" % mid)
        return {"status": 0}
    price = int(good.get("gemprice") or 0) * num

    def apply(d):
        u = state.ui(d)
        if int(u.get("gem") or 0) < price:
            return None
        if price:
            state.add_res(d, gem=-price)
        return _grant_good(d, good, num)

    _, got = _mall_mutate(lambda d: _mall_gem_balance(d) >= price, apply,
                          "Mall/buyVehicleSkin id=%s num=%d price=%d" % (mid, num, price))
    if got is None:
        return {"status": 0}
    _mall_post_commit_note("Mall/buyVehicleSkin id=%s -> %s"
                           % (mid, json.dumps(got, ensure_ascii=False)))
    return {"status": 1}


@handler("Mall/getSkinGiftInfo")
def mall_get_skin_gift_info(uid, req):
    """皮肤礼包（盲盒）信息查询。
    **最小安全骨架 —— 契约未实证，实机验证后再定形。**

    信封：**json**（RequestGetSkinBlindBoxInfo 有 __Hotfix0_SuccessJsonHandleData；
    findmethod midx=109775..ctor / 109776.Request / 109777.SuccessJsonHandleData /
    109778.<SuccessJsonHandleData>b__4_0；clsfields fields=5：event_id / info /
    _c__Hotfix0_ctor / __Hotfix0_Request / __Hotfix0_SuccessJsonHandleData）。
    URL 实证：tools/_simrecon_requrls_map.out:482 `static+0xf18
    'Mall/getSkinGiftInfo'`；(0xf18-0x378)/8+111=483 = RequestUrls 字段索引
    483，打印为 GetSkinBlindBoxInfo（盲盒皮肤信息 = 皮肤礼包信息，语义吻合）。

    请求键：`event_id`（RequestGetSkinBlindBoxInfo 字段表实证）。requiredKeys 空。
    响应键：**无实证** —— keyscan 109777 --all 与 109778 --all 只打出无关串
    'CrewBasicInfo/Detail/Text_UnitName'（symmap 方法归属错位）；字段表里的
    `info` 是 C# 字段名，不是 JSON 键名的实证。L1
    mall_skin_gift_with_user_info 实测 0 行，官方基线
    （tools/savepack/official_baseline.json 的 Index/index 响应）该键也是
    []，没有任何可回数据 → 回结构合法的空对象 {}，**不编造 info 等键**。
    """
    state.log_note("Mall/getSkinGiftInfo 键未实证，仅留痕 req=%r"
                   % (str(req)[:200],))
    return {}


@handler("Mall/ifAble")
def mall_if_able(uid, req):
    """购买资格查询（客户端 MallGoodController.RequestIfAbleToBuy）。
    **最小安全骨架 —— 契约未实证，实机验证后再定形。**

    信封：**json**（按同族 Mall 查询类推断，非本端点实证）——
      · URL 实证：tools/_simrecon_requrls_map.out:129 `static+0x410
        'Mall/ifAble'`；(0x410-0x378)/8+111=130 = RequestUrls 字段索引 130，
        打印为 RMBBuyConfirm；
      · 客户端入口已定位：clsfields MallGoodController 含
        __Hotfix0_RequestIfAbleToBuy / __Hotfix0_RequestIfAbleToBuyHandle，
        findmethod midx=95986 / 95987；
      · 但 findmethod 查 ifAble / Able / RMBBuyConfirm 全部 hits=0（没有对应
        Request* 类），keyscan 95986 --all / 95987 --all 无键名输出，
        dis_one 反查出的方法名（RequestRetireComponents::SuccessHandleData /
        RequestSetDormVehicle::.ctor）与目标无关 → symmap 归属错位，
        信封只能按同族推断。
    反例提醒：同族 MallGood.RequestBuyConstructionHandle（mall_gem_to_max
    handlers.py:6363）是**明文** ack，所以 'Handle' 后缀不能可靠区分信封；
    本端点仍按契约 envelope=json 处置。

    请求键 / 响应键：**均无实证**（契约 requiredKeys 为空）→ 回结构合法的
    空对象 {}，不改 L1，只留痕。{} 是合法 JsonData 对象，客户端 get_Item
    取缺失键得到 null 而不是抛异常（回 [] 会变成数组型 JsonData）。
    """
    state.log_note("Mall/ifAble 键未实证，仅留痕 req=%r"
                   % (str(req)[:200],))
    return {}


_F32_STRUCT = struct.Struct("<f")
_QUICK_BUY_RATE = {"mp": 8.33, "ammo": 8.33, "mre": 8.33, "part": 2.77}
# 客户端宝石成本是整数（int32）；超过该上限的"成本"只可能是坏请求/攻击，
# 直接拒绝而不是交给 float32 pack 抛 OverflowError（复核 4）。
_QUICK_BUY_COST_MAX = 2_147_483_647
_QUICK_BUY_RAW_DIGITS_MAX = 4300  # Python 十进制转换默认上限（含前导零）


def _f32(value):
    """float32 舍入（模拟客户端单精度常量，不能用双精度字面量）。"""
    return _F32_STRUCT.unpack(_F32_STRUCT.pack(float(value)))[0]


def _quick_buy_resource_amount(cost, rate):
    """宝石成本 → 增加资源量（v0.2.2 验收基线口径：操作数 float32、乘积 double）。

    口径说明（2026-12-23 复核澄清）：
      · 常量 8.33f / 2.77f 先按 float32 存（8.33f = 8.3299999237）；
        cost 也按 float32 存。
      · 乘积在 Python double 中做（两个 float32 精确值相乘）再 floor：
        cost=1 → 8；cost=3 → 24；cost=2, part → 5；cost=100 → 832。
      · 注意这不是真实 ARM64/C# 单精度乘法（`fmul` 后 float32 round 会得
        100×8.33f = 833.0）；服务端按本轮验收基线 832 下发（测试锁定 832）。
        若实测客户端本地按 fmul float32 结果为 833，需两端统一后再改。
    实现上**不能**把乘积再舍入回 float32（否则 100×8.33f 会 round 成 833.0）。
    """
    return math.floor(_f32(cost) * _f32(rate))


def _parse_quick_buy_cost(value):
    """请求 resource 键值 → 宝石成本 int；负数/非整数/非法类型 → None。"""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        cost = value
    elif isinstance(value, str):
        s = value.strip()
        if not re.match(r"^[+-]?[0-9]+$", s):
            return None
        digits = s.lstrip("+-")
        # 保留原数字串的转换上限；int32 的位数约束只数有效位，不数前导零。
        if len(digits) > _QUICK_BUY_RAW_DIGITS_MAX:
            return None
        significant = digits.lstrip("0")
        if len(significant) > len(str(_QUICK_BUY_COST_MAX)):
            return None
        cost = int(significant or "0")
        if s.startswith("-"):
            cost = -cost
    elif isinstance(value, float):
        if not math.isfinite(value) or not value.is_integer():
            return None
        cost = int(value)
    else:
        return None
    if cost < 0 or cost > _QUICK_BUY_COST_MAX:
        return None
    return cost


@handler("Mall/quickBuyResource")
def mall_quick_buy_resource(uid, req):
    """普通建造资源不足「花钻石补资源」（客户端 OneClickBuyPackage →
    Mall/quickBuyResource）。

    **已核实契约（2026-12-21）**：OneClickBuyPackage.RequestQuicklyBuyResource
    发 POST Mall/quickBuyResource，请求 JSON 顶层只有 `resource` 对象，键
    mp/ammo/mre/part 的值是**宝石成本**（整数；只含缺口的资源，不是资源数量）。
    QuicklyBuyResourceHandle：WWW.get_text → ConnectionController.CheckONE
    （只认明文 [] / 1，否则弹错）→ 成功后本地
    UserInfo.AddUserResource(需增加资源量) + set_gem(gem - 总成本)，**不读响应
    JSON**。所以：
      · 成功必须返回 `[]` 且路由登记 gfserver.PLAIN_ACK_ROUTES（明文 ack）；
      · 服务端必须原子真实扣钻并发资源，否则本地与存档脱钩（重登回涨/回退）；
      · 资源量按客户端单精度公式：mp/ammo/mre = floor(float32(cost) *
        float32(8.33))，part = floor(float32(cost) * float32(2.77))。
    接受旧端发送的 JSON 字符串对象；显式空或非对象、非法成本和范围溢出均拒绝。
    缺 resource 或全零仍是旧版空操作，不扣钻不发资源。余额不足退回网关的
    明文错误提示，不能触发成功回调。
    """
    invalid = {"_quick_buy_error": "invalid-gems"}
    if not isinstance(req, dict):
        return invalid
    if "resource" not in req:
        _mall_post_commit_note("Mall/quickBuyResource 缺 resource，仅留痕")
        return []
    resource = req.get("resource")
    if isinstance(resource, str):
        try:
            resource = json.loads(resource)
        except (ValueError, RecursionError):
            return invalid
    if not isinstance(resource, dict) or not resource:
        return invalid
    costs = {}
    for key, raw in resource.items():
        k = str(key)
        cost = _parse_quick_buy_cost(raw)
        if cost == 0:
            continue
        if cost is not None and k in _QUICK_BUY_RATE:
            costs[k] = cost
            continue
        # 拒单只留运行诊断，不改 L1 或事务日志，也不记录客户端原始值。
        logging.getLogger(__name__).debug("Mall/quickBuyResource 非法宝石成本")
        return invalid
    if not costs:
        _mall_post_commit_note("Mall/quickBuyResource resource 全 0，仅留痕")
        return []
    limit = _QUICK_BUY_COST_MAX
    total = sum(costs.values())
    grants = {k: _quick_buy_resource_amount(cost, _QUICK_BUY_RATE[k])
              for k, cost in costs.items()}
    error = invalid

    def validate(d):
        nonlocal error
        if total > limit or any(not 0 < amount <= limit for amount in grants.values()):
            return False
        gems = _mall_gem_balance(d)
        if gems > limit:
            return False
        if gems < total:
            error = {"_quick_buy_error": "no-gems"}
            return False
        raw_u, raw_ex = d.get("user_info"), d.get("explore_info")
        u = raw_u if isinstance(raw_u, dict) else {}
        ex = raw_ex if isinstance(raw_ex, dict) else {}
        for key, amount in grants.items():
            primary = state._int_or_zero(u.get(key))
            secondary = state._int_or_zero(ex[key]) if ex.get(key) is not None else primary
            if not (0 <= primary <= limit - amount and 0 <= secondary <= limit - amount):
                return False
        return True

    def apply(d):
        state.add_res(d, gem=-total)
        state.add_wallet(d, **grants)
        return str(state.ui(d).get("gem") or 0)

    accepted, left = _mall_mutate(
        validate, apply,
        "Mall/quickBuyResource costs=%s total=%d grants=%s" % (costs, total, grants))
    if not accepted:
        return error
    _mall_post_commit_note("Mall/quickBuyResource costs=%s 实发=%s 剩余gem=%s"
                           % (costs, grants, left))
    return []


@handler("Mall/setMallSkinGift")
def mall_set_skin_gift(uid, req):
    """设置商城皮肤礼包的已选皮肤（客户端 RequestPushChoosedSkinInfo →
    Mall/setMallSkinGift）。

    信封：**json**（RequestPushChoosedSkinInfo 有 __Hotfix0_SuccessJsonHandleData；
    findmethod midx=109917.ctor / 109918.Request / 109919.SuccessJsonHandleData；
    clsfields meta 12194 fields=5：event_id / mall_ids / _c__Hotfix0_ctor /
    __Hotfix0_Request / __Hotfix0_SuccessJsonHandleData）。
    URL 实证：tools/_simrecon_requrls_map.out:483 `static+0xf20
    'Mall/setMallSkinGift'`；(0xf20-0x378)/8+111=484 = RequestUrls 字段索引
    484，打印为 PushChoosedSkinInfo（推送已选皮肤 = 设置商城皮肤礼包）。

    请求键：`event_id` + `mall_ids`（两者都是类字段名实证；JSON 键名未做
    键名级实证，但类字段名即契约 requestKeys，按此读取；mall_ids 的形状见
    _mall_ids_of）。requiredKeys 空 → 缺任一键只留痕不改档。
    响应键：**无实证**（keyscan 109919 --all 无输出）→ 回结构合法的空对象 {}。
    实机验证后再定形。

    落账：写 L1 mall_skin_gift_with_user_info（实测 0 行；官方基线
    tools/savepack/official_baseline.json 里该键也是 []，**行 schema 无任何
    实证**）→ 只落请求里已实证的两个键名 event_id / mall_ids，不添字段；
    同 event_id 幂等覆盖（重复推送同一 event 只保留最后一次选择）。
    event_id 存字符串，与 L1 其它 event 表（event_info / event_prize_got）
    的 id 键口径一致。
    """
    try:
        eid = int(req.get("event_id") or 0)
    except (TypeError, ValueError):
        eid = 0
    ids = _mall_ids_of(req.get("mall_ids"))
    if eid <= 0 or not ids:
        state.log_note("Mall/setMallSkinGift 请求不完整 req=%r"
                       % (str(req)[:200],))
        return {}

    def apply(d):
        rows = d.get("mall_skin_gift_with_user_info")
        if not isinstance(rows, list):
            rows = d["mall_skin_gift_with_user_info"] = []
        row = next((r for r in rows
                    if isinstance(r, dict)
                    and str(r.get("event_id")) == str(eid)), None)
        if row is None:
            row = {"event_id": str(eid), "mall_ids": []}
            rows.append(row)
        row["mall_ids"] = [str(i) for i in ids]
        return row["mall_ids"]

    got = state.mutate(apply, "Mall/setMallSkinGift event=%d mall_ids=%s"
                              % (eid, ",".join(str(i) for i in ids)))
    state.log_note("Mall/setMallSkinGift event=%d -> %s"
                   % (eid, json.dumps(got, ensure_ascii=False)))
    return {}


# ---------------------------------------------------------------- 拆解/内核商店
# 每用户内核商店购买数：{mall_id(str): {"count": int, "end_time": str}}。
# 5104 每期结束后 end_time 会变，按 end_time 判定新一期并清零计数。
SANGVIS_EXCHANGE_KEY = "sangvis_exchange_with_user"
SANGVIS_CORE_A = 512
SANGVIS_CORE_B = 513


def _sync_sangvis_cores(d):
    """把 512/513 数量镜像到 user_info.sangvisCoreA/B（客户端取这两个字段）。"""
    u = state.ui(d)
    u["sangvisCoreA"] = str(_item_num(d, SANGVIS_CORE_A))
    u["sangvisCoreB"] = str(_item_num(d, SANGVIS_CORE_B))


def _sangvis_reward_type_for_catalog(sangvis_id):
    """图鉴 id → 5100.reward_type（1/2 BOSS、3 精英、5 普通）。

    同一图鉴 id 在 5100 里可能有多条（不同池），取出现次数最多的一种；
    5100 查不到时按图鉴 id//1000 的星级回退（3→BOSS、2→精英、1→普通）。
    """
    counts = {}
    for r in sangvis_reward_map().values():
        # reward_type=2 的 sangvis_id 可能是多选池（"1001,1002"），按集合匹配。
        if str(sangvis_id) not in _sangvis_id_values(r.get("sangvis_id")):
            continue
        rt = str(r.get("reward_type") or "")
        if rt in SANGVIS_REWARD_TO_TYPE:
            counts[rt] = counts.get(rt, 0) + 1
    if counts:
        return max(counts, key=counts.get)
    return {3: "1", 2: "3", 1: "5"}.get(_sangvis_star(sangvis_id), "5")


def _sangvis_exchange_pairs(reward_type):
    """5097.exchange_num（列 17）→ [(item, num)]；缺表回退实测值。"""
    row = _sangvis_type_row_for(reward_type)
    try:
        pairs = [(i, n) for i, n in _colon_pairs(row[17])
                 if i > 0 and n > 0]
    except (IndexError, TypeError):
        pairs = []
    if pairs:
        return pairs
    return {"1": [(SANGVIS_CORE_A, 100)], "2": [(SANGVIS_CORE_A, 100)],
            "3": [(SANGVIS_CORE_A, 10)],
            "5": [(SANGVIS_CORE_B, 100)]}.get(str(reward_type), [])


def _retire_sangvis_ids(req):
    raw = req
    if isinstance(req, dict):
        for key in ("sangvises", "sangvis_list", "sangvis_ids", "ids"):
            if req.get(key) is not None:
                raw = req.get(key)
                break
    if isinstance(raw, dict):
        raw = list(raw.values())
    if not isinstance(raw, list):
        raw = [raw]
    out = []
    for v in raw:
        if isinstance(v, dict):
            v = v.get("sangvis_with_user_id") or v.get("id")
        s = str(v or "")
        if s.isdigit() and s not in out:
            out.append(s)
    return out


@handler("Sangvis/retireSangvis")
def sangvis_retire(uid, req):
    """拆解融合势力（实抓 mission_bodies.log:15490：
    {"sangvises":[12557144]}）。

    与 Gun/retireGun 同族，客户端 RequestRetireSangvisHandle 走明文 ack
    （动态补 PLAIN_ACK_ROUTES，理由见 _ensure_plain_ack），响应回 []。

    删行规则：锁定 / 在 9 槽编队里的单位跳过；删除前解绑芯片
    （sangvis_chip_with_user_info 的 sangvis_with_user_id/chip_slot 置 0，
    单位行 chip1/chip2 置 0）。按 5097.exchange_num 发 512/513；
    sangvis_capture_collect_info（图鉴）**不删**。
    """
    _ensure_plain_ack("Sangvis/retireSangvis")
    ids = _retire_sangvis_ids(req)
    if not ids:
        return []

    def apply(d):
        rows = d.get("sangvis_with_user_info") or []
        by_id = {str(r.get("id")): r for r in rows}
        removed, skipped, comp = [], [], []
        for key in ids:
            row = by_id.get(key)
            if row is None:
                skipped.append({"id": key, "why": "missing"})
                continue
            if str(row.get("is_locked") or "0") == "1":
                skipped.append({"id": key, "why": "locked"})
                continue
            if _sangvis_in_team(d, key):
                skipped.append({"id": key, "why": "in-team"})
                continue
            sid = row.get("sangvis_id")
            rt = _sangvis_reward_type_for_catalog(sid)
            # 解绑芯片（先解芯片再删单位，避免留下悬空引用）
            for c in d.get("sangvis_chip_with_user_info") or []:
                if str(c.get("sangvis_with_user_id") or "0") == key:
                    c["sangvis_with_user_id"] = "0"
                    c["chip_slot"] = "0"
            row["chip1"] = "0"
            row["chip2"] = "0"
            for iid, num in _sangvis_exchange_pairs(rt):
                state.add_item(d, iid, num)
                comp.append({"item": iid, "num": num})
            removed.append(key)
        keep = [r for r in rows
                if str(r.get("id")) not in set(removed)]
        rows[:] = keep
        _sync_sangvis_cores(d)
        return {"removed": removed, "skipped": skipped, "compensation": comp}

    res = state.mutate(apply, "Sangvis/retireSangvis %s" % ids)
    if not isinstance(res, dict):
        res = {"removed": [], "skipped": [], "compensation": []}
    state.log_note("Sangvis/retireSangvis -> removed=%s skipped=%s comp=%s"
                   % (res.get("removed"), json.dumps(res.get("skipped"),
                                                     ensure_ascii=False),
                      json.dumps(res.get("compensation"),
                                 ensure_ascii=False)))
    return []


def _sangvis_mall_rows(now):
    """当前有效 5104 行（StcSangvis_exchange_mall，7 列）。"""
    out = []
    for r in _stc_rows("5104"):
        try:
            start_ts, end_ts = int(_gasha_ts(r[5])), int(_gasha_ts(r[6]))
            row = {"id": int(r[0]), "cost_item": int(r[1]),
                   "cost_num": int(r[2]), "prize_id": int(r[3]),
                   "quota": int(r[4]),
                   # 5104 的 7 列里 start/end 是字符串（col_types "iiiiiss"），
                   # 按下发原文保留；epoch 另放 start_ts/end_ts 供内部判定。
                   "start_time": str(r[5]), "end_time": str(r[6]),
                   "start_ts": start_ts, "end_ts": end_ts,
                   "start_text": str(r[5]), "end_text": str(r[6])}
        except (IndexError, TypeError, ValueError):
            continue
        if start_ts <= now <= end_ts:
            out.append(row)
    out.sort(key=lambda x: x["id"])
    return out


def _sangvis_mall_state(d):
    st = d.get(SANGVIS_EXCHANGE_KEY)
    if not isinstance(st, dict):
        st = d[SANGVIS_EXCHANGE_KEY] = {}
    return st


def _sangvis_mall_bought(d, mall_id, end_text):
    rec = _sangvis_mall_state(d).get(str(mall_id))
    if not isinstance(rec, dict):
        return 0
    if str(rec.get("end_time") or "") != str(end_text):
        return 0                       # 换期：旧计数作废
    try:
        return max(0, int(rec.get("count") or 0))
    except (TypeError, ValueError):
        return 0


def _grant_mall_furniture(d, furniture_id, num=1):
    """商店发家具（与 Dorm/gasha_exchange 同口径）。"""
    rows = d.setdefault("furniture_with_user_info", [])
    ids = []
    nid = max([int(x.get("id") or 0) for x in rows]
              + [int(d.get("furniture_id_seq") or 0)]) + 1
    for _ in range(max(1, int(num))):
        rows.append({"id": str(nid), "dorm": "0", "x": -1, "y": -1,
                     "furniture_id": str(furniture_id)})
        ids.append(str(nid))
        nid += 1
    d["furniture_id_seq"] = nid - 1
    _refresh_dorm_meta(d)
    return ids


def _sangvis_mall_prize_available(prize_id):
    pid = str(prize_id or "0")
    try:
        pkg = _prize_package(pid)
        if (_package_has_grantable_content(pkg) and not _pkg_has_multi_pool(pkg)
                and (_prize_all_row(pid) is not None or prize_rows().get(pid))):
            return True
    except (TypeError, ValueError, KeyError, OverflowError):
        pass
    return any(isinstance(row, dict) and str(row.get("id")) == pid
               for table in ("skin", "furniture") for row in stc(table))


def _grant_sangvis_mall_prize(d, prize_id, num=1):
    """内核商店发奖：prize_info → 皮肤 → 家具（**推断的优先级**）。

    4204~4208 同时存在于 skin.json 与 furniture.json；4204 在 prize_info 里
    也有一行但没有任何奖励列（所以不能只按「id 存在」判定，必须看该行是否
    真能发出东西）。4341~4346 走 prize_info → item 1500340~1500345。

    2026-12-23 复核：has_prize 旧闸门只看 7 列（mp/ammo/mre/part/gun/item_ids），
    5104 全表有 553 行 7 列为空但 prize_all 全列仅有 sangvis（如 4216→3003、
    4219→3002、4222→1003）——这些行会落入 mall_prize_missing 不发放。现改为
    看 _prize_package(pid) 的完整内容闸门（_package_has_content；_grant_prize
    内部仍会按 _pkg_has_multi_pool 拒绝多值选择池整包）。4204~4208 在 prize_all
    全列都有 gift/item_ids 内容（如 4204→gift 400001-50），会由 _grant_prize 按
    全列包发放，不再回退皮肤/家具；只有全列无内容时才回退皮肤→家具。
    """
    pid = str(prize_id or "0")
    # 全列内容闸门（prize_all 优先，缺行时 _prize_package 自动回退 7 列投影）。
    # 7 列空但全列有 sangvis/gift 等内容的奖包以前会被漏掉。
    pkg_probe = None
    try:
        pkg_probe = _prize_package(pid)
    except (TypeError, ValueError, KeyError):
        pkg_probe = None
    if _package_has_content(pkg_probe):
        cap = []
        got = _grant_prize(d, pid, num, capture=cap)
        # 回显沿用同一份数：_grant_prize 只回 {'package': pid}（保持既有
        # 返回形状）；份数由本层附到 package 条目上，供
        # _sangvis_mall_got_package 按 num 缩放回显（Sangvis/exchangeMall
        # num>1 的响应 prize 与实际入账一致）。
        if num > 1:
            for e in got:
                if isinstance(e, dict) and "package" in e:
                    e["num"] = num
        # 前瞻（2026-12-22 复核）：把本次实际落账的 Package（已含家具实际
        # 实例 id / equips 等回写、已按 num 缩放）附给回显，避免重建占位。
        if cap:
            for e in got:
                if isinstance(e, dict) and "package" in e:
                    e["package_obj"] = cap[-1]
        if got:
            return got
        # 多值选择池整包被 _grant_prize 拒绝（got 空）→ 落到皮肤/家具/缺失
    skin = None
    try:
        for r in stc("skin"):
            if str(r.get("id")) == pid:
                skin = r
                break
    except (OSError, TypeError):
        skin = None
    if skin is not None:
        state.add_skin(d, int(pid))
        return [{"skin": int(pid), "num": 1}]
    try:
        for r in stc("furniture"):
            if str(r.get("id")) == pid:
                ids = _grant_mall_furniture(d, int(pid), num)
                return [{"furniture": int(pid), "num": num, "ids": ids}]
    except (OSError, TypeError):
        pass
    state.log_note("Sangvis/exchangeMall mall-prize-missing prize=%s" % pid)
    return [{"mall_prize_missing": pid}]


def _sangvis_mall_parse(req):
    """交换请求 → [(mall_id(str), num)]。兼容 mallData / id / mall_id / mallId。"""
    raw = None
    if isinstance(req, list):
        raw = req
    elif isinstance(req, dict):
        for key in ("mallData", "mall_data", "mallList", "mall_list"):
            if req.get(key) is not None:
                raw = req.get(key)
                break
    out = []

    def add(item):
        if isinstance(item, dict):
            mid = (item.get("id") or item.get("mall_id")
                   or item.get("mallId"))
            try:
                num = int(item.get("num") or item.get("count") or 1)
            except (TypeError, ValueError):
                num = 1
        else:
            mid, num = item, 1
        s = str(mid or "")
        if s.isdigit() and num > 0:
            out.append((s, num))

    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except (TypeError, ValueError):
            raw = None
    if isinstance(raw, list):
        for item in raw:
            add(item)
    elif isinstance(raw, dict):
        if any(k in raw for k in ("id", "mall_id", "mallId")):
            add(raw)
        else:
            for mid, num in raw.items():
                add({"id": mid, "num": num})
    if not out and isinstance(req, dict):
        mid = req.get("id") or req.get("mall_id") or req.get("mallId")
        if mid is not None:
            add({"id": mid, "num": req.get("num") or 1})
    return out


def _sangvis_mall_got_package(got):
    """_grant_sangvis_mall_prize 的发放清单 → Package 形状（响应 prize 用）。

    got 元素形态：{mp/ammo/mre/part}、{item, num}、{gun, num}、
    {skin, num}、{furniture, num, ids}。这里逐项回填成 Package，保证客户端
    结果页显示的内容与服务端实际入账一致（家具给对象数组，见 _grant_package
    对 GetPackage 的实证）。
    """
    pkg = _package()
    for e in got or []:
        if not isinstance(e, dict):
            continue
        if "package" in e:
            # 2026-12-21：_grant_prize 改为完整奖包落账后返回
            # {"package": pid}（num>1 时附 num）；_grant_sangvis_mall_prize
            # 把本次实际落账 Package（capture，已缩放/已回写家具实例 id 与
            # equips）放进 package_obj。
            # 2026-12-22 复核：实际 Package 缺失时不得再用 _prize_package 现场
            # 重建占位（家具 dorm_with_user_id=0 / 缺 equips，会冒充实际发放），
            # 只留痕跳过；正常路径 package_obj 恒存在。
            actual = e.get("package_obj")
            if isinstance(actual, dict):
                _pkg_merge_full(pkg, actual)
            else:
                state.log_note("Sangvis/exchangeMall prize=%s 缺实际 Package，"
                               "不重建占位" % e.get("package"))
            continue
        if "skin" in e:
            s = str(e.get("skin") or "").strip()
            if s.isdigit():
                pkg["skin"] = (str(pkg.get("skin") or "") + "," + s).strip(",")
        elif "furniture" in e:
            try:
                fid = int(e.get("furniture"))
            except (TypeError, ValueError):
                continue
            for i in e.get("ids") or []:
                try:
                    did = int(i)
                except (TypeError, ValueError):
                    continue
                pkg["furniture"] = list(pkg.get("furniture") or []) + [
                    {"dorm_with_user_id": did, "furniture_id": fid}]
        elif "gun" in e:
            try:
                pkg["gun_id"] = list(pkg.get("gun_id") or []) + [int(e["gun"])]
            except (TypeError, ValueError):
                pass
        elif "item" in e:
            try:
                chunk = "%d-%d" % (int(e["item"]), int(e.get("num") or 0))
            except (TypeError, ValueError):
                continue
            pkg["item_ids"] = (str(pkg.get("item_ids") or "") + "," + chunk).strip(",")
        else:
            for k in ("mp", "ammo", "mre", "part", "user_exp", "gem", "core"):
                if k in e:
                    try:
                        pkg[k] = int(pkg.get(k) or 0) + int(e[k])
                    except (TypeError, ValueError):
                        pass
    return pkg


def _sangvis_mall_list_payload(d):
    """Sangvis/getMallList 响应：根**必须是数组**，元素 {id, num}。

    RequestExchangeMallList::SuccessJsonHandleData（0x2b156f4）：
      · json.IsArray()（0x2b15798）为 false 直接 ret（0x2b15f18）→ 商店空；
      · 逐元素 get_Item("id") → SangvisChangeMallData::Init；
      · Init（0x32134e4）只再读 "num"（"num" → +0x38），
        get_cycleNum = quota - num（0x3213484）⇒ num = 已兑换次数（bought）。
    其余列（cost_item/cost_num/prize_id/quota/start/end）由客户端本地 5104
    表补齐，不需要下发。
    """
    now = state.now()
    out = []
    for r in _sangvis_mall_rows(now):
        out.append({"id": int(r["id"]),
                    "num": int(_sangvis_mall_bought(d, r["id"],
                                                    r["end_text"]))})
    return out


@handler("Sangvis/getMallList")
def sangvis_get_mall_list(uid, req):
    """内核商店列表（实抓请求体是版本 hash 串，json.loads 后为 {}）。

    响应是数组 [{id, num}, ...]（见 _sangvis_mall_list_payload）；coreA/coreB
    只作为 L1 user_info 镜像同步，不放进响应。
    """
    d = l1()
    u = state.ui(d)
    if (str(u.get("sangvisCoreA") or "") != str(_item_num(d, SANGVIS_CORE_A))
            or str(u.get("sangvisCoreB") or "") != str(_item_num(d, SANGVIS_CORE_B))):
        state.mutate(_sync_sangvis_cores, "Sangvis/getMallList 同步内核数量")
        d = state.load()
    return _sangvis_mall_list_payload(d)


@handler("Sangvis/exchangeMall")
def sangvis_exchange_mall(uid, req):
    """内核商店兑换（RequestSangvisExchangeMall，字段 mallData）。

    整单校验：行在有效期内、quota 未超、cost_num*num 足够，才扣 512/513
    并发奖；任一条件不满足则整单拒绝（不扣料）。购买数写入
    d[SANGVIS_EXCHANGE_KEY][mall_id] = {count, end_time}。

    响应（RequestSangvisExchangeMall::SuccessJsonHandleData 0x282689c）：
      · status：get_Int 必须 == 1，否则弹 MessageBox（0x2826a30）；
      · prize：可选，**数组**，逐元素按 Package 解析（0x28269a0 get_Item
        →0x2826afc 逐元素/0x2826cac Package::.ctor）。发单个对象会被当字典
        枚举，元素是 KeyValuePair`2，强转 JsonData 抛 InvalidCastException。
      · sangvis_info：可选，本表没有铁血单位奖，不下发。
    status==1 时客户端会本地扣 mall_id 对应的 cost（0x2826ee0），所以服务端
    必须同步扣，否则双扣/脱钩（已在 apply 里扣）。
    """
    wants = _sangvis_mall_parse(req)
    if not wants:
        return {"status": 0}
    plan = []
    reason = ""

    def reject(why):
        nonlocal reason
        reason = why
        return False

    def validate(d):
        rows = {str(r["id"]): r for r in _sangvis_mall_rows(state.now())}
        planned = {}
        totals = {}
        for mid, num in wants:
            r = rows.get(mid)
            if r is None:
                return reject("not-active:%s" % mid)
            bought = _sangvis_mall_bought(d, mid, r["end_text"]) + planned.get(mid, 0)
            if bought + num > r["quota"]:
                return reject("quota:%s %d+%d>%d" % (mid, bought, num, r["quota"]))
            if not _sangvis_mall_prize_available(r["prize_id"]):
                return reject("prize:%s" % mid)
            planned[mid] = planned.get(mid, 0) + num
            coin = r["cost_item"]
            need = r["cost_num"] * num
            totals[coin] = totals.get(coin, 0) + need
            if _item_num(d, coin) < totals[coin]:
                return reject("cost:%d<%d" % (_item_num(d, coin), totals[coin]))
            plan.append((r, num, need))
        return True

    def apply(d):
        # 先扣整单，再发奖，避免把本次奖品当成可用初始余额。
        got = []
        for r, _num, need in plan:
            state.add_item(d, r["cost_item"], -need)
        for r, num, _need in plan:
            got += _grant_sangvis_mall_prize(d, r["prize_id"], num)
            st = _sangvis_mall_state(d)
            st[str(r["id"])] = {
                "count": _sangvis_mall_bought(d, r["id"], r["end_text"]) + num,
                "end_time": r["end_text"]}
        _sync_sangvis_cores(d)
        # prize 回显用**实际发放清单**构造 Package（含家具/皮肤），
        # 与服务端入账严格一致。必须是**数组**：SuccessJsonHandleData 会
        # `foreach (JsonData p in json["prize"])` 逐元素当 Package 处理；
        # 发单个对象时 LitJson 的枚举器产出 KeyValuePair`2，强转 JsonData
        # 直接抛 InvalidCastException（2026-10-20 19:23:27 crashlog 实证：
        # "Unable to cast object of type 'KeyValuePair`2' to type 'JsonData'"，
        # 栈顶 RequestSangvisExchangeMall.SuccessJsonHandleData）。
        return {"why": "", "got": got,
                "prize": [_sangvis_mall_got_package(got)]}

    ok, res = state.mutate_if(validate, apply, "Sangvis/exchangeMall %s" % wants)
    if not ok:
        state.log_note("Sangvis/exchangeMall 未落账 %s 原因=%s" % (wants, reason))
        return {"status": 0}
    if res.get("got"):
        state.log_note("Sangvis/exchangeMall -> %s"
                       % json.dumps(res["got"], ensure_ascii=False))
    return {"status": 1, "prize": res.get("prize") or _package()}


@handler("Sangvis/teamSangvis")
def sangvis_team_sangvis(uid, req):
    """铁血编队保存（编成→融合势力队→保存）。实抓（requests.log:130828）：

      {"team_id":4,"team_set":{"1":{"sangvis_with_user_id":11808446,
                                    "position":8}, …, "9":{…0,0}}}

    **响应必须是明文 ack `[]`**（已挂 PLAIN_ACK_ROUTES）：
      · 症状实证：未注册时回 `#`+gzip 兜底对象，客户端弹
        「程序运行错误！请重新登录！」（实机 s16_teal.png）；该弹窗正是
        CheckONE 失败路径（handlers.py 里 Gun/teamGun 的同一现象），且
        crashlog 里**没有**任何 LitJson 异常——与「按 JSON 解析失败」区分开；
      · 同族口径：Gun/teamGun 是同一件事的人形版（team_id + team_set 全表），
        明文 `[]`（已实机验证）。
    请求体与 L1 的 sangvis_team_with_user_info 行**逐字段同形**（该表既有行：
    {"info":{"1":{"sangvis_with_user_id":…,"position":…},…},"id":…,"user_id":…,
    "team_id":"4","ammo":"0","mre":"0"}），所以按 team_id 找到该行、整体替换
    info 即可（同 gun_team_gun 的「整表提交」语义）。
    """
    tid = str(req.get("team_id") or "")
    ts = req.get("team_set")

    def apply(d):
        if not tid or not isinstance(ts, dict):
            return 0
        for row in d.get("sangvis_team_with_user_info") or []:
            if str(row.get("team_id") or "") != tid:
                continue
            info = {}
            for slot, val in ts.items():
                val = val if isinstance(val, dict) else {}
                info[str(slot)] = {
                    "sangvis_with_user_id":
                        str(val.get("sangvis_with_user_id") or "0"),
                    "position": str(val.get("position") or "0")}
            row["info"] = info
            return 1
        return 0

    n = state.mutate(apply, "Sangvis/teamSangvis team=%s" % tid)
    if n:
        state.log_note("Sangvis/teamSangvis team=%s -> 已落 L1" % tid)
    return []


# ---------------------------------------------------------------- 芯片（S8）
# chip_with_user_info 是 {chip_id(str): 行}；行内含 chip_exp / chip_level。
# 强化经验换算没有抓到官方公式，下面按 game_config 的四个系数实现（**推断**）：
#   basic_ratio（2:50/3:100/4:200/5:300）+ indeed_ratio（2:1/3:1/4:2/5:3）
#   + change_ratio(0.8，异色) + same_color_bonus(120，同色)
# 等级经验阈值同样未定案，暂用 100 经验/级、上限 squad_chip_max_lv=20。
SQUAD_CHIP_EXP_PER_LEVEL = 100


def _chip_rows(d):
    rows = d.get("chip_with_user_info")
    if not isinstance(rows, dict):
        rows = d["chip_with_user_info"] = {}
    return rows


def _chip_row(d, key):
    return _chip_rows(d).get(str(key)) if key is not None else None


def _chip_color(chip_id):
    """芯片颜色/稀有度（2~5）。没有表可依，暂按 id 首位夹到 2..5（推断）。"""
    s = str(chip_id or "")
    try:
        return min(5, max(2, int(s[0])))
    except (IndexError, ValueError):
        return 2


def _chip_cfg_map(name):
    """game_config 的 "2:50,3:100" → {2: 50, 3: 100}。"""
    return {int(k): int(v) for k, v in
            _colon_pairs(_game_config_str(name, ""))}


def _chip_add_exp(row, exp):
    if row is None or exp <= 0:
        return 0
    max_lv = _game_config_int("squad_chip_max_lv", 20)
    cur_exp = int(row.get("chip_exp") or 0) + int(exp)
    row["chip_exp"] = str(cur_exp)
    cur_lv = int(row.get("chip_level") or 1)
    lv = cur_exp // SQUAD_CHIP_EXP_PER_LEVEL + 1
    row["chip_level"] = str(min(max_lv, max(cur_lv, lv)))
    return int(exp)


def _chip_ids(req):
    raw = None
    if isinstance(req, list):
        raw = req
    elif isinstance(req, dict):
        for key in ("chip_ids", "chips", "chip_list", "chipIds"):
            if req.get(key) is not None:
                raw = req.get(key)
                break
        if raw is None and req.get("chip_id") is not None:
            raw = [req.get("chip_id")]
    if isinstance(raw, dict):
        raw = list(raw.keys())
    if not isinstance(raw, list):
        raw = [raw]
    out = []
    for v in raw:
        if isinstance(v, dict):
            v = v.get("chip_id") or v.get("id") or v.get("chip_with_user_id")
        s = str(v or "")
        if s and s not in out:
            out.append(s)
    return out


def _chip_payload(d):
    u = state.ui(d)
    rows = list(_chip_rows(d).values())
    return {"chip_with_user_info": _chip_rows(d),
            "chips": rows,
            "lock_chips": [r.get("chip_id") for r in rows
                           if str(r.get("is_locked") or "0") == "1"],
            "unlock_chips": [r.get("chip_id") for r in rows
                             if str(r.get("is_locked") or "0") != "1"],
            "item_with_user_info": d.get("item_with_user_info", []),
            "user_info": u,
            "mp": u.get("mp"), "ammo": u.get("ammo"),
            "mre": u.get("mre"), "part": u.get("part")}


@handler("Sangvis/equipChip")
def sangvis_equip_chip(uid, req):
    """芯片装备/卸下（RequestSangvisEquipChip 字段 chipIndex / onOff）。

    请求字段只有 chipIndex / onOff，没有明确的 chip id；兼容传入
    chip_with_user_id / chip_id。chipIndex 为 1/2 且 onOff=0 时视为卸下该槽；
    其余情况把 chipIndex 当 chip id。响应回单位表 + 芯片表超集。
    """
    key = str(req.get("sangvis_with_user_id")
              or req.get("sangvis_with_user_id_from") or "")
    raw_index = req.get("chipIndex")
    chip_id = (req.get("chip_with_user_id") or req.get("chip_id")
               or req.get("chipCfgId"))
    try:
        on = bool(int(req.get("onOff") or 0))
    except (TypeError, ValueError):
        on = False
    slot = None
    if raw_index is not None:
        try:
            iv = int(raw_index)
        except (TypeError, ValueError):
            iv = 0
        if iv in (1, 2):
            slot = iv
        elif chip_id is None:
            chip_id = iv

    def apply(d):
        unit = _sangvis_row(d, key)
        if unit is None:
            return {"why": "no-sangvis"}
        chips = _chip_rows(d)
        if not on:
            # 卸下：优先按槽清，其次按 chip id 找该单位名下的芯片
            done = False
            for i in (1, 2):
                field = "chip%d" % i
                cid = str(unit.get(field) or "0")
                if cid in ("", "0"):
                    continue
                if slot is not None and slot != i:
                    continue
                row = chips.get(cid)
                if row is not None:
                    row["sangvis_with_user_id"] = "0"
                    row["chip_slot"] = "0"
                unit[field] = "0"
                done = True
            if not done and chip_id is not None:
                row = chips.get(str(chip_id))
                if row is not None:
                    row["sangvis_with_user_id"] = "0"
                    row["chip_slot"] = "0"
            return {"why": ""}
        if chip_id is None:
            return {"why": "no-chip-id"}
        cid = str(chip_id)
        row = chips.get(cid)
        if row is None:
            return {"why": "chip-not-owned"}
        # 目标槽：请求 chip_slot / 空闲槽
        if slot is None:
            slot = 1 if str(unit.get("chip1") or "0") in ("", "0") else 2
        field = "chip%d" % slot
        old = str(unit.get(field) or "0")
        if old not in ("", "0") and old != cid:
            oldrow = chips.get(old)
            if oldrow is not None:
                oldrow["sangvis_with_user_id"] = "0"
                oldrow["chip_slot"] = "0"
        # 同一个芯片还在别的槽/别的单位上：先解绑
        for i in (1, 2):
            if str(unit.get("chip%d" % i) or "0") == cid:
                unit["chip%d" % i] = "0"
        for other in d.get("sangvis_with_user_info") or []:
            if other is unit:
                continue
            for i in (1, 2):
                if str(other.get("chip%d" % i) or "0") == cid:
                    other["chip%d" % i] = "0"
        unit[field] = cid
        row["sangvis_with_user_id"] = key
        row["chip_slot"] = str(slot)
        return {"why": ""}

    res = state.mutate(apply, "Sangvis/equipChip sv=%s chip=%s on=%s slot=%s"
                             % (key, chip_id, on, slot))
    if not isinstance(res, dict):
        res = {"why": "err"}
    if res.get("why"):
        state.log_note("Sangvis/equipChip 未生效 sv=%s chip=%s on=%s 原因=%s"
                       % (key, chip_id, on, res["why"]))
    d = state.load()
    out = _chip_payload(d)
    out["sangvis_with_user"] = _sangvis_row(d, key) or {}
    out["sangvis_with_user_info"] = d.get("sangvis_with_user_info", [])
    out["sangvis_chip_with_user_info"] = d.get("sangvis_chip_with_user_info", [])
    return out


@handler("Chip/addChip")
def chip_add_chip(uid, req):
    """芯片入库（实抓 {"chip_ids":[11010],"item_14_num":60,"item_15_num":0}）。

    扣 item 14/15（请求给多少扣多少；不足整单拒绝），把 chip_ids 写进
    chip_with_user_info（缺 is_locked 的补 "0"）。
    """
    ids = _chip_ids(req)
    try:
        need14 = int(req.get("item_14_num") or 0)
        need15 = int(req.get("item_15_num") or 0)
    except (TypeError, ValueError):
        need14 = need15 = 0

    def apply(d):
        if need14 and _item_num(d, 14) < need14:
            return {"why": "item14:%d<%d" % (_item_num(d, 14), need14)}
        if need15 and _item_num(d, 15) < need15:
            return {"why": "item15:%d<%d" % (_item_num(d, 15), need15)}
        if need14:
            state.add_item(d, 14, -need14)
        if need15:
            state.add_item(d, 15, -need15)
        rows = _chip_rows(d)
        added = []
        for cid in ids:
            if cid in rows:
                continue
            rows[cid] = {"user_id": str(state.ui(d).get("id") or ""),
                         "chip_id": cid, "chip_exp": "0",
                         "chip_level": "1", "is_locked": "0"}
            added.append(cid)
        return {"why": "", "added": added}

    res = state.mutate(apply, "Chip/addChip ids=%s item14=%d item15=%d"
                             % (ids, need14, need15))
    if not isinstance(res, dict):
        res = {"why": "err"}
    if res.get("why"):
        state.log_note("Chip/addChip 未落账 ids=%s 原因=%s"
                       % (ids, res["why"]))
    return _chip_payload(state.load())


@handler("Chip/strengthen")
def chip_strengthen(uid, req):
    """芯片强化（实抓 {"chip_id":11010,"item_14_num":540,"item_15_num":0}）。

    item 14/15 → 经验换算未抓到官方公式，暂按 14=10 exp / 15=100 exp
    （**推断值**，实机对照后再改常量）。升级上限 squad_chip_max_lv。
    """
    cid = str(req.get("chip_id") or req.get("chip_with_user_id") or "")
    try:
        n14 = int(req.get("item_14_num") or 0)
        n15 = int(req.get("item_15_num") or 0)
    except (TypeError, ValueError):
        n14 = n15 = 0

    def apply(d):
        row = _chip_row(d, cid)
        if row is None:
            return {"why": "no-chip"}
        if n14 and _item_num(d, 14) < n14:
            return {"why": "item14:%d<%d" % (_item_num(d, 14), n14)}
        if n15 and _item_num(d, 15) < n15:
            return {"why": "item15:%d<%d" % (_item_num(d, 15), n15)}
        if n14:
            state.add_item(d, 14, -n14)
        if n15:
            state.add_item(d, 15, -n15)
        add = _chip_add_exp(row, n14 * 10 + n15 * 100)
        return {"why": "", "add": add}

    res = state.mutate(apply, "Chip/strengthen chip=%s item14=%d item15=%d"
                             % (cid, n14, n15))
    if not isinstance(res, dict):
        res = {"why": "err"}
    if res.get("why"):
        state.log_note("Chip/strengthen 未落账 chip=%s 原因=%s"
                       % (cid, res["why"]))
    out = _chip_payload(state.load())
    out["chip_add_exp"] = int(res.get("add") or 0)
    return out


@handler("Chip/strengthenMax")
def chip_strengthen_max(uid, req):
    """一键强化到 squad_chip_max_lv 或材料耗尽（item 15 优先、item 14 兜底）。"""
    cid = str(req.get("chip_id") or req.get("chip_with_user_id") or "")

    def apply(d):
        row = _chip_row(d, cid)
        if row is None:
            return {"why": "no-chip"}
        max_lv = _game_config_int("squad_chip_max_lv", 20)
        cur_lv = int(row.get("chip_level") or 1)
        if cur_lv >= max_lv:
            return {"why": "", "add": 0}
        want = max(0, max_lv * SQUAD_CHIP_EXP_PER_LEVEL
                   - int(row.get("chip_exp") or 0))
        have15, have14 = _item_num(d, 15), _item_num(d, 14)
        use15 = min(have15, (want + 99) // 100)
        want -= use15 * 100
        use14 = min(have14, max(0, (want + 9) // 10))
        if use15:
            state.add_item(d, 15, -use15)
        if use14:
            state.add_item(d, 14, -use14)
        add = _chip_add_exp(row, use15 * 100 + use14 * 10)
        return {"why": "", "add": add}

    res = state.mutate(apply, "Chip/strengthenMax chip=%s" % cid)
    if not isinstance(res, dict):
        res = {"why": "err"}
    out = _chip_payload(state.load())
    out["chip_add_exp"] = int(res.get("add") or 0)
    return out


@handler("Chip/change")
def chip_change(uid, req):
    """芯片转换/替换（请求字段未实抓；兼容 old_chip_id/new_chip_id）。

    把 old chip 的经验/等级搬到 new chip（new 不能已存在），并按
    squad_chip_rotate_cost 扣 item 14。形状属最小安全实现（见 unresolved）。
    """
    old = str(req.get("old_chip_id") or req.get("chip_id")
              or req.get("chip_with_user_id") or "")
    new = str(req.get("new_chip_id") or req.get("target_chip_id")
              or req.get("new_id") or "")

    def apply(d):
        rows = _chip_rows(d)
        oldrow = rows.get(old)
        if oldrow is None:
            return {"why": "no-old"}
        if str(oldrow.get("is_locked") or "0") == "1":
            return {"why": "locked"}
        if not new:
            return {"why": "no-new"}
        if new in rows:
            return {"why": "new-exists"}
        cost = _chip_cfg_map("squad_chip_rotate_cost").get(
            _chip_color(new), 0)
        if cost and _item_num(d, 14) < cost:
            return {"why": "item14:%d<%d" % (_item_num(d, 14), cost)}
        if cost:
            state.add_item(d, 14, -cost)
        row = dict(oldrow)
        row["chip_id"] = new
        rows.pop(old, None)
        rows[new] = row
        # 单位 chip1/chip2 引用同步换号
        for u in d.get("sangvis_with_user_info") or []:
            for i in (1, 2):
                if str(u.get("chip%d" % i) or "0") == old:
                    u["chip%d" % i] = new
        return {"why": ""}

    res = state.mutate(apply, "Chip/change old=%s new=%s" % (old, new))
    if not isinstance(res, dict):
        res = {"why": "err"}
    if res.get("why"):
        state.log_note("Chip/change 未落账 old=%s new=%s 原因=%s"
                       % (old, new, res["why"]))
    return _chip_payload(state.load())


@handler("Chip/retire")
def chip_retire(uid, req):
    """芯片拆解：按 squad_chip_abandon_resource 发四资源（颜色按 id 首位推断）。"""
    ids = _chip_ids(req)

    def apply(d):
        rows = _chip_rows(d)
        table = {}
        for chunk in _game_config_str("squad_chip_abandon_resource", "").split("|"):
            kv = chunk.split(":", 1)
            if len(kv) != 2 or not kv[0].isdigit():
                continue
            vals = [int(x) for x in kv[1].split(",") if x.strip().isdigit()]
            if len(vals) >= 4:
                table[int(kv[0])] = vals[:4]
        got = []
        for cid in ids:
            row = rows.get(cid)
            if row is None:
                continue
            if str(row.get("is_locked") or "0") == "1":
                continue                   # 锁定芯片不参与拆解
            rows.pop(cid, None)
            vals = table.get(_chip_color(cid), [0, 0, 0, 0])
            state.add_wallet(d, mp=vals[0], ammo=vals[1],
                             mre=vals[2], part=vals[3])
            got.append({"chip": cid, "resource": vals})
            for u in d.get("sangvis_with_user_info") or []:
                for i in (1, 2):
                    if str(u.get("chip%d" % i) or "0") == cid:
                        u["chip%d" % i] = "0"
        return got

    got = state.mutate(apply, "Chip/retire %s" % ids)
    if got:
        state.log_note("Chip/retire -> %s"
                       % json.dumps(got, ensure_ascii=False))
    out = _chip_payload(state.load())
    out["retire"] = got or []
    return out


def _chip_lock_id_list(value):
    """请求里的芯片 id 列表 → 去重后的字符串列表（字符串/数字都吃）。"""
    out = []
    if isinstance(value, (list, tuple)):
        for x in value:
            if isinstance(x, dict):
                x = x.get("chip_id") or x.get("id") or x.get("chip_with_user_id")
            s = str(x).strip() if x is not None else ""
            if s and s not in out:
                out.append(s)
    elif value not in (None, ""):
        for tok in str(value).split(","):
            s = tok.strip()
            if s and s not in out:
                out.append(s)
    return out


@handler("Chip/changeLock")
def chip_change_lock(uid, req):
    """芯片上锁/解锁（重装部队芯片列表的锁图标，RequestSquadChipLock）。

    信封：**plain** —— 反汇编证据（磁盘明文，2026-12-21 复核）：
      * 发送端 RequestSquadChipLock::Request（meta 95456 / VA 0x2633be0）
        在 0x2633f20 取 RequestUrls 静态字段 +0xa00（tools/_round2/
        _urls_full.txt = "Chip/changeLock"），JsonWriter 依次写
        `user_id`、`lock_chips` 数组（[this+#0x38] 元素 +0x10）、
        `unlock_chips` 数组（[this+#0x40]）→ 请求体是
        {"user_id":…,"lock_chips":[…],"unlock_chips":[…]}；旧版读的
        chip_id / chip_with_user_id 请求里没有。
      * 回调 RequestSquadChipLock::SuccessHandleData（meta 95457 /
        VA 0x2633f9c）在 0x2634030 调 WWW::get_text → 0x2634064 调
        CheckONE(0x27ab950)，tbz w0,#0 失败跳 0x2634158；成功路径只按
        自己的 lock_chips/unlock_chips 列表把本地行 [x22,#0x60] 置 1/0，
        全程无 JsonData / Package::GetPackage 读取 → 必须 return [] 且
        登记进 gfserver.PLAIN_ACK_ROUTES。

    落账：lock_chips 显式置 is_locked="1"、unlock_chips 显式置 "0"（不做
    1↔0 取反，重复上锁保持锁定，与 Gun/Equip changeLock 同口径）；不存在
    的 chip 忽略；空请求只留痕并 return []。
    """
    lock = _chip_lock_id_list(req.get("lock_chips"))
    unlock = _chip_lock_id_list(req.get("unlock_chips"))
    if not lock and not unlock:
        state.log_note("Chip/changeLock 空请求 req=%r" % (req,))
        return []

    def apply(d):
        rows = _chip_rows(d)
        hit = 0
        for cid in lock:
            row = rows.get(cid)
            if isinstance(row, dict):
                row["is_locked"] = "1"
                hit += 1
        for cid in unlock:
            row = rows.get(cid)
            if isinstance(row, dict):
                row["is_locked"] = "0"
                hit += 1
        return hit

    n = state.mutate(apply, "Chip/changeLock lock=%s unlock=%s"
                     % (lock, unlock))
    state.log_note("Chip/changeLock lock=%d unlock=%d 命中=%s"
                   % (len(lock), len(unlock), n))
    return []


# 客户端把 UnlockChip / UpgradeChip / UpgradeChipList 当推送类接口
# （RequestPushUnlockChips.chip_ids / RequestPushUpgradeChip.chip_id）。
# 这里注册成幂等的「确保存在/升一级」并回整表；客户端从不调用也无副作用。
@handler("UnlockChip")
def unlock_chip(uid, req):
    ids = _chip_ids(req)

    def apply(d):
        rows = _chip_rows(d)
        for cid in ids:
            if cid not in rows:
                rows[cid] = {"user_id": str(state.ui(d).get("id") or ""),
                             "chip_id": cid, "chip_exp": "0",
                             "chip_level": "1", "is_locked": "0"}
        return dict(rows)

    state.mutate(apply, "UnlockChip %s" % ids)
    return _chip_payload(state.load())


@handler("UpgradeChip")
def upgrade_chip(uid, req):
    cid = str(req.get("chip_id") or req.get("chip_with_user_id") or "")

    def apply(d):
        row = _chip_row(d, cid)
        if row is None:
            return {"why": "no-chip"}
        max_lv = _game_config_int("squad_chip_max_lv", 20)
        row["chip_level"] = str(min(max_lv,
                                    int(row.get("chip_level") or 1) + 1))
        return {"why": ""}

    res = state.mutate(apply, "UpgradeChip chip=%s" % cid)
    if isinstance(res, dict) and res.get("why"):
        state.log_note("UpgradeChip 未生效 chip=%s" % cid)
    return _chip_payload(state.load())


@handler("UpgradeChipList")
def upgrade_chip_list(uid, req):
    return _chip_payload(state.load())


# ---------------------------------------------------------------- 后勤（写）

def _operation_stc_row(op_id):
    """operation_info STC 行（id/int 都是字符串值）。"""
    for r in stc("operation_info"):
        if str(r.get("id")) == str(op_id):
            return r
    return None


def _operation_gain(d, batches, stc_row):
    """STC 单轮基准按千分比取整后乘批次，避免 1200 × 1.005 截成 1205。
    APPROX：沿用指挥官等级口径（152 级面板 500→545/900→981）。
    客户端 GetLogisticsResourceAfterFactor 查功能技能，尚未证实与等级等价。"""
    level = int(state.ui(d).get("lv") or 1)
    factor = 1000 + min(90, max(level, 1))
    gain = {}
    for k in ("mp", "ammo", "mre", "part"):
        base = int(float((stc_row or {}).get(k, 0) or 0))
        if base:
            gain[k] = (base * factor // 1000) * max(0, int(batches))
    return gain


@handler("Operation/startOperation")
def start_operation(uid, req):
    """安排后勤。请求键反汇编 RequestStartOperation::Request 定案：
    {team_id, operation_id, max_level, exec_num}（exec_num=连续安排批次数，
    客户端倒计时 = start_time + duration*exec_num）。"""
    team_id = str(req.get("team_id") or 0)
    op_id = str(req.get("operation_id") or 0)
    exec_num = max(1, int(req.get("exec_num") or 1))

    def apply(d):
        rows = d.setdefault("operation_act_info", [])
        rows[:] = [r for r in rows if str(r.get("team_id")) != team_id]
        row = {"id": state.next_id(d, "operation_act_info"),
               "operation_id": op_id, "user_id": str(uid),
               "team_id": team_id, "start_time": str(state.now()),
               "exec_num": str(exec_num)}
        rows.append(row)
        return row

    row = state.mutate(apply, "Operation/startOperation op=%s team=%s exec=%d"
                       % (op_id, team_id, exec_num))
    d = state.load()
    return {"operation_act_info": d.get("operation_act_info", []),
            "user_info": state.ui(d)}


@handler("Operation/finishOperation")
def finish_operation(uid, req):
    """OperationAction.RequestFinishOperationHandle 逐项读掉落和大成功，
    每项按本地表加一轮资源，循环后清队。已结算的重试回空数组。"""
    op_id = str(req.get("operation_id") or 0)
    stc_row = _operation_stc_row(op_id)

    def apply(d):
        rows = d.get("operation_act_info") or []
        row = None
        for r in rows:
            if str(r.get("operation_id")) == op_id:
                row = r
                break
        if row is None:
            return 0, {}
        batches = max(1, int(row.get("exec_num") or 1))
        gain = _operation_gain(d, batches, stc_row)
        state.add_wallet(d, **gain)
        rows.remove(row)
        # 任务进度：后勤完成一次（5189 operation「累计后勤支援」/5188
        # operation 行）。只在本行真的存在并结算完时记，早退（row is None）
        # 不记；abortOperation 是中止，不算完成，故那里不埋点。
        _quest_tick(d, "operation")
        return batches, gain

    batches, gain = state.mutate(
        apply, "Operation/finishOperation op=%s" % op_id)
    state.log_note("Operation/finishOperation op=%s gain=%r" % (op_id, gain))
    # APPROX：沿用普通成功、无额外掉落。item_id 必须为字符串，big_success 走布尔转换。
    return [{"item_id": "0", "big_success": 0} for _ in range(batches)]


@handler("Operation/abortOperation")
def abort_operation(uid, req):
    """中止后勤。请求 {operation_id}。客户端文案：中止只发已完成批次的奖励
    —— completed = elapsed // duration（封顶 exec_num）。
    响应根是数组（RequestAbortOperation.SuccessJsonHandleData 对根做
    get_Count/get_Item(int) 迭代，读 item_id/big_success；回 dict 会抛
    "not a dictionary"）。道具掉落暂缺表 → 空数组；四资源收益在服务端
    照发（客户端本地有预测，重登对齐）。"""
    op_id = str(req.get("operation_id") or 0)
    stc_row = _operation_stc_row(op_id)

    def apply(d):
        rows = d.get("operation_act_info") or []
        row = None
        for r in rows:
            if str(r.get("operation_id")) == op_id:
                row = r
                break
        if row is None:
            return []
        exec_num = int(row.get("exec_num") or 1)
        duration = int(float((stc_row or {}).get("duration", 0) or 0)) or 1
        elapsed = max(0, state.now() - int(float(row.get("start_time") or 0)))
        batches = min(exec_num, elapsed // duration)
        gain = _operation_gain(d, batches, stc_row)
        state.add_wallet(d, **gain)
        rows = [r for r in rows if r is not row]
        d["operation_act_info"] = rows
        return []

    state.mutate(apply, "Operation/abortOperation op=%s" % op_id)
    return []


# ---------------------------------------------------------------- 5068 公式池
# 5068 Cmd.StcRecommended_formula（server/data/cdn/stc_package.zip 内，60 行）。
# 实测 develop_type：1 = 普通枪（6 行）、2 = 重型枪（7 行）、3 = 普通装备
# （20 行）、4 = 特殊装备（19 行）、6 = **妖精**（8 行，background=fairy_bg，
# preview 的 "1:15,16,17|..." 与 5115 rank 一一对应）。注意：re2 研究把
# dt=6 写成"精准装备"，与表数据不符——本实现只把 6 当妖精，不用于装备。
#
# 枪的请求体没有 build_heavy（RequestDevelopGun 只有 slotId/devLevel/type），
# 重型必须由资源总量推断：dt=1 行总量 420..2100、dt=2 行 11000..17000。
FORMULA_5068_ENABLED = os.environ.get("GF_FORMULA_5068", "1") != "0"
FORMULA_5068_HEAVY_TOTAL = 5000   # dt=1 最大 2100、dt=2 最小 11000 的分界
_FORMULA_5068_WARNED = [False]    # 解析失败只记一次日志，避免刷屏


def _formula_5068_rows(on_bad_cost=None):
    """逐行校验并归一 5068；配置与抽池均不得读取未经校验的表行。"""
    from .common import _seven_uint, _stc_zip_rows
    for row in _stc_zip_rows("5068"):
        if not isinstance(row, dict):
            continue
        develop_type = _seven_uint(row.get("develop_type"), low=1, high=6)
        if develop_type not in (1, 2, 3, 4, 6):
            continue
        gun = develop_type in (1, 2)
        costs = {k: _seven_uint(row.get(k), low=int(gun)) for k in state.WALLET_KEYS}
        invalid = [k for k, v in costs.items() if v is None]
        if invalid:
            if on_bad_cost is not None:
                on_bad_cost(row, invalid)
            continue
        ident = _seven_uint(row.get("id"), low=1)
        if ident is None:
            continue
        checked = dict(row, **costs, id=ident, develop_type=develop_type)
        if gun:
            gtype = _seven_uint(row.get("type"), low=1, high=6)
            preview = row.get("preview")
            if gtype is None or (preview not in (None, "") and not _formula_5068_gun_ids(row)):
                continue
            checked["type"] = gtype
        yield checked


def _formula_5068_quad(row):
    """已校验的资源四元组 (mp, ammo, mre, part)。"""
    return tuple(row[k] for k in state.WALLET_KEYS)


def _formula_5068_match(kind, costs, build_heavy=0):
    """按请求资源匹配 5068 行；无法确定时回 None（调用方回退旧规则）。

    枪：先在 dt=1/2 里找**资源四元组完全相等**的行；没有则按总量选 dt
        （>= FORMULA_5068_HEAVY_TOTAL 或 build_heavy=1 → 2），再取总量最接近
        且差 ≤10% 的行；仍无 → None（保留旧池，避免 30/30/30/30 被硬套成 HG）。
    装备：只做资源四元组完全匹配（dt=3/4）；不按总量猜档位。
    妖精：没有 5068 行（dt=6 是妖精公式，但本项不接，保持 5115 来源池）。
    """
    if not FORMULA_5068_ENABLED or kind not in ("gun", "equip"):
        return None
    if not isinstance(costs, dict):
        return None
    from .common import _seven_uint
    quad = tuple(_seven_uint(costs.get(k, 0)) for k in state.WALLET_KEYS)
    if None in quad:
        return None
    rows = list(_formula_5068_rows())
    if not rows:
        if not _FORMULA_5068_WARNED[0]:
            _FORMULA_5068_WARNED[0] = True
            state.log_note("5068 不在盘/解析失败，制造公式回退旧池（GF_FORMULA_5068=0 可关闭）")
        return None
    if kind == "gun":
        dtypes = (1, 2)
    else:
        dtypes = (3, 4)
    cand = [r for r in rows if r["develop_type"] in dtypes]
    exact = [r for r in cand if _formula_5068_quad(r) == quad]
    if exact:
        if kind == "gun":
            want = 2 if (build_heavy or sum(quad) >= FORMULA_5068_HEAVY_TOTAL) else 1
            exact = [r for r in exact if r["develop_type"] == want]
            return exact[0] if exact else None
        return exact[0]
    if kind != "gun":
        return None
    total = sum(quad)
    want = 2 if (build_heavy or total >= FORMULA_5068_HEAVY_TOTAL) else 1
    pool = [r for r in cand if r["develop_type"] == want]
    if not pool:
        return None
    best = min(pool, key=lambda r: abs(sum(_formula_5068_quad(r)) - total))
    row_total = sum(_formula_5068_quad(best))
    if abs(row_total - total) <= max(30, int(row_total * 0.10)):
        return best
    return None


def _formula_5068_gun_ids(row):
    """5068.preview（`<枪种>:<id>-0,...|...`）→ [枪 id]。

    实测 preview 才是枪 id 池（content 是 recommended_formula-* 文案 key）；
    re2 研究里"content 是枪 id"与表数据不符，这里按实测字段读。
    """
    from .common import _seven_uint
    out = []
    for part in str((row or {}).get("preview") or "").split("|"):
        gtype, sep, rest = part.partition(":")
        if not sep or _seven_uint(gtype.strip(), low=1, high=6) is None:
            continue
        for chunk in rest.split(","):
            ident, sep, marker = chunk.strip().partition("-")
            gid = _seven_uint(ident, low=1)
            if sep and gid is not None and _seven_uint(marker) is not None:
                out.append(gid)
    return out


def _formula_5068_equip_pool(row):
    """5068 装备行 → {equip_id: weight}。

    produce_preview 是真正的权重串（如 "1:4,2:4,3:3,4:2"）；dt=4 的
    produce_preview 为空时退回 preview（`<category>:<id>,...`）均匀权重。
    """
    weights = {}
    text = str((row or {}).get("produce_preview") or "")
    for chunk in text.split(","):
        iid, _sep, w = chunk.partition(":")
        if not iid.strip().isdigit():
            continue
        try:
            wt = float(w) if w.strip() else 1.0
        except ValueError:
            wt = 1.0
        if wt > 0:
            iid = int(iid)
            weights[iid] = weights.get(iid, 0.0) + wt
    if weights:
        return weights
    for part in str((row or {}).get("preview") or "").split("|"):
        _cat, _sep, rest = part.partition(":")
        for chunk in rest.split(","):
            iid = chunk.strip().split("-")[0]
            if iid.isdigit() and int(iid) > 0:
                iid = int(iid)
                weights[iid] = weights.get(iid, 0.0) + 1.0
    return weights


def _formula_of(kind, req=None, costs=None, *, selected_5068=None):
    """按请求选制造公式 → (公式 dict, input_level, special_input)。

    选池规则（ask G10 的硬性口径）：
      · build_heavy=1 → 重型池（人形 obtain=2；装备/妖精提高星级下限）；
      · input_level 达到 special_*_input 的第 2 条（客户端发 1..3 的 1-based
        下标，见 _formula_special_input 注释）→ 特殊池；
        同时要求资源总量 ≥ special_*_resource_range 下限（costs 可算时）；
      · 否则普通池。
    costs 只做日志/资源区间参考，不参与扣款（客户端已本地扣）。
    """
    req = req or {}
    lv = _formula_input_level(req)
    heavy = bool(int(req.get("build_heavy") or 0))
    special_num = _formula_special_input(kind, lv)
    lo, _hi = _formula_special_range(kind)
    total = 0
    if isinstance(costs, dict):
        for k in ("mp", "ammo", "mre", "part"):
            try:
                total += max(0, int(costs.get(k) or 0))
            except (TypeError, ValueError):
                pass
    # input_level 是 1..3 的 1-based 档位下标（不是 1/20/50 资源阈值），所以
    # 「达到第 2 档」= lv >= 2。旧实现写 lv >= 20，客户端发 1/2/3 时永远不成立，
    # 只有 special_num>=5 兜底（gun 的 2/3 档是 5/10 才偶然命中，equip/fairy
    # 的 2 档是 4 就完全落空）。
    allow_special = lv >= 2 and \
        (not isinstance(costs, dict) or total >= lo)
    if kind == "gun":
        if heavy:
            key = "gun_heavy"
        elif allow_special:
            key = "gun_special"
        else:
            key = "gun_normal"
    elif kind == "equip":
        key = "equip_heavy" if heavy else (
            "equip_special" if allow_special else "equip_normal")
    else:
        key = "fairy_heavy" if heavy else (
            "fairy_special" if allow_special else "fairy_normal")
    formula = dict(DEVELOP_FORMULAS[key])
    # 5068 命中时把行挂在 formula["stc_5068"] 上（返回的是副本，不污染
    # DEVELOP_FORMULAS）；roll_gun/roll_equip_id 据此改用 preview 池。
    if selected_5068 is not None or (FORMULA_5068_ENABLED and isinstance(costs, dict)):
        row = selected_5068 if selected_5068 is not None else _formula_5068_match(kind, costs, 1 if heavy else 0)
        if row is not None:
            formula["stc_5068"] = row
            formula["id"] = int(row.get("id") or formula["id"])
        elif kind in ("gun", "equip"):
            print("[develop] 5068 未命中 kind=%s costs=%s heavy=%s -> 回退旧池"
                  % (kind, costs, 1 if heavy else 0), flush=True)
    return formula, lv, special_num


def _formula_rank_weights(formula):
    """星级权重：重型 3★ 起步、特殊 4★ 加权、普通按资源量在调用侧覆盖。"""
    ranks = formula.get("ranks") or (2, 3, 4, 5)
    if ranks[0] >= 4:
        table = {4: 0.60, 5: 0.40}
    elif ranks[0] >= 3:
        table = {3: 0.50, 4: 0.35, 5: 0.15}
    else:
        table = {1: 0.10, 2: 0.50, 3: 0.30, 4: 0.08, 5: 0.02}
    return {r: w for r, w in table.items() if r in ranks}


def _pick_rank(weights, total=0):
    """按权重抽星级；weights 为空 → 0。"""
    if not weights:
        return 0
    x = random.random()
    acc = 0.0
    last = sorted(weights)[0]
    for r in sorted(weights):
        last = r
        acc += weights[r]
        if x < acc:
            return r
    return last


def _obtain_flags(row, col):
    try:
        return set(x for x in str(row[col] or "").split(",") if x)
    except (IndexError, TypeError):
        return set()


def _fairy_table_row(fairy_id):
    """5115 行 → (rank, skill_id, develop_duration)；优先静态表，缺表用回退。"""
    try:
        fid = int(fairy_id)
    except (TypeError, ValueError):
        return None
    for r in _stc_rows("5115"):
        try:
            if int(r[0]) == fid:
                return (int(r[5]), str(r[13]), int(r[17]))
        except (IndexError, TypeError, ValueError):
            continue
    return _FAIRY_TABLE_FALLBACK.get(fid)


def _develop_duration(kind, ident):
    """出货时长（客户端倒计时的事实来源，统一从静态表取）。"""
    if kind == "gun":
        r = _stc_5005_row(ident, uint_columns=(11,))
        return int(r[11]) if r else 0
    if kind == "equip":
        for r in _stc_rows("5038"):
            if str(r[0]) == str(ident):
                try:
                    return int(r[33])
                except (IndexError, TypeError, ValueError):
                    return 0
        return 0
    if kind == "fairy":
        info = _fairy_table_row(ident)
        return int(info[2]) if info else 0
    return 0


def _develop_uint(value):
    if type(value) is int and 0 <= value < 10**19:
        return value
    if isinstance(value, str) and len(value) <= 19 and value.isascii() and value.isdecimal():
        return int(value)
    return None


def _develop_finished(kind, ident, start_time):
    """该 act 行是否「已完成」（客户端倒计时到 0）。

    判据 = start_time + _develop_duration(kind, ident) <= now。这是领取路径
    唯一该看的「能不能领」条件：导入的官方存档只带 develop_*_act_info
    （start_time/产物 id），本地移植内部键 _*_build_pending 在导出时被清洗掉，
    旧实现拿 pending ∪ act 的并集去领 → 把还在倒计时的槽也直接出货。

    **start_time == 0 视为已完成**（2026-11-20 实机定案）：客户端用
    `剩余 = startTime + duration - now` 画倒计时，startTime=0 时算出来是负数，
    UI 显示「00:00:00 制造完毕」。导入的官方存档里已完成槽正是这个形态。
    改之前这里判 False → 服务端认为未完成、客户端认为可领，`finishAllDevelop`
    全部跳过，客户端算出「需要 N 次快速制造」→ 弹「快速制造契约不足」。
    空槽（act 行存在但产物 id 为 0）不靠时间过滤，由 _develop_collectible
    的产物检查拦掉，所以这里放宽不会白送东西。

    duration 查不到（0）时：start_time 有效即按已完成（客户端同样立刻可领）。
    """
    # 装备旧档兼容空计时；人形只有明确的 0 才是完成哨兵。
    st = _develop_uint(start_time)
    if st is None:
        return kind != 'gun' and start_time in (None, '')
    if st == 0:
        return True
    dur = int(_develop_duration(kind, ident) or 0)
    return st + dur <= state.now()


def _gun_slot(value):
    number = _develop_uint(value)
    return str(number) if number else None


def _gun_pending_keys(d, slot):
    pending = d.get('_build_pending')
    return [k for k in pending if _gun_slot(k) == slot] if isinstance(pending, dict) else []


def _gun_busy_slots(d):
    # 保留原始键用于成功后的精确删除；不同拼写不能产生第二个物理槽。
    pending = d.get('_build_pending')
    slots = {_gun_slot(k) for k in pending} if isinstance(pending, dict) else set()
    slots.update(s for s, _ in _act_rows_of(d, 'gun'))
    slots.discard(None)
    return slots


def _act_rows_of(d, kind):
    """按制造类型取 act 行列表：equip 是 dict（键=slot），其余是 list。

    返回 [(slot_str, act_row)]，跳过非 dict 行与无 slot 的行。统一入口，
    让三个 finishAll 与 settle_develop_reconcile 用同一套槽位口径。
    """
    out = []
    if kind == "equip":
        acts = d.get("develop_equip_act_info")
        if isinstance(acts, dict):
            for k, row in acts.items():
                if isinstance(row, dict):
                    out.append((str(row.get("build_slot") or k), row))
        elif isinstance(acts, list):
            # 官方导入存档是 list（settle_develop_reconcile 会归一成 dict，
            # 但登录结算前/中途也要能读，避免把制造记录当成不存在）
            for row in acts:
                if not isinstance(row, dict):
                    continue
                s = row.get("build_slot")
                if s is None or s == "":
                    continue
                out.append((str(s), row))
        return out
    key = "develop_act_info" if kind == "gun" else "develop_fairy_act_info"
    rows = d.get(key)
    if not isinstance(rows, (list, dict)):
        return out
    for row in rows.values() if isinstance(rows, dict) else rows:
        if not isinstance(row, dict):
            continue
        s = row.get("build_slot") or row.get("slot")
        if kind == 'gun':
            s = _gun_slot(s)
        if s is None or s == "":
            continue
        out.append((str(s), row))
    return out


def _develop_ident(kind, row):
    """act 行里的产物 id（gun_id / equip_id / fairy_id），解析失败回 0。"""
    key = {"gun": "gun_id", "equip": "equip_id",
           "fairy": "fairy_id"}.get(kind, "")
    return _develop_uint((row or {}).get(key)) or 0


def _pending_key(kind):
    return {"gun": "_build_pending", "equip": "_equip_build_pending",
            "fairy": "_fairy_build_pending"}.get(kind, "")


def _equip_acts(d):
    """develop_equip_act_info 取 dict 形态（本服写入口径：键=slot）。

    官方导入存档里该键是 **list**（设备 L1 样本 `develop_equip_act_info: []`），
    直接 `acts.get(slot)` 会读不到行、写回时还会把整个 list 覆盖成 {}（丢记录）。
    这里就地归一成 dict，返回 dict。行内容不改；只有**没有 build_slot** 的行
    无法建键，会留在原 list 里被丢弃 —— 这种行没有任何槽位信息，领取/占用
    都无从判断，留着只会让两种形状继续混存。
    """
    acts = d.get("develop_equip_act_info")
    if isinstance(acts, dict):
        return acts
    out = {}
    if isinstance(acts, list):
        for row in acts:
            if isinstance(row, dict):
                s = row.get("build_slot")
                if s is not None and s != "":
                    out[str(s)] = row
    d["develop_equip_act_info"] = out
    return out


def _develop_collectible(d, kind, slot):
    """该槽的产物是否「已完成」（倒计时到 0，客户端显示可领取）。

    返回 (ok, why)。未完成 → (False, "unfinished")；**空槽**（act 行存在，
    但产物 id 为 0 且没有 pending 记录，典型是官方模板行 `equip_id=""` /
    `is_produce=0`）→ (False, "empty")：它既不是可领产物，也不该在
    finishAllDevelop 的枚举里被当成「未完成槽」拖累整单。是否允许付费跳
    倒计时由 _collect_gate 判断，这里只看产物与时间。
    """
    acts = _act_rows_of(d, kind)
    row = dict(acts).get(str(slot))
    if kind == 'gun':
        from .common import _GUN_BUILD_COLUMNS
        pending = d.get('_build_pending') or {}
        ids = [_develop_ident(kind, a) for s, a in acts if s == str(slot)]
        keys = _gun_pending_keys(d, str(slot))
        ids.extend(_develop_uint(pending[k]) for k in keys)
        if (len(keys) > 1 or not _develop_uint(slot) or not ids or not ids[0] or len(set(ids)) != 1
                or not _stc_5005_row(ids[0], uint_columns=_GUN_BUILD_COLUMNS)
                or sum(s == str(slot) for s, _ in acts) > 1
                or (row is not None and _develop_uint(row.get('start_time')) is None)):
            logging.getLogger(__name__).debug('Gun/develop 槽位、产物或计时无效，保留槽位 slot=%s', slot)
            return False, 'invalid'
    if row is None:
        # pending 里有、act 没有：官方存档/老数据缺 act 行，无从判断时长 →
        # 视为已完成（产物 id 已在 pending，不是凭空生成）。
        return True, ""
    ident = _develop_ident(kind, row)
    if ident <= 0:
        pending = d.get(_pending_key(kind)) or {}
        has_pending = isinstance(pending, dict) and pending.get(str(slot))
        if not has_pending:
            return False, "empty"
    if _develop_finished(kind, ident, row.get("start_time")):
        return True, ""
    return False, "unfinished"


def _develop_quick_ok(d, need):
    """快速领取前预检契约是否够（不扣，只查）。"""
    need = int(need or 0)
    if need <= 0:
        return True
    return _item_num(d, QUICK_DEVELOP_ITEM) >= need


def _collect_gate(d, kind, slot, quick, quick_need=1):
    """领取前的统一闸门：返回 (allowed, pay_quick)。

    已完成（倒计时到 0）→ (True, False)：直接领，**不扣**快速契约。
    未完成 → 只有请求明确要快速且契约够扣 quick_need 张时才 (True, True)
    （付费跳倒计时）；否则 (False, False)：调用方不发放产物、不清
    act/pending，槽位留着等倒计时结束。
    """
    finished, _why = _develop_collectible(d, kind, slot)
    if finished:
        return True, False
    if _why == 'unfinished' and quick and _develop_quick_ok(d, quick_need):
        return True, True
    return False, False


# ---------------------------------------------------------------- 建筑升级（S9）
def _establish_row_by(d, establish_type=None, establish_id=None):
    for r in d.get("outhouse_establish_info") or []:
        if establish_id and str(r.get("establish_id")) == str(establish_id):
            return r
        if (not establish_id and establish_type is not None
                and str(r.get("establish_type")) == str(establish_type)):
            return r
    return None


def _establish_next_row(establish_type, lv):
    """furniture_establish_info 里同 type、lv+1 的行；没有 = 已满级。"""
    for r in _establish_table():
        try:
            if (str(r.get("establish_type")) == str(establish_type)
                    and int(r.get("establish_lv") or 0) == int(lv) + 1):
                return r
        except (TypeError, ValueError):
            continue
    return None


def _establish_prereq_ok(d, cond):
    """upgrade_condition（"30110,30309"）→ 每个前置建筑是否已达等级。

    establish_id 编码 = 三位 type + 两位 level（30110 → type 301 / lv 10，
    30209 → type 302 / lv 9），本会话对 147 条非零条件全部可解析。
    """
    text = str(cond or "0").strip()
    if text in ("", "0"):
        return True, []
    missing = []
    for chunk in text.split(","):
        chunk = chunk.strip()
        if not chunk:
            continue
        if not chunk.isdigit():
            missing.append(chunk)
            continue
        cid = int(chunk)
        etype, lv = cid // 100, cid % 100
        row = _establish_row_by(d, establish_type=etype)
        try:
            have_lv = int(row.get("establish_lv") or 0) if row else -1
        except (TypeError, ValueError):
            have_lv = -1
        if have_lv < lv:
            missing.append(chunk)
    return not missing, missing


def _establish_payload(d, row, cost_gem=0):
    """建筑升级响应。

    `cost_gem` 是 `RequestEstablishUpgradeEnd::SuccessJsonHandleData`
    (0x2b14808) 唯一直接读取的键：0x2b14970 取 `cost_gem` → get_Int →
    `UserInfo.set_gem(get_gem() - cost_gem)`（0x2b1495c/0x2b149b4）。
    漏发会让快速升级后客户端钻石显示不减。启动升级的
    `SuccessHandleData`(0x2b14ce8) 不读任何响应键。
    """
    return {"outhouse_establish_info": [row] if row else [],
            "user_info": state.ui(d),
            "item_with_user_info": d.get("item_with_user_info", []),
            "cost_gem": int(cost_gem or 0)}


@handler("Outhouse/establish_upgrade")
@handler("EstablishUpgradeStart")
def establish_upgrade(uid, req):
    """开始建筑升级（客户端字面量 Outhouse/establish_upgrade，实抓同族见
    requests.log:1732 的 establish_build_finish）。

    校验：同 type 下一级行存在、前置 upgrade_condition 满足、扣
    next.upgrade_coin（电池 = user_info.coin1）；写 upgrade_establish_id /
    upgrade_starttime。已在升级中 / 已满级 / 前置不足都原样返回并留痕。

    响应必须是**明文 ack []**：RequestEstablishUpgradeStart::SuccessHandleData
    (0x2b14ce8) 走 WWW::get_text → ConnectionController::CheckONE
    (0x27ab950，只认解密结果 "[]"/"1")，不解析响应体；升级时间/电池由客户端
    用本地 EstablishInfo 与 UserInfo.buildCoin 自行扣减。回 '#'+gzip 会触发
    ProcessExceptionReport →「程序运行错误！请重新登录！」（2026-10-20 实机
    crashlog 20:35:29 实证）。
    """
    _ensure_plain_ack("Outhouse/establish_upgrade", "EstablishUpgradeStart")
    etype = req.get("establish_type")
    eid = req.get("establish_id")
    now = state.now()

    def apply(d):
        row = _establish_row_by(d, etype, eid)
        if row is None:
            return {"why": "no-row", "row": None}
        if (str(row.get("upgrade_starttime") or "0") not in ("", "0")
                or str(row.get("upgrade_establish_id") or "0") not in ("", "0")):
            return {"why": "upgrading", "row": row}
        try:
            lv = int(row.get("establish_lv") or 0)
        except (TypeError, ValueError):
            lv = 0
        nxt = _establish_next_row(row.get("establish_type"), lv)
        if nxt is None:
            return {"why": "max-level", "row": row}
        ok, missing = _establish_prereq_ok(d, nxt.get("upgrade_condition"))
        if not ok:
            return {"why": "prereq:%s" % ",".join(missing), "row": row}
        try:
            coin = int(nxt.get("upgrade_coin") or 0)
        except (TypeError, ValueError):
            coin = 0
        have = int((state.ui(d).get("coin1") or 0))
        if coin and have < coin:
            return {"why": "coin1:%d<%d" % (have, coin), "row": row}
        if coin:
            state.add_res(d, coin1=-coin)
            _rb_tick(d, "consume_build_coin", n=coin)
        row["upgrade_establish_id"] = str(nxt.get("establish_id") or "")
        row["upgrade_starttime"] = str(now)
        return {"why": "", "row": row, "coin": coin,
                "next": str(nxt.get("establish_id") or "")}

    res = state.mutate(apply, "Outhouse/establish_upgrade type=%s id=%s"
                             % (etype, eid))
    if not isinstance(res, dict):
        res = {"why": "err", "row": None}
    if res.get("why"):
        state.log_note("Outhouse/establish_upgrade 未开始 type=%s id=%s 原因=%s"
                       % (etype, eid, res["why"]))
    else:
        state.log_note("Outhouse/establish_upgrade %s -> %s 扣 coin1=%s"
                       % (res["row"].get("establish_id"), res.get("next"),
                          res.get("coin")))
    # 明文 ack：客户端 CheckONE 只认 "[]"/"1"，不解析响应体（见 docstring）。
    return []


@handler("Outhouse/establish_upgrade_finish")
@handler("EstablishUpgradeEnd")
def establish_upgrade_finish(uid, req):
    """建筑升级完成（Outhouse/establish_upgrade_finish）。

    未到点拒绝并保留状态；is_quick 按 _report_quick_cost(剩余秒) 扣钻石。
    成功后把 next 行的 establish_id/level/家具/参数/费用/条件写回 L1 行，
    清 upgrade_starttime / upgrade_establish_id。
    """
    etype = req.get("establish_type")
    eid = req.get("establish_id")
    quick = bool(req.get("is_quick"))
    now = state.now()

    def apply(d):
        row = _establish_row_by(d, etype, eid)
        if row is None:
            return {"why": "no-row", "row": None}
        started = str(row.get("upgrade_starttime") or "0")
        next_id = str(row.get("upgrade_establish_id") or "0")
        if started in ("", "0") or next_id in ("", "0"):
            return {"why": "not-upgrading", "row": row}
        nxt = None
        for r in _establish_table():
            if str(r.get("establish_id")) == next_id:
                nxt = r
                break
        if nxt is None:
            return {"why": "no-next:%s" % next_id, "row": row}
        try:
            if (int(row.get("establish_lv") or 0) + 1
                    != int(nxt.get("establish_lv") or 0)):
                return {"why": "level-mismatch", "row": row}
        except (TypeError, ValueError):
            return {"why": "level-mismatch", "row": row}
        try:
            start = int(started)
            dur = int(nxt.get("upgrade_time") or 0)
        except (TypeError, ValueError):
            start, dur = 0, 0
        due = start + max(0, dur)
        gem_cost = 0
        if not quick and now < due:
            return {"why": "not-due:%d" % (due - now), "row": row}
        if quick and now < due:
            gem_cost, _bc = _report_quick_cost(due - now)
            have = int(state.ui(d).get("gem") or 0)
            if have < gem_cost:
                return {"why": "gem:%d<%d" % (have, gem_cost), "row": row}
            state.add_res(d, gem=-gem_cost)
        row["establish_id"] = str(nxt.get("establish_id") or "")
        row["establish_lv"] = str(nxt.get("establish_lv") or "0")
        row["furniture_id"] = str(nxt.get("furniture_id") or "")
        row["update_furniture_id"] = str(nxt.get("update_furniture_id") or "")
        row["furniture_postion"] = str(nxt.get("furniture_postion") or "")
        row["upgrade_coin"] = str(nxt.get("upgrade_coin") or "0")
        row["upgrade_time"] = str(nxt.get("upgrade_time") or "0")
        row["upgrade_condition"] = str(nxt.get("upgrade_condition") or "0")
        for i in (1, 2, 3):
            row["parameter_%d" % i] = str(nxt.get("parameter_%d" % i) or "")
        row["upgrade_starttime"] = "0"
        row["upgrade_establish_id"] = "0"
        return {"why": "", "row": row, "gem_cost": gem_cost}

    res = state.mutate(apply, "Outhouse/establish_upgrade_finish type=%s id=%s"
                             % (etype, eid))
    if not isinstance(res, dict):
        res = {"why": "err", "row": None}
    if res.get("why"):
        state.log_note("Outhouse/establish_upgrade_finish 未完成 type=%s id=%s "
                       "原因=%s" % (etype, eid, res["why"]))
    else:
        state.log_note("Outhouse/establish_upgrade_finish %s -> lv%s"
                       % (res["row"].get("establish_id"),
                          res["row"].get("establish_lv")))
    d = state.load()
    row = _establish_row_by(d, etype, eid) or res.get("row")
    return _establish_payload(d, row, res.get("gem_cost") or 0)


# ---------------------------------------------------------------- 组件强化（Vehicle/upgradeComponent）
# 实抓（mission_bodies.log:12349 @10:45:55，**全库唯一一次真实请求**；
# requests.log:138873/138875 是同一次请求的「POST 行 + handler 结果行」）：
#   {"component_wu_id":5097470,"item_list":{"60":0},"component_list":[2749498]}
# 反汇编（sender ResearchComponentStrengthenController::RequestLevelUpComponent
# meta 96966 / VA 0x2f23480）与实抓键序逐字一致：component_wu_id=数值（= L1
# vehicle_component_with_user_info 行键 id）、item_list=对象{item_id:数量}、
# component_list=被吃组件实例 id 数组（Mathf::Min(count,0x28) 截到 40）。
#
# 响应（回调 RequestRetireComponentHandle MethodDef 96967 → 0x2f23aec
# VehicleComponent::UpdateInfoAfterStrength meta 108464 / VA 0x3b746b0）：
#   · **一条扁平的组件行**（不是数组、不包在列表里）；
#   · `id` 走 get_Long 且**无 Contains 保护**（0x3b74748）→ 必须存在且是 JSON
#     数字，否则 LitJson get_Long 抛 InvalidCastException（形态同 crashlog:10019）
#     = 「点确认后报错、exp/等级不变」；
#   · 其余键都有 Contains 守卫：user_id→get_Long；component_id/exp/level/
#     is_locked→get_Int；roll_1..roll_5/unlocked_att→get_String；其余 16 个属性
#     →get_Int。
# 非明文 ack（普通 '#'+gzip JSON 信封）——不要加进 gfserver.PLAIN_ACK_ROUTES。
VEHICLE_COMPONENT_FOOD_MAX = 40      # Mathf::Min(count, 0x28)
# 客户端按 get_Int 读的键（roll_*/unlocked_att 走 get_String，不在此列）
VEHICLE_COMPONENT_INT_KEYS = (
    "component_id", "exp", "level", "is_locked", "heavy_damage", "light_damage",
    "reload", "precision", "hit", "armor", "dodge", "atk_speed", "crit_damage",
    "crit_rate", "L_armor_piercing", "H_armor_piercing", "def_break", "energy",
    "energy_bak", "skill")
VEHICLE_COMPONENT_STR_KEYS = ("roll_1", "roll_2", "roll_3", "roll_4", "roll_5",
                              "unlocked_att")


def _vehicle_component_row(d, key):
    """vehicle_component_with_user_info 行（dict 键 = 组件实例 id）。"""
    rows = d.get("vehicle_component_with_user_info") or {}
    if not isinstance(rows, dict):
        return None
    return rows.get(str(key))


def _vehicle_component_exp_item():
    """组件经验道具 → 每单位经验。game_config `vehicle_component_exp_item`
    （本档 "60:100;9033:10000;..." → {60: 100, 9033: 10000, ...}）。"""
    out = {}
    for part in _game_config_str("vehicle_component_exp_item").split(";"):
        kv = part.strip().split(":")
        if len(kv) == 2:
            try:
                out[int(kv[0])] = int(kv[1])
            except ValueError:
                continue
    return out


def _vehicle_component_5218_row(component_id):
    """5218（StcVehicle_component）行（缺表/缺行 → None）。"""
    for r in _stc_rows("5218"):
        try:
            if str(r[0]) == str(component_id):
                return r
        except IndexError:
            continue
    return None


def _vehicle_component_rank(component_id):
    """5218 列 3 = rank（2..5）。"""
    r = _vehicle_component_5218_row(component_id)
    try:
        return int(r[3])
    except (TypeError, IndexError, ValueError):
        return 0


def _vehicle_component_exp_provide(component_id):
    """5218 列 46 = exp_provide（rank3≈200 / rank4=500 / rank5≈1000）。"""
    r = _vehicle_component_5218_row(component_id)
    try:
        return int(r[46] or 0)
    except (TypeError, IndexError, ValueError):
        return 0


def _vehicle_component_exp_per():
    """game_config vehicle_component_exp_per "2:0.4;3:0.6;4:0.8;5:1" → dict。"""
    out = {}
    for part in re.split(r"[;,]", _game_config_str("vehicle_component_exp_per")):
        kv = part.strip().split(":")
        if len(kv) == 2:
            try:
                out[int(kv[0])] = float(kv[1])
            except ValueError:
                continue
    return out


def _vehicle_component_feed_exp(food_row):
    """一只被吃组件提供的经验（G6；公式集中在单函数，实机预览校准）。

    口径（ask G6 + game_config）：
      base   = 5218.exp_provide（列 46） × vehicle_component_exp_per[rank]
      flat   = vehicle_component_rank_effect[rank-2]（"40,80,120,160,200"）
      result = ceil((base + flat) × vehicle_component_strengthen_ratio
                    × vehicle_component_strengthen_effect / 100)
    5218 缺表/缺行/rank 非法 → 0（该件不贡献经验，不阻断整单）。
    """
    cid = food_row.get("component_id") if isinstance(food_row, dict) else None
    rank = _vehicle_component_rank(cid)
    exp_provide = _vehicle_component_exp_provide(cid)
    if rank <= 0 or exp_provide <= 0:
        return 0
    per = _vehicle_component_exp_per().get(rank, 1.0)
    effects = _game_config_floats("vehicle_component_rank_effect")
    flat = effects[rank - 2] if 0 <= rank - 2 < len(effects) else 0.0
    ratio = _game_config_float("vehicle_component_strengthen_ratio", 0.8)
    effect = _game_config_float("vehicle_component_strengthen_effect", 100.0)
    value = (exp_provide * per + flat) * ratio * (effect / 100.0)
    return max(0, int(math.ceil(value - 1e-9)))


def _vehicle_component_lv_of(exp):
    """组件经验 → 等级：game_config `vehicle_component_exp` 的**累计阈值**
    （本档 "600,1730,3410,5670,8530,12010,16140,20940,26440,32660"）。

    口径核对：L1 实测 333 行 (exp, level) 与本式**全部一致**（0 处不符），
    含契约给的回归样例 24320 exp=32800 → level 10（≥32660）。
    """
    lv = 0
    for i, x in enumerate(_game_config_str("vehicle_component_exp").split(",")):
        try:
            if int(exp) >= int(x.strip()):
                lv = i + 1
        except ValueError:
            continue
    return lv


def _vehicle_component_resp(row):
    """响应体 = **一条扁平组件行**。

    `id` 必须发 JSON 数字（客户端 get_Long 无 Contains 守卫）；其余键按客户端
    期望的类型转（int / str）。空值按客户端口径归一：L1 里 `skill` 是空串 ""
    → 发 int 0（客户端该键就是 get_Int）；只有**非空且非数字**的脏值才跳过
    —— 这些键都有 Contains 守卫，缺键安全，比编一个值稳。
    """
    out = {}
    if not isinstance(row, dict):
        return out
    try:
        out["id"] = int(row.get("id") or 0)
    except (TypeError, ValueError):
        out["id"] = 0
    try:
        out["user_id"] = int(row.get("user_id") or 0)
    except (TypeError, ValueError):
        pass
    for k in VEHICLE_COMPONENT_INT_KEYS:
        if k not in row:
            continue
        try:
            out[k] = int(row.get(k) or 0)
        except (TypeError, ValueError):
            continue
    for k in VEHICLE_COMPONENT_STR_KEYS:
        if k in row:
            out[k] = str(row.get(k) or "")
    return out


@handler("Vehicle/upgradeComponent")
def vehicle_upgrade_component(uid, req):
    """组件强化（研发→组件强化→选组件→喂料→确认）。

    请求（实抓，见本节顶部注释）：
      {"component_wu_id":5097470,"item_list":{"60":0},"component_list":[2749498]}
    响应：普通 '#'+gzip JSON 信封，体 = **一条扁平组件行**（`id` 为 JSON 数字，
    否则客户端 get_Long 抛 InvalidCastException）。非明文 ack。

    落账（契约 rules）：
      · 消耗 component_list 里的组件实例（从 vehicle_component_with_user_info
        删除）+ 按 item_list 扣道具数量（item 60 = 组件加工包，每单位 100 exp，
        见 game_config vehicle_component_exp_item）；
      · 目标组件 exp += 增益，等级按 vehicle_component_exp 累计阈值重算
        （L1 333 行全对，见 _vehicle_component_lv_of）；
      · 边界（契约建议）：component_wu_id 必须是本账号未锁定组件；component_list
        不得含目标自身；被吃组件不得锁定/不存在；item 数量不足 → 整单不改动。

    G6：5218 已在盘（149 行 → rank 列 3、exp_provide 列 46），**移除
    no-component-table(5218) 整单拒绝**。被吃组件经验按
    _vehicle_component_feed_exp 累加，加上 item_list 的
    vehicle_component_exp_item 经验；目标 exp/level 重算，响应仍是扁平行
    （id 为 JSON 数字）。
    """
    key = str(req.get("component_wu_id") or "")
    raw_items = req.get("item_list")
    pairs = []
    if isinstance(raw_items, dict):
        it = raw_items.items()
    elif isinstance(raw_items, list):
        it = [(x.get("item_id"), x.get("num") or x.get("number"))
              for x in raw_items if isinstance(x, dict)]
    else:
        it = []
    for k, v in it:
        try:
            pairs.append((int(k), int(v or 0)))
        except (TypeError, ValueError):
            continue
    raw = req.get("component_list")
    if isinstance(raw, dict):
        raw = list(raw.keys())
    elif not isinstance(raw, list):
        raw = [raw] if raw else []
    foods = []
    for x in raw:
        k = str(x.get("component_wu_id") if isinstance(x, dict) else x)
        if k and k not in ("", "0") and k not in foods:
            foods.append(k)
    foods = foods[:VEHICLE_COMPONENT_FOOD_MAX]

    def apply(d):
        rows = d.get("vehicle_component_with_user_info") or {}
        if not isinstance(rows, dict):
            return {"gain": 0, "why": "no-table"}
        target = rows.get(key)
        if not isinstance(target, dict):
            return {"gain": 0, "why": "no-component"}
        if str(target.get("is_locked") or "0") == "1":
            return {"gain": 0, "why": "target-locked"}
        for k in foods:
            if k == key:
                return {"gain": 0, "why": "self-food"}
            row = rows.get(k)
            if not isinstance(row, dict):
                return {"gain": 0, "why": "missing-food:%s" % k}
            if str(row.get("is_locked") or "0") == "1":
                return {"gain": 0, "why": "locked-food:%s" % k}
        for iid, num in pairs:                    # 数量不足 → 整单不改动
            if num > _item_num(d, iid):
                return {"gain": 0, "why": "no-item:%s" % iid}
        if not foods and all(num <= 0 for _, num in pairs):
            return {"gain": 0, "why": "no-material"}
        per = _vehicle_component_exp_item()
        gain = 0
        for iid, num in pairs:
            gain += max(0, num) * per.get(iid, 0)
        feed = []
        for k in foods:
            row = rows.get(k) or {}
            value = _vehicle_component_feed_exp(row)
            feed.append((k, row.get("component_id"), value))
            gain += value
        if gain <= 0:
            return {"gain": 0, "why": "zero-gain"}
        for k, _cid, _v in feed:                  # 吃掉组件
            rows.pop(k, None)
        for iid, num in pairs:
            if num > 0:
                state.add_item(d, iid, -num)
        try:
            old = int(target.get("exp") or 0)
        except (TypeError, ValueError):
            old = 0
        total = old + gain
        target["exp"] = str(total)
        target["level"] = str(_vehicle_component_lv_of(total))
        return {"gain": gain, "why": "", "total": total,
                "old_level": _vehicle_component_lv_of(old),
                "new_level": target["level"], "feed": feed,
                "items": pairs}

    res = state.mutate(apply, "Vehicle/upgradeComponent component=%s food=%s items=%s"
                             % (key, foods, pairs))
    if not isinstance(res, dict):
        res = {"gain": 0, "why": "err"}
    if res.get("why"):
        state.log_note("Vehicle/upgradeComponent 未落账 component=%s food=%s "
                       "items=%s 原因=%s" % (key, foods, pairs, res["why"]))
    print("[vehicle] upgradeComponent component=%s food=%s items=%s -> gain=%s "
          "feed=%s level=%s->%s %s"
          % (key, foods, pairs, res.get("gain"), res.get("feed"),
             res.get("old_level"), res.get("new_level"), res.get("why")),
          flush=True)
    d = state.load()
    row = _vehicle_component_row(d, key)
    if row is None:
        # 兜底：目标行没了也要回一条带数字 id 的对象（客户端 get_Long 无守卫）
        return {"id": int(key) if key.isdigit() else 0}
    return _vehicle_component_resp(row)


# ---- 人形回忆录（memoir）：Gun/memoirList / Gun/memoir ----------------------

@handler("Gun/memoirList")
def gun_memoir_list(uid, req):
    """人形回忆录「已解锁关卡」列表（客户端 RequestGetMemoirList）。

    请求 {"user_id":<long>}（RequestGetMemoirList.Request 只写 user_id；
    侦察员从 /proc/<pid>/mem 按页 dump 页 0x2e8f000 后反汇编：0x2e8f46c
    LIT 'user_id' + JsonWriter::WritePropertyName）。

    响应 = **JSON 数组**，每元素 {gun_id:int, stage_id:int}
    （SuccessJsonHandleData 0x2e8f694 用 get_Count + get_Item(int) 遍历，
    0x2e8f6b0/0x2e8f6b4 取 'gun_id'/'stage_id'，0x5c2b488 是 get_Int）。

    数据源就是 L1 的 gun_memoir_list（89 行，{"gun_id":"1","stage_id":"1"}），
    形状与契约逐字段对上 —— 直接按契约把两个字段转成 int 下发（L1 里存的是
    字符串，客户端 get_Int 要的是整数）。注意这张表是**一关一行**：60 个
    gun_id、89 行，20 个 gun 有多行（如 20005 有 stage 2/3、20007 有 2/3/4）。
    """
    rows = []
    for r in l1().get("gun_memoir_list") or []:
        if not isinstance(r, dict):
            continue
        try:
            rows.append({"gun_id": int(r.get("gun_id") or 0),
                         "stage_id": int(r.get("stage_id") or 0)})
        except (TypeError, ValueError):
            continue
    return rows


@handler("Gun/memoir")
def gun_memoir_unlock(uid, req):
    """解锁人形回忆录一关（客户端 RequestUnlockMemoir）。

    请求 {"user_id":<long>,"gun_id":int,"stage_id":int}
    （RequestUnlockMemoir.Request 三个 WritePropertyName：runtime dump 页
    0x2370000 的 0x2370720/0x2370794/0x23707f0 依次写 user_id/gun_id/stage_id；
    与实抓 requests.log:130260 `{"user_id":"9900001","gun_id":20005,"stage_id":4}`
    一致）。

    副作用（有证据的部分照做）：把 (gun_id, stage_id) 并进 L1 的
    gun_memoir_list —— 那张表就是 Gun/memoirList 的数据源，而且它**一关一行**
    （20005 现存 stage 2/3，正好缺本次请求的 stage 4；gun_id 命名空间也对得上，
    表内实测到 20252）。已存在同一对时幂等不重复写。

    响应：SuccessJsonHandleData（0x2370968）直接 `new Package(jsonData)` 存到
    this+0x48，随后 `Package.GetPackage("MindUpdateStory")`。Package::.ctor
    (0x278cd1c) 读的键已反汇编确认 —— 数组键 equips / guns / furniture /
    gun_with_user_id / fairys / commander_uniform / sangvis_list /
    vehicle_component_list（0x278cebc..0x278d104 的 8 个字符串字面量），
    标量键（id/icon/user_exp/mp/ammo/...）一律先 `JsonData::Contains` 再取，
    缺键安全。**但 Package.GetPackage 本体是 XLua 委托（0x2793974 起走
    DelegateBridge），真身 Lua 加密**，「回忆录该发什么奖」无从得知 —— 所以
    只回 Package 的合法空包（8 个数组键全给空数组，不臆造奖励内容），
    与今天的未注册兜底相比不会更差（兜底连一个 Package 键都没有）。
    """
    try:
        gid = int(req.get("gun_id") or 0)
        sid = int(req.get("stage_id") or 0)
    except (TypeError, ValueError):
        gid = sid = 0

    def apply(d):
        if not gid or not sid:
            return 0
        rows = d.setdefault("gun_memoir_list", [])
        for r in rows:
            if (str(r.get("gun_id")) == str(gid)
                    and str(r.get("stage_id")) == str(sid)):
                return 0                  # 已解锁 → 幂等
        rows.append({"gun_id": str(gid), "stage_id": str(sid)})
        return 1

    n = state.mutate(apply, "Gun/memoir gun=%s stage=%s" % (gid, sid))
    if n:
        state.log_note("Gun/memoir 解锁 gun=%s stage=%s" % (gid, sid))
    return {"guns": [], "equips": [], "furniture": [],
            "gun_with_user_id": [], "fairys": [],
            "commander_uniform": [], "sangvis_list": [],
            "vehicle_component_list": []}


def max_cost_list():
    """商城「上限扩充」货架（content/mall/max_cost_list.json，mtime 热加载）。

    行 schema（官方实抓）：id / max_type / max_num / field / step / cost /
    describe / name。客户端 MallController.InitConstructionGoods →
    MallGood.InitConstructionGoodsData 会按玩家 max_limit 逐项索引这张表，
    **空表直接 ArgumentOutOfRangeException**（2026-10-08 实机 logcat 实证），
    商店整屏（含格林娜）都不建。文件缺失时回空表（保持旧行为，便于对照）。

    行语义（2026-10-24 反汇编 + 官方样本定案）：**多行字段的 max_num 是买到
    这一档之后的值（target）**——每个多行字段最后一行的 max_num 恰好等于官方
    max_limit 的上限（maxdorm 14/14、maxteam 14/14、max_fix_slot 8/8、
    max_gun_preset 6/6、max_upgrade_slot 4/4、max_build_slot 16/16、
    max_equip_build_slot 16/16）；且默认值字段（max_gun_preset=2、
    max_fix_slot=4）在「max_num==当前值才可买」的口径下无行可买，只有 target
    口径自洽。单行字段（maxgun/maxequip/max_fairy/max_sangvis）max_num=0 是
    「可重复购买」哨兵，与 target 无关。
    """
    try:
        with _lock:
            mtime = os.path.getmtime(MAX_COST_FILE)
            rec = _cache.get("maxcost")
            if not rec or rec[0] != mtime:
                with open(MAX_COST_FILE, encoding="utf-8") as f:
                    _cache["maxcost"] = (mtime, json.load(f))
            return _cache["maxcost"][1]
    except OSError:
        return []


def _max_cost_int(v, default=0):
    try:
        return int(v)
    except (TypeError, ValueError, OverflowError):
        return default


def pay_products():
    """getProducts 的响应（content/player/products.json，mtime 热加载）。

    客户端解析（ServerInfo::GetProductsWebRequest 反汇编，M3）：
      json["Err_No"] == 100 才走成功路径；顶层 Count-2 >= 1（即除
      Err_No/Err_Msg 外至少还有 1 个元素），随后逐项构造 PayProduct。
    文件缺失时回最小成功结构。
    """
    try:
        with _lock:
            mtime = os.path.getmtime(PRODUCTS_FILE)
            rec = _cache.get("products")
            if not rec or rec[0] != mtime:
                with open(PRODUCTS_FILE, encoding="utf-8") as f:
                    _cache["products"] = (mtime, json.load(f))
            return _cache["products"][1]
    except OSError:
        return {"Err_No": 100, "Err_Msg": ""}


@handler("Battlepass/index")
def battlepass_index(uid, req):
    """通行证/前线协议。样本 schema（gfport 0133 真实响应，M17 接入）：
    battlepass_with_user = 同账号真实历史行 + pt_item。行已一次性
    落 L1（battlepass_with_user / battlepass_pt_item 键），这里直出；
    回空表会让协议页空转、红点错乱。

    换期自动滚动：index 先 ensure 当期行（缺则建行 + 旧期标 expired +
    快照当期 pt 基数，见 _bp_ensure_row），再按当期口径下发 pt——此后
    getAllBonus/getBonus 无论带不带期号都有当期行可领，换期不再需要
    手工补档。pt 视图见 _bp_pt_view（10606 = 当期 pt）。

    2026-12-23 复核：持久化字段 free_bonus_pkg / paid_bonus_pkg 只用于
    历史等级回显的重建（见 _bp_pkg_store），属于非官方 L1 字段；响应里
    剔除它们（行浅拷贝后删除，不修改 L1 / l1() 缓存），避免把随领取
    增长的 Package JSON 串原样下发客户端。"""
    @_bp_pin
    def snapshot():
        ensure_battlepass_row_now()
        d = state.load()
        return {"battlepass_with_user": _bp_rows_view(d),
                "battlepass_pt_item": _bp_pt_view(d)}

    with state._lock:
        return snapshot()


def battlepass_rewards():
    """赛季配置（data/stc/battlepass_reward.json，mtime 热加载）。

    从客户端表 5187 抽出的列：free/paid = 等级:奖包id 地图（"1:110001,3:110002"），
    skin = "枪id_皮肤id"（客户端 get_showGunInfo/get_skinId 按 _ 切分），时间是
    "2026-09-14 00:00:00"。空 col9 的赛季（41 以后是官方占位行）在客户端会抛
    FormatException，见 2026-10-08 的 stc 补丁说明。
    """
    with _lock:
        mtime = os.path.getmtime(BP_REWARD_FILE)
        rec = _cache.get("bp_reward")
        if not rec or rec[0] != mtime:
            with open(BP_REWARD_FILE, encoding="utf-8") as f:
                _cache["bp_reward"] = (mtime, {str(r["id"]): r for r in json.load(f)})
        return _cache["bp_reward"][1]


def _level_map(text):
    """"1:110001,3:110002" → {1: 110001}（等级→奖包 id）。"""
    out = {}
    for chunk in str(text or "").split(","):
        lv, _, pid = chunk.partition(":")
        if lv.strip().isdigit() and pid.strip().isdigit():
            out[int(lv)] = int(pid)
    return out


def _bp_epoch(text):
    """"2026-10-19 00:00:00"（表 5187 本地时间串）→ epoch 秒；解析失败回 0。"""
    try:
        return int(time.mktime(time.strptime(
            str(text or "").strip()[:19], "%Y-%m-%d %H:%M:%S")))
    except (ValueError, OverflowError):
        return 0


def _bp_real_now():
    """前线协议兜底时钟：GF_CLIENT_NOW 开启时跟随 state.now()，否则走
    time.time()（保持旧行为——verify_plan2 的 l1_stub 会把 state.now 钉到
    固定值，默认路径不能被测试打桩带偏）。"""
    if (os.environ.get("GF_CLIENT_NOW") or "").strip():
        return float(state.now())
    return time.time()


def _bp_test_now():
    """验收测试钩子：GF_BP_NOW 把“当前时间”钉到指定时刻。

    只影响前线协议期号判定（_bp_current_id / _bp_ensure_row）。优先级：
      1. GF_BP_NOW（兼容别名，默认未设置）——值支持 epoch 秒或本地时间串
         "2026-11-23 12:00:00"；
      2. 未设置时跟随 GF_CLIENT_NOW 全局测试时钟（见 _bp_real_now；未设置
         GF_CLIENT_NOW 时就是真实时间）。
    用途：换期验收时只拨模拟器时间、由服务端钩子模拟未来时间，不必修改
    宿主机操作系统时钟；解析失败回落 _bp_real_now()。
    """
    raw = (os.environ.get("GF_BP_NOW") or "").strip()
    if not raw:
        return _bp_real_now()
    try:
        return float(raw)
    except ValueError:
        pass
    ts = _bp_epoch(raw)
    return float(ts) if ts else _bp_real_now()


_BP_OFF = object()
_BP_SNAPSHOT = ContextVar('battlepass_snapshot', default=None)


def _bp_pin(fn):
    """Use one override, reward table and clock from admission through application."""
    @wraps(fn)
    def pinned(*args, **kwargs):
        if _BP_SNAPSHOT.get() is not None:
            return fn(*args, **kwargs)
        token = _BP_SNAPSHOT.set((_bp_override(), battlepass_rewards(), _bp_test_now()))
        try:
            return fn(*args, **kwargs)
        finally:
            _BP_SNAPSHOT.reset(token)
    return pinned


def _bp_context_fresh():
    """Under the L1 lock, reject requests that queued across a BP change."""
    snapshot = _BP_SNAPSHOT.get()
    if snapshot is None:
        return True
    override, rewards, ts = snapshot
    live = battlepass_rewards()
    return (_bp_override() == override and live is rewards
            and (override == 'off' or _bp_scheduled_id(ts) == _bp_scheduled_id(_bp_test_now())))


def _bp_reward_table():
    snapshot = _BP_SNAPSHOT.get()
    return snapshot[1] if snapshot is not None else battlepass_rewards()


def _bp_override():
    try:
        import event_control
        return event_control.battlepass_override()
    except (OSError, ValueError):
        return None


def _bp_override_value():
    snapshot = _BP_SNAPSHOT.get()
    return snapshot[0] if snapshot is not None else _bp_override()


def _bp_temporarily_selected(bp):
    override = _bp_override_value()
    # 手选期成为自然期时也要正常结转，不能让前一期继续分享新增积分。
    return type(override) is int and str(override) == str(bp) and str(bp) != _bp_scheduled_id()


def _bp_current_id(now=None, *, disabled=None):
    """当前前线协议期号（只依赖表 5187 配置，不写死任何期号；支持 event_control 覆盖）。

    口径：start/end 均为本地时间——取覆盖 now 的行；落在空档取最近已开始
    的期；全都未开始取第一期（start 最小）。配置空 / 期号缺 → None，
    调用方保持旧行为（按请求里的 battlepass_id 找行）。配置最后一期
    结束后一直返回最后一期（滚动到新配置为止）。
    """
    ov = _bp_override_value()
    if ov == "off":
        return disabled
    if type(ov) is int:
        return str(ov)
    return _bp_scheduled_id(now)


def _bp_scheduled_id(now=None):
    """自然期号，不考虑管理台手选。"""
    if now is None:
        snapshot = _BP_SNAPSHOT.get()
        now = snapshot[2] if snapshot is not None else _bp_test_now()
    rows = []
    for r in _bp_reward_table().values():
        rid = str(r.get("id"))
        if rid:
            rows.append({"id": rid, "s": _bp_epoch(r.get("start")),
                         "e": _bp_epoch(r.get("end"))})
    if not rows:
        return None
    started = [r for r in rows if r["s"] and r["s"] <= now]
    if not started:
        return min(rows, key=lambda r: r["s"])["id"]
    covering = [r for r in started if not r["e"] or now <= r["e"]]
    if covering:
        return max(covering, key=lambda r: r["s"])["id"]
    return max(started, key=lambda r: r["s"])["id"]


def _bp_rows_read(d):
    """battlepass_with_user 的 dict 行列表（只读口径）。

    坏容器（dict 取 values、标量视为空）与非 dict 行都跳过，不得抛
    TypeError/AttributeError（2026-12-22 复核）。
    """
    rows = d.get("battlepass_with_user") if isinstance(d, dict) else None
    if isinstance(rows, list):
        return [r for r in rows if isinstance(r, dict)]
    if isinstance(rows, dict):
        return [v for v in rows.values() if isinstance(v, dict)]
    return []


# 仅用于内部历史回显重建的非官方 L1 字段；对外响应（Battlepass/index、
# 登录原文）不下发。
_BP_INTERNAL_FIELDS = ("free_bonus_pkg", "paid_bonus_pkg")


def _bp_rows_view(d):
    """Battlepass/index 对外视图：_bp_rows_read 的行剔除 *_pkg 内部字段。

    行与 L1 原行同形（含 id/user_id/battlepass_id/free_bonus/paid_bonus/
    extra_bonus/is_expired/start_time 等），只去掉 _BP_INTERNAL_FIELDS 的
    键（浅拷贝，不改 L1 原行）；没有内部键时返回浅拷贝同内容。"""
    out = []
    for row in _bp_rows_read(d):
        if any(k in row for k in _BP_INTERNAL_FIELDS):
            row = {k: v for k, v in row.items()
                   if k not in _BP_INTERNAL_FIELDS}
        out.append(row)
    return out


def _bp_rows_writable(d):
    """battlepass_with_user 可写 list：坏容器归一为 list（dict 保留下属 dict 行）。"""
    rows = d.get("battlepass_with_user")
    if isinstance(rows, list):
        return rows
    src = rows
    if isinstance(rows, dict):
        rows = [v for v in rows.values() if isinstance(v, dict)]
    else:
        rows = []
    d["battlepass_with_user"] = rows
    if src is not None:
        state.log_note("battlepass_with_user=%s 坏档已归一为 list（%d 行）"
                       % (type(src).__name__, len(rows)))
    return rows


def _bp_pt_base_map(d, create=False):
    """battlepass_pt_base 容器：非 dict 按 {} 处理（create 时写回并留痕）。"""
    base = d.get("battlepass_pt_base") if isinstance(d, dict) else None
    if isinstance(base, dict):
        return base
    out = {}
    if create:
        src = base
        d["battlepass_pt_base"] = out
        if src is not None:
            state.log_note("battlepass_pt_base=%s 坏档已归一为 dict"
                           % type(src).__name__)
    return out


def _bp_find_row(d, bp_id):
    return next((r for r in _bp_rows_read(d)
                 if str(r.get("battlepass_id")) == str(bp_id)), None)


def _bp_global_pt(d):
    """全局累计协议点数：**唯一真源** = item_with_user_info 里 10606 数量。

    旧实现读 battlepass_pt_item["10606"]，但任务/奖励实际发 10606 到
    item_with_user_info，battlepass_pt_item 常为 {} 或旧值（宿主 L1 就是
    {} vs item=1760）→ 协议按 1 级拒领。客户端 GameData.GetItem(10606)
    也以 item 数量为准；battlepass_pt_item["10606"] 只做兼容镜像（登录
    settle_battlepass_pt_now / 发奖路径 sync_battlepass_pt_item 同步）。
    """
    try:
        return max(0, int(_item_num(d, BP_PT_ITEM)))
    except (TypeError, ValueError, OverflowError):
        return 0


def _bp_pt_sync_due(d):
    """battlepass_pt_item["10606"] 是否需要对齐 item 10606（只读检查）。"""
    total, needs_merge = state.battlepass_points(d)
    if needs_merge:
        return True
    pt = d.get("battlepass_pt_item")
    if not isinstance(pt, dict):
        return total > 0
    if "10606" not in pt:
        return total > 0
    return str(pt.get("10606")) != str(total)


def _bp_saved_base(d, bp):
    return _request_uint(_bp_pt_base_map(d), (str(bp),))


_BP_TEMP_BASE = "_battlepass_pt_temporary_base"
_BP_CLOSED_PT = "_battlepass_pt_closed"
_BP_OPENING = "_battlepass_pt_opening"
_BP_SELECTED_LIVE = '_battlepass_selected_live'


def _bp_observe_live(d, bp):
    # 只凭当时在自然期内见过的手选余额补截止点，不拿事后的库存倒推。
    if (type(_bp_override_value()) is int and str(bp) == _bp_scheduled_id()
            and _bp_saved_base(d, bp) is not None and _bp_find_row(d, bp) is not None):
        return [str(bp), _bp_global_pt(d), _bp_saved_base(d, bp)]


def _bp_closed_points(d, bp, natural):
    """只读计算旧期积分；查看、领奖和入账使用相同的结转证据。"""
    saved = d.get(_BP_CLOSED_PT)
    if isinstance(saved, dict) and (points := _request_uint(saved, (str(bp),))) is not None:
        return points
    row = _bp_find_row(d, bp)
    pid = _request_uint({'id': bp}, ('id',), low=1)
    current = _request_uint({'id': natural}, ('id',), low=1)
    if row is None or pid is None or current is None or pid >= current:
        return None
    # A legacy hand-picked row already tracks earned points by its temporary basis.
    if _bp_temporary_base(d, bp) is not None:
        return None
    base = _bp_saved_base(d, bp)
    total = _bp_global_pt(d)
    if base is not None:
        openings = []
        opening_map = d.get(_BP_OPENING)
        if not isinstance(opening_map, dict):
            opening_map = {}
        table = _bp_reward_table()
        period_start = _bp_epoch((table.get(str(bp)) or {}).get('start'))
        for other in _bp_rows_read(d):
            oid = _request_uint(other, ('battlepass_id',), low=1)
            if oid is None or not pid < oid <= current or _bp_temporary_base(d, oid) is not None:
                continue
            boundary = _request_uint(opening_map, (str(oid),))
            if boundary is None:
                boundary = _bp_saved_base(d, oid)
            start = _bp_epoch((table.get(str(oid)) or {}).get('start'))
            if boundary is not None and base <= boundary <= total and start > period_start > 0:
                openings.append((start, boundary))
        if openings:
            return min(openings)[1] - base
        observed = d.get(_BP_SELECTED_LIVE)
        if observed == [str(bp), total, base]:
            return max(0, total - base)
        if base <= total and _bp_find_row(d, natural) is None:
            # 自然期尚未建行时，唯一仍有效的前期才可用实时余额结转。
            # 观察余额冲突、已有后期账本或临时期有独立积分时，不用总库存回推。
            natural_start = _bp_epoch((table.get(str(natural)) or {}).get('start'))
            predecessors = list(_bp_rollover_predecessors(d, natural, None))
            known_periods = [r.get('battlepass_id') for r in _bp_rows_read(d)
                             if _bp_temporary_base(d, r.get('battlepass_id')) is None]
            known_periods.extend(_bp_pt_base_map(d))
            known_periods.extend(opening_map)
            if isinstance(saved, dict):
                known_periods.extend(saved)
            observed_id = (_request_uint({'id': observed[0]}, ('id',), low=1)
                           if isinstance(observed, list) and len(observed) == 3 else None)
            if (natural_start > period_start > 0
                    and len(predecessors) == 1 and predecessors[0] is row
                    and (observed_id is None or observed_id < pid)
                    and not any((_request_uint({'id': other}, ('id',), low=1) or 0) > pid
                                for other in known_periods)
                    and all(_bp_temporary_base(d, other) == total for other in _bp_temporary_bases(d))):
                return total - base
    # No reliable cutoff: never turn the global inventory into historical eligibility.
    return 0


def _bp_store_closed_points(d, bp, points):
    frozen = d.get(_BP_CLOSED_PT)
    if not isinstance(frozen, dict):
        frozen = d[_BP_CLOSED_PT] = {}
    frozen[str(bp)] = str(points)


def _bp_repairable_expiry(d, bp, row):
    """Recognize the old local out-of-order rollover, not an ordinary historical row."""
    if row is None or str(row.get('is_expired')) != '1' or _bp_temporarily_selected(bp):
        return False
    if _bp_override_value() is not None or str(bp) != _bp_scheduled_id():
        return False
    pid = _request_uint({'id': bp}, ('id',), low=1)
    row_id = _request_uint(row, ('id',), low=1, high=state.ITEM_ROW_ID_MAX)
    base = _bp_saved_base(d, bp)
    if pid is None or row_id is None or base is None or _bp_temporary_base(d, bp) is not None:
        return False
    table = _bp_reward_table()
    period_start = _bp_epoch((table.get(str(bp)) or {}).get('start'))
    total = _bp_global_pt(d)
    suspect = False
    for other in _bp_rows_read(d):
        oid = _request_uint(other, ('battlepass_id',), low=1)
        opening = _bp_saved_base(d, oid)
        if oid is None or opening is None:
            continue
        if oid > pid:  # A known later natural period prevents reopening on clock rewind.
            return False
        oid_row = _request_uint(other, ('id',), low=5000001, high=state.ITEM_ROW_ID_MAX)
        started = _bp_epoch((table.get(str(oid)) or {}).get('start'))
        if (oid < pid and oid_row is not None and oid_row > row_id and 0 < started < period_start
                and str(other.get('start_time')) == str(started) and base <= opening <= total
                and str(other.get('is_expired')) == '0' and _bp_temporary_base(d, oid) is None):
            suspect = True
    return suspect


def _bp_temporary_bases(d):
    value = d.get(_BP_TEMP_BASE)
    return value if isinstance(value, dict) else {}


def _bp_temporary_base(d, bp):
    return _request_uint(_bp_temporary_bases(d), (str(bp),))


def _bp_row_base_due(d, cur):
    if cur is None:
        return False
    row = _bp_find_row(d, cur)
    if row is None:
        return True
    if str(row.get('is_expired')) == '1' and not _bp_temporarily_selected(cur):
        return _bp_repairable_expiry(d, cur, row)
    if _bp_saved_base(d, cur) is not None:
        observed = _bp_observe_live(d, cur)
        return observed is not None and observed != d.get(_BP_SELECTED_LIVE)
    if not _bp_temporarily_selected(cur):
        return True
    return (_bp_temporary_base(d, cur) is None
            and _bp_closed_points(d, cur, _bp_scheduled_id()) is None)


@_bp_pin
def ensure_battlepass_row_now():
    """登录/首页/商城静态表入口：换期后缺当期行时建行并快照 pt 基数。

    复核 3：登录 settle 以前只同步 battlepass_pt_item 镜像，不建当期行；
    换期后首次登录 / Index/home / Mall/staticTables 会在「无当期行」状态下
    把全局 pt 当当期 pt（旧期满级）。这里与 Battlepass/index 同口径补建行，
    返回 1=本次建行，0=无需改动（幂等，不写盘）。
    """
    cur = None

    def validate(d):
        nonlocal cur
        if not _bp_context_fresh():
            return False
        cur = _bp_current_id()
        return _bp_row_base_due(d, cur)

    changed, _ = state.mutate_if(validate, lambda d: _bp_ensure_row(d, cur, current=cur),
                                 "settleBattlepass: 建当期行或补基数")
    return int(changed)


@_bp_pin
def settle_battlepass_pt_now():
    """登录结算：确保当期行存在 + 把兼容键 battlepass_pt_item["10606"]
    同步为 item 10606 总量。

    复核 3：以前只同步镜像不 ensure，换期后登录/首页先显示旧期满级。
    现在同一 mutate 内先按 _bp_ensure_row 建当期行（快照基数），再同步镜像；
    幂等（行已存在且镜像一致不写盘）。返回 1=本次有改动，0=无需改动。
    """
    cur = None

    def validate(d):
        nonlocal cur
        if not _bp_context_fresh():
            return False
        cur = _bp_current_id()
        return (_bp_row_base_due(d, cur) or _bp_pt_sync_due(d)
                or bool(cur is not None and _bp_unlocked_missing_boxes(d, cur)))

    def apply(x):
        if cur is not None:
            _bp_ensure_row(x, cur, current=cur)
            _bp_repair_unlocked_boxes(x, cur)
        sync_battlepass_pt_item(x)

    changed, _ = state.mutate_if(
        validate, apply, "settleBattlepassPt: 当期行 + battlepass_pt_item.10606 ← item 10606")
    return int(changed)


def _bp_unlock_boxes(cfg):
    """当期协议解锁道具列表（5187.boxes，如 45 期 "140089;140090"）。

    客户端 PassOrderUserData.UnlockLevel 原生按当期 boxes[0]/boxes[1] 的
    GetItem 判 Basic/AdvancedPlus；旧实现写死 BP_UNLOCK_ITEM=140085（43期）
    会让 44+ 期解锁显示错。boxes 空/缺才回退旧常量仅作兼容。
    """
    out = []
    for part in str((cfg or {}).get("boxes") or "").replace(",", ";").split(";"):
        s = part.strip()
        if s.isdigit() and int(s) > 0 and int(s) not in out:
            out.append(int(s))
    return out or [BP_UNLOCK_ITEM]


def _bp_unlocked_missing_boxes(d, bp):
    """只读检查：当期已解锁行仍缺哪些 boxes 解锁权益。

    旧档 HEAD 购买只写 row.extra_bonus="1" + item 140085，不补当前期
    boxes（如 45 期 140089/140090）。只对**当期且未过期**、锁内已解锁行
    生效；未解锁行不得凭旧 140085 标记跨期解锁。
    """
    if _bp_request_expired(d, bp):
        return []
    row = _bp_find_row(d, bp)
    if row is None or str(row.get("extra_bonus")) != "1":
        return []
    boxes = _bp_unlock_boxes(_bp_reward_table().get(str(bp)) or {})
    return [box_id for box_id in boxes if _item_num(d, box_id) <= 0]


def _bp_repair_unlocked_boxes(d, bp):
    """事务锁内补发当期已解锁行缺失的 boxes 权益（不扣钻/不重复发）。

    返回实际补发的道具 id 列表。未解锁/过期/非当期行不修。
    """
    missing = _bp_unlocked_missing_boxes(d, bp)
    for box_id in missing:
        state.add_item(d, box_id, 1)
    return missing


_BP_CURRENT_UNSET = object()


def _bp_rollover_predecessors(d, bp, row):
    """只有另一个期号合法、且明确标为有效的早期行才是换期证据。"""
    current = _request_uint({"id": bp}, ("id",), low=1)
    if current is None:
        return
    for other in _bp_rows_read(d):
        previous = _request_uint(other, ("battlepass_id",), low=1)
        if (other is not row and previous is not None and previous < current
                and str(other.get("is_expired")) == "0"
                and _bp_temporary_base(d, other.get("battlepass_id")) is None):
            yield other


def _bp_initial_base(d, bp, predecessors, now=None):
    if predecessors:
        return _bp_global_pt(d)
    if _bp_temporarily_selected(bp):
        # 有些导入档已含未来期行但没有基数，也不能凭这行继承旧期库存。
        scheduled = _bp_scheduled_id(now)
        natural = _request_uint({"id": scheduled}, ("id",), low=1)
        selected = _request_uint({"id": bp}, ("id",), low=1)
        if natural is not None and selected is not None and selected > natural:
            return _bp_global_pt(d)
    return 0


def _bp_existing_base(d, bp, row):
    return _bp_initial_base(d, bp, next(_bp_rollover_predecessors(d, bp, row), None))


def _bp_initialize_base(d, bp, base, predecessors):
    bp = str(bp)
    if _bp_temporarily_selected(bp):
        temporary = d.setdefault(_BP_TEMP_BASE, {})
        if not isinstance(temporary, dict):
            temporary = d[_BP_TEMP_BASE] = {}
        temporary[bp] = str(base)
        return

    # 已手选的期只承接实际归属本期的点数，换期照常关闭旧期。
    temporary = _bp_temporary_bases(d)
    saved = _bp_temporary_base(d, bp)
    bases = _bp_pt_base_map(d, create=True)
    bases[bp] = str(base if saved is None else saved)
    opening = d.get(_BP_OPENING)
    if not isinstance(opening, dict):
        opening = d[_BP_OPENING] = {}
    opening[bp] = str(_bp_global_pt(d))
    if bp in temporary:
        temporary.pop(bp)
        if not temporary:
            d.pop(_BP_TEMP_BASE)
    for other in predecessors:
        prior = str(other.get('battlepass_id'))
        prior_base = _bp_saved_base(d, prior)
        # This transaction observes the actual cutoff, unlike a legacy import.
        frozen = d.get(_BP_CLOSED_PT)
        if not isinstance(frozen, dict) or _request_uint(frozen, (prior,)) is None:
            if prior_base is not None:
                points = max(0, _bp_global_pt(d) - prior_base)
            else:
                # A lone legacy period used the global inventory; if an earlier
                # row exists, a missing basis cannot prove that allocation.
                prior_id = _request_uint(other, ('battlepass_id',), low=1)
                earlier = any(0 < (_request_uint(r, ('battlepass_id',), low=1) or 0) < prior_id
                              for r in _bp_rows_read(d))
                points = 0 if earlier else _bp_global_pt(d)
            _bp_store_closed_points(d, prior, points)
        other["is_expired"] = "1"


@_bp_pin
def _bp_prepare_point_grant(d, amount):
    period = _bp_current_id()
    if period is not None:
        _bp_ensure_row(d, period, current=period)
        _bp_attribute_awarded_points(d, period, amount)


def _bp_attribute_awarded_points(d, period, amount):
    """全局物品仍累加一次；暂时挂起的期不分享本期发放。"""
    active = str(period)
    observed = _bp_observe_live(d, active)
    if observed is not None:
        observed[1] += amount
        d[_BP_SELECTED_LIVE] = observed
    if _bp_temporarily_selected(active):
        # Natural and closed seasons each only receive their own increments.
        natural = _bp_scheduled_id()
        row = _bp_find_row(d, natural) if natural is not None and natural != active else None
        closed = _bp_closed_points(d, active, natural)
        if closed is not None:
            _bp_store_closed_points(d, active, closed + amount)
            if row is None:
                # Establish the natural cutoff before a historical credit can
                # enter the global stock. The pinned override still owns it.
                row = _bp_ensure_row(d, natural, current=natural)
        if row is not None and not _bp_request_expired(d, natural, current=natural):
            base = _bp_saved_base(d, natural)
            if (base is None and _bp_temporary_base(d, natural) is None
                    and next(_bp_rollover_predecessors(d, natural, row), None) is None):
                base = 0
            if base is not None:
                _bp_pt_base_map(d, create=True)[natural] = str(base + amount)
    temporary = _bp_temporary_bases(d)
    for bp in temporary:
        if bp != active and (base := _bp_temporary_base(d, bp)) is not None:
            temporary[bp] = str(base + amount)


def _bp_ensure_row(d, bp_id, now=None, *, current=_BP_CURRENT_UNSET):
    """确保期号 bp_id 的 battlepass_with_user 行存在；缺则建行并滚动旧期。

    换期自动滚动的落点（根因：requests.log 2026-10-24 实锤——客户端带
    当期 44 来一键领取，L1 是一次性快照只有到 43 的行，getAllBonus 精确
    匹配不到 → status 0；此前 43 期是 2026-10-08 手工补的，每换一期必复发）。

    只为**当期**（_bp_current_id）建行——客户端只对当期发领奖请求，老期
    缺行是正常历史，不补造（也避免给老期建行时把当期行误标过期）。建行时
    一次性做三件事（幂等，行已存在则原样返回）：
      1. 按官方行形建新行（字段与 L1 既有行同形，全字符串）；
      2. 快照当期 pt 基数到 d["battlepass_pt_base"][bp_id]（全局累计
         **item 10606 数量** → 当期 pt = 全局 − 基数）：新期等级从 0 重新
         起算，旧期行的领取历史一律不动；
      3. 把其它期行标 is_expired="1"（只在建行时做一次）。
    """
    row = _bp_find_row(d, bp_id)
    cur = _bp_current_id(now) if current is _BP_CURRENT_UNSET else current
    if row is not None:
        if str(cur) == str(bp_id) and _bp_row_base_due(d, cur):
            if str(row.get('is_expired')) == '1' and not _bp_temporarily_selected(bp_id):
                row['is_expired'] = '0'  # due only with trusted repair evidence
            elif _bp_saved_base(d, bp_id) is None:
                predecessors = list(_bp_rollover_predecessors(d, bp_id, row))
                _bp_initialize_base(d, bp_id, _bp_initial_base(d, bp_id, predecessors, now), predecessors)
            observed = _bp_observe_live(d, bp_id)
            if observed is not None:
                d[_BP_SELECTED_LIVE] = observed
        return row
    if cur is None or str(cur) != str(bp_id):
        return None
    cfg = _bp_reward_table().get(str(bp_id)) or {}
    rows = _bp_rows_writable(d)
    raw_ui = d.get("user_info") if isinstance(d, dict) else None
    if isinstance(raw_ui, dict):
        uid = str(raw_ui.get("id") or "")
    else:
        uid = ""
        if isinstance(d, dict) and "user_info" in d:
            state.log_note("_bp_ensure_row: user_info=%s 坏档按空处理"
                           % type(raw_ui).__name__)
    row = {
        "id": state.next_id(d, "battlepass_with_user"),
        "user_id": uid,
        "battlepass_id": str(bp_id),
        "free_bonus": "",
        "paid_bonus": "0",
        "extra_bonus": "0",
        "is_expired": "0",
        "start_time": str(_bp_epoch(cfg.get("start")) or 0),
    }
    rows.append(row)
    others = list(_bp_rollover_predecessors(d, bp_id, row))
    _bp_initialize_base(d, bp_id, _bp_global_pt(d), others)
    observed = _bp_observe_live(d, bp_id)
    if observed is not None:
        d[_BP_SELECTED_LIVE] = observed
    return row


def _bp_current_pt(d, *, current=_BP_CURRENT_UNSET):
    """当期 pt：全局累计 item 10606 数量 − 当期建行基数（换期从 0 起，旧行不动）。

    单一真源 = item_with_user_info 10606（见 _bp_global_pt）。当期行还没建
    （纯读端点、尚未 ensure）时**按 0 显示**：换期后新期尚未开始计分，
    不能再把全局（含旧期）当当期值显示成旧期满级（复核 3）。建行那一刻
    快照的基数 = 当时全局值，因此 ensure 前后都是 0，不会跳变。
    """
    pt = _bp_global_pt(d)
    cur = _bp_current_id(disabled=_BP_OFF) if current is _BP_CURRENT_UNSET else current
    if cur is _BP_OFF:
        return 0
    if cur is None:
        return pt
    row = _bp_find_row(d, cur)
    if row is None:
        return 0
    if _bp_temporarily_selected(cur):
        closed = _bp_closed_points(d, cur, _bp_scheduled_id())
        if closed is not None:
            return closed
    base = _bp_saved_base(d, cur)
    if base is None:
        base = _bp_temporary_base(d, cur)
    if base is None:
        base = _bp_existing_base(d, cur, row)
    return max(0, pt - base)


def _bp_pt_view(d):
    """对客户端下发的 battlepass_pt_item 视图：10606 换算成当期 pt。

    客户端协议等级/经验条按 pt÷30+1 自算（mall_gem_to_item 实证口径），
    服务端 _bp_level 同口径——两边必须同时切当期，否则换期后客户端
    显示高等级、服务端按当期等级拒绝领取（格子可点却拿不到）。
    """
    raw = d.get("battlepass_pt_item")
    view = dict(raw) if isinstance(raw, dict) else {}
    view["10606"] = str(_bp_current_pt(d))
    return view


def patch_battlepass_pt_login_text(text):
    """登录 Index/index 的 L1 原文：把 battlepass_pt_item 替换为当期视图。

    settle_battlepass_pt_now 落盘的兼容镜像 battlepass_pt_item["10606"] 是
    item 10606 全局总量，而 Index/home、Battlepass/index、Mall/staticTables
    都经 _bp_pt_view 下发当期 pt（换期后从 0 起）。登录原文若直接给全局值，
    客户端登录阶段读到的会是旧期满级。这里只在响应文本上替换（不改盘），
    与原文本语义一致时原样返回；JSON 解析失败也原样返回，不影响登录。

    2026-12-23 复核：同 Battlepass/index，battlepass_with_user 行里的
    free_bonus_pkg / paid_bonus_pkg（内部历史回显字段）也要从响应文本剔除
    （_BP_INTERNAL_FIELDS），避免非官方字段随登录原文下发；落盘 L1 不改。
    """
    if not isinstance(text, str):
        return text
    try:
        d = json.loads(text)
    except (TypeError, ValueError):
        return text
    if not isinstance(d, dict):
        return text
    changed = False
    raw = d.get("battlepass_pt_item")
    view = _bp_pt_view(d)
    if not (isinstance(raw, dict) and raw == view):
        d["battlepass_pt_item"] = view
        changed = True
    rows = d.get("battlepass_with_user")
    if isinstance(rows, list):
        clean = []
        for row in rows:
            if isinstance(row, dict) and any(
                    k in row for k in _BP_INTERNAL_FIELDS):
                row = {k: v for k, v in row.items()
                       if k not in _BP_INTERNAL_FIELDS}
                changed = True
            clean.append(row)
        if changed:
            d["battlepass_with_user"] = clean
    elif isinstance(rows, dict):
        clean = {}
        for k, row in rows.items():
            if isinstance(row, dict) and any(
                    x in row for x in _BP_INTERNAL_FIELDS):
                row = {x: v for x, v in row.items()
                       if x not in _BP_INTERNAL_FIELDS}
                changed = True
            clean[k] = row
        if changed:
            d["battlepass_with_user"] = clean
    if not changed:
        return text
    try:
        return json.dumps(d, ensure_ascii=False, separators=(",", ":"))
    except (TypeError, ValueError):
        return text


def _bp_level(d, *, current=_BP_CURRENT_UNSET):
    """当前协议等级：当期 pt ÷ battlepass_lvup_exp(30) + 1，上限 45。

    与客户端同口径（实机：720 → 等级 25、经验 00/30；见 game_config_info 的
    battlepass_lvup_exp / battlepass_lv_upperlimit）。pt 为**当期**口径
    （_bp_current_pt：换期建行时快照基数，新期从 0 重新起算）。
    """
    return min(_bp_current_pt(d, current=current) // 30 + 1, 45)


def bp_price():
    """钻石解锁价（实时读取 content/battlepass.json；无有效配置回 30）。"""
    try:
        with open(BP_PRICE_FILE, encoding="utf-8") as f:
            config = json.load(f)
        raw = config.get("price_gem") if isinstance(config, dict) else None
        if type(raw) in (int, str):
            price = int(raw)
            if 0 < price <= 2147483644:  # leave room for the wire confirmation parameter
                return price
    except (OSError, ValueError):
        pass
    return 30


def _has_bp_marker(d):
    """（已退役 2026-10-24）持有标记道具 140085 → 付费轨解锁的全局判定。

    换期滚动后付费解锁改为**按行**（row.extra_bonus=="1"，type=99 购买写
    当期行）；2026-12-21 起 type=99 按当期 5187.boxes 发全部解锁道具（44 期
    140087/140088、45 期 140089/140090 等），不再写死 140085。本函数仅保留
    为 43 期旧判定参考，端点不使用——否则老期买过等于永久解锁每一期。
    """
    for it in d.get("item_with_user_info") or []:
        if (str(it.get("item_id")) == str(BP_UNLOCK_ITEM)
                and int(it.get("number") or 0) > 0):
            return True
    return False


def _bp_valid_request(req):
    if not isinstance(req, dict):
        return False
    for key in ('battlepass_id', 'type', 'param'):
        if key not in req:
            continue
        value = req[key]
        if type(value) not in (str, int):
            return False
        text = str(value)
        if not (text.isascii() and text.isdecimal() and len(text) <= 19):
            return False
    return True


def _bp_request_expired(d, bp, *, current=_BP_CURRENT_UNSET):
    """请求期号是否非当期或该期行已标过期（2026-12-22 复核）。

    旧实现 getAllBonus/getBonus 不校验期号/过期：换期后旧期行仍存在且
    _bp_level 恒按**当期** pt 算，旧期请求会被放大成当期 45 级并照发奖。
    当期配置不可判定（_bp_current_id() is None）时保持旧行为。
    """
    cur = _bp_current_id(disabled=_BP_OFF) if current is _BP_CURRENT_UNSET else current
    if cur is _BP_OFF or (cur is not None and str(cur) != str(bp)):
        return True
    row = _bp_find_row(d, bp)
    return (row is not None and str(row.get("is_expired")) == "1"
            and not _bp_temporarily_selected(bp) and not _bp_repairable_expiry(d, bp, row))


def _bp_accept_row(d, bp, current):
    if _bp_request_expired(d, bp, current=current):
        return False
    return _bp_find_row(d, bp) is not None or (current is not None and str(current) == bp)


_BP_PKG_FIELDS = {"free": "free_bonus_pkg", "paid": "paid_bonus_pkg"}


def _bp_claimed_levels(raw):
    """已领等级串 → set[int]；过滤占位 0/坏段/超长数字（不抛 ValueError）。"""
    out = set()
    for part in str(raw or "").split(","):
        s = part.strip()
        if not (s.isascii() and s.isdigit()):
            continue
        try:
            lv = int(s)
        except (TypeError, ValueError, OverflowError):
            continue
        if lv != 0:
            out.add(lv)
    return out


def _bp_legacy_package(prize_id):
    """历史已领等级按**旧版 7 列 _grant_prize 实发口径**重建 Package。

    2026-12-22 复核：本批之前的已领等级没有 free_bonus_pkg/paid_bonus_pkg
    持久化，不能直接 `_prize_package` 现场重建 26 列——旧版先按 prize_info
    7 列发奖，只有 7 列全空时才回退全列；因此 120006 的 coins(2-180)、
    120010 的 core(40)、120205 的 gem(680) 等历史上并没有实际入账。
    这里只回显旧版实际会发的 mp/ammo/mre/part/gun_id/item_ids；7 列全空
    时才回退全列包（与旧版 fallback 一致）。仅用于响应回显，不落账。
    """
    pkg = _package()
    row = prize_rows().get(str(prize_id or ""))
    if not row:
        return pkg
    try:
        _, pmp, pammo, pmre, ppart, gun, items = row
    except (TypeError, ValueError):
        return _prize_package(prize_id)
    granted = False
    for key, value in (("mp", pmp), ("ammo", pammo),
                       ("mre", pmre), ("part", ppart)):
        try:
            n = int(value or 0)
        except (TypeError, ValueError, OverflowError):
            n = 0
        if n:
            pkg[key] = n
            granted = True
    gun = str(gun or "").strip()
    first = gun.split(",")[0].strip()
    if first.isdigit() and int(first) > 0:
        pkg["gun_id"] = [int(first)]
        granted = True
    chunks = ["%d-%d" % (iid, cnt) for iid, cnt in _item_chunks(items)]
    if chunks:
        pkg["item_ids"] = ",".join(chunks)
        granted = True
    if not granted:
        full = _prize_package(prize_id)
        if any(full.get(k) for k in _PKG_KEYS):
            return full
    return pkg


def _bp_pkg_map(row, kind):
    """battlepass 行持久化的已领等级实际 Package → {等级(int): dict}。"""
    key = _BP_PKG_FIELDS[kind]
    raw = row.get(key) if isinstance(row, dict) else None
    if isinstance(raw, dict):
        src = raw
    elif isinstance(raw, str) and raw.strip():
        try:
            src = json.loads(raw)
        except (TypeError, ValueError):
            src = {}
    else:
        src = {}
    out = {}
    if isinstance(src, dict):
        for k, v in src.items():
            if str(k).isdigit() and isinstance(v, dict):
                out[int(k)] = v
    return out


def _bp_pkg_store(row, kind, level, pkg):
    """把本次 _grant_prize 实际落账 Package 持久化到行，供历史等级回显。

    复核：旧实现对历史已领等级按 _prize_package 现场重建；若 5187 奖包含
    furniture/equip_ids，占位重建会给 dorm_with_user_id=0 / 缺 equips。
    这里把 capture 的实际 Package（已回写家具真实实例 id/equips、已按 num
    缩放）按等级存 row[key]（JSON 字符串，与 L1 全字符串口径一致）。
    """
    if not isinstance(row, dict) or not isinstance(pkg, dict):
        return
    key = _BP_PKG_FIELDS[kind]
    m = _bp_pkg_map(row, kind)
    m[int(level)] = pkg
    row[key] = json.dumps({str(k): m[k] for k in sorted(m)},
                          ensure_ascii=False, separators=(",", ":"))


class _BpNoGrant(Exception):
    """没有新奖可发时跳过无意义的存档写入。"""


def _bp_claim_levels(d, row, kind, rewards, lv):
    """只发并回显本次新领的 5079 全列奖包；历史保留在登录/协议首页。"""
    field = kind + "_bonus"
    claimed = _bp_claimed_levels(row.get(field))
    bonus = {}
    for level, pid in sorted(rewards.items()):
        if not 0 < level <= lv or level in claimed:
            continue
        if not _prize_all_row(pid):
            continue  # 缺全列表时留待重试，不用七列不完整奖包标记已领。
        cap = []
        _grant_prize(d, pid, capture=cap)
        if not cap:
            continue
        _bp_pkg_store(row, kind, level, cap[-1])
        bonus[str(level)] = {k: v for k, v in cap[-1].items() if v}
        claimed.add(level)
    if bonus:
        row[field] = ",".join(str(x) for x in sorted(claimed))
    return bonus


@handler("Battlepass/getAllBonus")
@_bp_pin
def battlepass_all_bonus(uid, req):
    """一键领取协议奖励（客户端 GetAllPrize → RequestGetAllBonus）。

    PassOrderDynamicData.AddData 合并字典键。RequestGetAllBonus 对每个键的值
    调 Package.AddPackageJson，再统一 GetPackage。不能回放已领档，也不能用 1
    占位。登录 / index 仍走 SetData，读取行内完整的逗号分隔领取历史。

    发奖口径：免费轨 = free 地图里 ≤ 当前等级且未领的等级，逐级发奖池表 5079 的
    奖包（如 110014 → 道具 601×2），已领等级写回 free_bonus。
    付费轨只在当期行已解锁（row.extra_bonus=="1"，type=99 购买写入；换期后
    按行重新解锁）时照同口径发放；**购买走 Battlepass/getBonus type=99**
    （见 battlepass_get_bonus）——别在这里混扣钻逻辑，否则未解锁时点「一键
    领取」会被误扣 30 钻。请求不带期号时兜底当期（_bp_current_id）。
    """
    if not _bp_valid_request(req):
        return {"status": 0}
    bp = str(req.get("battlepass_id") or "")
    if not bp:
        bp = str(_bp_current_id() or "")
    cfg = _bp_reward_table().get(bp) or {}
    free = _level_map(cfg.get("free"))
    paid = _level_map(cfg.get("paid"))
    current = None

    def validate(d):
        nonlocal current
        if not _bp_context_fresh():
            return False
        current = _bp_current_id(disabled=_BP_OFF)
        return _bp_accept_row(d, bp, current)

    def apply(d):
        row = _bp_ensure_row(d, bp, current=current)
        lv = _bp_level(d, current=current)
        free_bonus = _bp_claim_levels(d, row, "free", free, lv)
        paid_bonus = {}
        if str(row.get("extra_bonus")) == "1":
            paid_bonus = _bp_claim_levels(d, row, "paid", paid, lv)
        if not free_bonus and not paid_bonus:
            raise _BpNoGrant
        return free_bonus, paid_bonus

    try:
        accepted, res = state.confirmed_mutate_if(validate, apply, "Battlepass/getAllBonus id=%s" % bp)
    except _BpNoGrant:
        accepted, res = True, ({}, {})
    if not accepted:
        return {"status": 0}
    free_bonus, paid_bonus = res
    return {
        "battlepass_id": int(bp) if bp.isdigit() else bp,
        "free_bonus": free_bonus,
        "paid_bonus": paid_bonus,
        "extra_bonus": {},
    }


@handler("Battlepass/getBonus")
@_bp_pin
def battlepass_get_bonus(uid, req):
    """单级领取 / 本地移植购买通道（客户端 RequestGetBonus → Battlepass/getBonus）。

    请求（RequestGetBonus::Request 反汇编定案）：
      {"battlepass_id": X, "type": T, "param": P}
    type=1/2 成功回调按 param 查 bonus。只对本次实发返回等级键，客户端才会
    调 GetPackage；空数组也会进入回调，所以拒领或重领不能用 [] 占位。

    - type=99（本地移植约定）：当期行未解锁时扣配置钻价并发当期 5187.boxes
      （如 45 期=140089/140090），只解锁不代领。服务端按当期行 extra_bonus
      判权益，客户端按当期道具和响应同步。成功始终回空 bonus、当期期号与
      unlock_items；param=1 另外提供 gf_bp（锁内确认的余额及本次是否首购）。
      param=3+报价确认下单，锁内拒绝已过时的报价。
      battlepass_id=-1、param=目标期号为只读报价；旧服务端拒绝负期号，不会扣款。
      换期后当期行缺失 → 自动建行再买（_bp_ensure_row）。
    - type=1/2（官方口径：1=免费轨 2=付费轨，param=等级）：单级领取，幂等。
      首次领取保留非空数组 ["等级:奖包id"]，GetPackage 会对附加 JSON 取 [0]。
    请求不带期号时兜底当期（_bp_current_id）；当期行缺失 → 自动建行。
    钻石不够 / 无此协议行 → {"status": 0}。
    """
    quote_request = (isinstance(req, dict) and str(req.get("battlepass_id")) == "-1"
                     and str(req.get("type")) == "99")
    if quote_request:
        req = {**req, "battlepass_id": req.get("param")}
    if not _bp_valid_request(req):
        return {"status": 0}
    bp = str(req.get("battlepass_id") or "")
    if not bp:
        bp = str(_bp_current_id() or "")
    btype = int(req.get("type", 0))
    param = int(req.get("param", 0))
    cfg = _bp_reward_table().get(bp) or {}
    d0 = None
    if btype in (1, 2, 99):
        # 只读期号/过期校验（不改档、不写 changes.log）：非当期或已过期
        # 行一律拒绝（2026-12-22 复核：旧期行不得按当期等级领取/解锁）。
        d0 = state.load()
        if _bp_request_expired(d0, bp):
            return {"status": 0}

    if btype == 99:
        bp_value = int(bp) if bp.isdigit() else bp
        if quote_request:
            current = _bp_current_id(disabled=_BP_OFF)
            if not _bp_accept_row(d0, bp, current):
                return {"status": 0}
            return {"status": 1, "bonus": {}, "unlock_items": [], "battlepass_id": bp_value,
                    "gf_bp_quote": {"battlepass_id": bp_value, "price_gem": bp_price()}}
        quoted = param - 3 if param >= 3 else None
        unlock_boxes = _bp_unlock_boxes(cfg)

        def reply(gem, purchased, snapshot=None):
            out = {"bonus": {}, "unlock_items": list(unlock_boxes), "battlepass_id": bp_value}
            if quoted is not None:
                revision = _mc_int(d0 if snapshot is None else snapshot, '_bp_wallet_revision')
                if revision > 0:
                    out['gf_wallet_revision'] = revision
            if param == 1 or quoted is not None:
                out["gf_bp"] = {"battlepass_id": bp_value, "gem": gem,
                                "purchased": int(purchased)}
            return out
        # 只读前置判断（不改档、不写 changes.log）：已解锁幂等直接返回；
        # 行缺失且非当期 → status 0；未解锁且钻石不足 → status 0。
        row0 = _bp_find_row(d0, bp)
        if row0 is None:
            cur0 = _bp_current_id()
            if cur0 is None or str(cur0) != str(bp):
                return {"status": 0}
        elif str(row0.get("extra_bonus")) == "1":
            # 已解锁不直接回包：与登录共用锁内迁移，只补缺失权益、不扣钻，
            # 防止旧档（HEAD type=99 只写 extra_bonus+140085）永远回空箱。
            # 无缺失时不发起 mutate，避免重复购买产生无意义写盘/日志。
            if _bp_unlocked_missing_boxes(d0, bp):
                missing = []

                def can_repair(d):
                    row = _bp_find_row(d, bp)
                    if (not _bp_context_fresh() or _bp_request_expired(d, bp) or row is None
                            or str(row.get('extra_bonus')) != '1'):
                        return False
                    missing[:] = [box_id for box_id in unlock_boxes if _item_num(d, box_id) <= 0]
                    if not missing:
                        raise _BpNoGrant(reply(_mall_gem_balance(d), False, d))
                    return True

                def repair(d):
                    for box_id in missing:
                        state.add_item(d, box_id, 1)
                    return reply(_mall_gem_balance(d), False, d)

                try:
                    accepted, repaired = state.confirmed_mutate_if(
                        can_repair, repair,
                        "Battlepass/getBonus repair id=%s boxes=%s" % (bp, unlock_boxes))
                except _BpNoGrant as exc:
                    return exc.args[0]
                if not accepted:
                    return {"status": 0}
                return repaired
            return reply(_mall_gem_balance(d0), False)
        if quoted is None and _mall_gem_balance(d0) < bp_price():
            return {"status": 0}

        current, price, stale = None, 0, False

        def validate(d):
            nonlocal current, price, stale
            if not _bp_context_fresh():
                return False
            current = _bp_current_id(disabled=_BP_OFF)
            if not _bp_accept_row(d, bp, current):
                return False
            row = _bp_find_row(d, bp)
            if row is not None and str(row.get("extra_bonus")) == "1":
                return True
            price = bp_price()
            stale = quoted is not None and quoted != price
            return not stale and _mall_gem_balance(d) >= price

        def apply(d):
            row = _bp_ensure_row(d, bp, current=current)
            purchased = str(row.get("extra_bonus")) != "1"
            if purchased:   # 付费解锁按行（每期单独）
                state.add_res(d, gem=-price)
                for box_id in unlock_boxes:
                    state.add_item(d, box_id, 1)
                # 跨重登解锁标记：客户端 SetData 把行 extra_bonus 吃进
                # dynamicDataMap.extraBonus（Lua 热修读它判解锁）；当期 boxes
                # 道具照发让原生 PassOrderUserData.UnlockLevel 按 GetItem 判定。
                row["extra_bonus"] = "1"
            else:
                # 并发：锁外看到未解锁，锁内已被另一请求置 1 → 不再扣钻，
                # 仅补缺失（已有 boxes 不重复发）。
                if not _bp_repair_unlocked_boxes(d, bp):
                    raise _BpNoGrant(reply(_mall_gem_balance(d), False, d))
            if purchased:
                d['_bp_wallet_revision'] = _mc_int(d, '_bp_wallet_revision') + 1
            return reply(_mall_gem_balance(d), purchased, d)

        try:
            accepted, out = state.confirmed_mutate_if(
                validate, apply, "Battlepass/getBonus buy id=%s boxes=%s" % (bp, unlock_boxes))
        except _BpNoGrant as exc:
            return exc.args[0]
        if stale:
            return {"status": 0, "gf_bp_quote": {"battlepass_id": bp_value, "price_gem": price}}
        return out if accepted else {"status": 0}

    if btype in (1, 2):
        kind = "free" if btype == 1 else "paid"
        tmap = _level_map(cfg.get(kind))
        # 只读前置判断（不改档、不写 changes.log）：无此协议行 / 未解锁付费轨
        # 直接按原响应口径拒绝，不进入 state.mutate。
        row0 = _bp_find_row(d0, bp)
        if param not in tmap:
            return {"status": 0}
        if row0 is None:
            cur0 = _bp_current_id()
            if cur0 is None or str(cur0) != str(bp):
                return {"status": 0}
            if btype == 2:
                return {"bonus": {}}
        elif btype == 2 and str(row0.get("extra_bonus")) != "1":
            return {"bonus": {}}

        current = None
        locked_paid = False

        def validate(d):
            nonlocal current, locked_paid
            if not _bp_context_fresh():
                return False
            current = _bp_current_id(disabled=_BP_OFF)
            if not _bp_accept_row(d, bp, current):
                return False
            row = _bp_find_row(d, bp)
            locked_paid = btype == 2 and (row is None or str(row.get("extra_bonus")) != "1")
            return not locked_paid

        def apply(d):
            row = _bp_ensure_row(d, bp, current=current)
            if not _bp_claim_levels(d, row, kind, {param: tmap[param]}, _bp_level(d, current=current)):
                raise _BpNoGrant

        try:
            accepted, _ = state.confirmed_mutate_if(validate, apply, "Battlepass/getBonus id=%s t=%d p=%d"
                                          % (bp, btype, param))
        except _BpNoGrant:
            return {"bonus": {}}
        if not accepted:
            return {"bonus": {}} if locked_paid else {"status": 0}
        return {"bonus": {str(param): ["%d:%d" % (param, tmap[param])]}}

    return {"bonus": {}}


DEVELOP_FORMULAS = {
    "gun_normal": {"kind": "gun", "obtain": 1, "ranks": (2, 3, 4, 5),
                   "id": 0},
    "gun_heavy": {"kind": "gun", "obtain": 2, "ranks": (3, 4, 5),
                  "id": 2},
    "gun_special": {"kind": "gun", "obtain": 3, "ranks": (2, 3, 4, 5),
                    "id": 3},
    "equip_normal": {"kind": "equip", "obtain": 3, "ranks": (2, 3, 4, 5),
                     "id": 20},
    "equip_heavy": {"kind": "equip", "obtain": 3, "ranks": (3, 4, 5),
                    "id": 21},
    "equip_special": {"kind": "equip", "obtain": 3, "ranks": (3, 4, 5),
                      "id": 22},
    "fairy_normal": {"kind": "fairy", "obtain": 0,
                     "id": 10},
    "fairy_heavy": {"kind": "fairy", "obtain": 0,
                    "id": 11},
    "fairy_special": {"kind": "fairy", "obtain": 0,
                      "id": 12},
}


def _formula_input_level(req):
    """请求里的 input_level/devLevel（缺省 0）。"""
    for k in ("input_level", "devLevel", "inputLevel"):
        v = (req or {}).get(k)
        try:
            return max(0, int(v))
        except (TypeError, ValueError):
            continue
    return 0


def _formula_special_input(kind, input_level):
    """special_*_input 的**第 input_level 条**（1-based 下标）→ 该档特殊投入数。

    2026-11-17 反汇编定案：客户端发的 input_level 是
    FactoryResourceController._currentLevel，取值 1..3，就是
    special_develop_input（"1:3,20:5,50:10"）的 1-based 条目下标，不是资源
    阈值（Data::GetSpecialDevInputValue 按 ',' 切条、按 ':' 切两段写
    devSpInputLevel{level=i+1, +0x14=前段, +0x18=后段}；
    get_currentLevelCostGunCore 用 level-1 索引后取 [+0x18]）。旧实现按
    `input_level >= 阈值` 比较，1/2/3 全部命中第一条，导致 2/3 档不可区分。

    返回该条的第二段（core/契约数）；input_level<=0（普通建造，客户端
    get_currentLevel 返回 0）或表为空时返回 0；超出条数时钳到末条。
    """
    key = {"gun": "special_develop_input",
           "equip": "special_equip_input",
           "fairy": "special_fairy_input"}.get(kind)
    try:
        lv = int(input_level)
    except (TypeError, ValueError):
        return 0
    if lv <= 0:
        return 0
    entries = []
    for part in _game_config_str(key or "").split(","):
        kv = part.strip().split(":")
        if len(kv) != 2:
            continue
        try:
            entries.append(int(kv[1]))
        except ValueError:
            continue
    if not entries:
        return 0
    return entries[min(lv, len(entries)) - 1]


def _formula_special_range(kind):
    """special_*_resource_range "500,5000" → (min,max)；缺省 (0, 10**9)。"""
    key = {"gun": "special_develop_resource_range",
           "equip": "special_equip_resource_range",
           "fairy": "special_fairy_resource_range"}.get(kind)
    # special_develop_resource_range 在 game_config 里没有；人形沿用
    # special_develop_input 的相邻口径：不设下限（(0,∞)），只做日志。
    text = _game_config_str(key or "")
    vals = []
    for x in text.split(","):
        try:
            vals.append(int(x.strip()))
        except ValueError:
            continue
    if len(vals) >= 2:
        return vals[0], vals[1]
    return 0, 10 ** 9


PRESENT_FILE = os.path.join(STC_DIR, "present_info.json")


def present_rows():
    """5180 → [type, arg, num, prize_id, drop_package_id, expire_prize_id]。"""
    rows = _stc_zip_rows("5180")
    if rows:
        return {str(r[0]): r[1:6] + [r[7]] for r in rows}
    # 旧离线环境只有同列的 JSON 投影。
    with _lock:
        mtime = os.path.getmtime(PRESENT_FILE)
        rec = _cache.get("present")
        if not rec or rec[0] != mtime:
            with open(PRESENT_FILE, encoding="utf-8") as f:
                _cache["present"] = (mtime, json.load(f))
        return _cache["present"][1]


def _selection_entries(obj, offers=None):
    """返回 (候选 ID, 所选份数)。字典键中的 -数量 是奖品规格，不能当倍数再乘。"""
    if isinstance(obj, dict):
        entries = obj.items()
    elif isinstance(obj, (list, tuple)):
        return [pair for value in obj for pair in _selection_entries(value, offers)]
    elif isinstance(obj, str):
        entries = [(v, 1) for v in obj.split(",")]
    else:
        entries = [(obj, 1)]
    out = []
    for token, count in entries:
        raw, sep, suffix = str(token).strip().partition("-")
        key = _positive_count(raw)
        if offers is not None:
            if key not in offers or (sep and suffix != offers[key]):
                raise ValueError("invalid selection")
        out.append((key, _positive_count(count)))
    return out


def _selected_package(row, sel, required, *, repeat_single=False):
    """先校验 5079 原列和份数；单选礼盒既支持逐箱指定，也支持每箱同选一项。"""
    if not isinstance(sel, dict) or not sel:
        raise ValueError("missing selection")
    total = 0
    selected = []
    aliases = {"gun_ids": "gun_id", "vehicle_component_ids": "vehicle_component",
               "vehicle_component_id": "vehicle_component", "component_ids": "vehicle_component",
               "vehicle_ids": "vehicle_component"}
    for key, obj in sel.items():
        field = aliases.get(key, key)
        if field == "gift" and not row.get("gift") and row.get("item_ids"):
            field = "item_ids"  # 旧客户端道具自选也用 gift 键
        if field not in ("gun_id", "equip_ids", "sangvis", "skin", "item_ids",
                         "gift", "fairy_ids", "vehicle_component"):
            raise ValueError("unknown selection field")
        offers = {}
        for token in str(row.get(field) or "").replace(";", ",").split(","):
            raw, _, amount = token.partition("-")
            offers[_positive_count(raw)] = amount or "1"
        picks = _selection_entries(obj, offers)
        if not picks:
            raise ValueError("empty selection")
        for key_id, n in picks:
            total += n
            if total > required:
                raise ValueError("too many selections")
            selected.append((field, key_id, offers[key_id], n))
    if total != required and not (repeat_single and total == 1):
        raise ValueError("selection count does not match box count")

    pkg = _package(sangvis="", vehicle_component="")
    for field, key_id, amount, n in selected:
        if repeat_single and total == 1:
            n = required
        if field in ("item_ids", "gift"):
            chunk = "%d-%d" % (key_id, _positive_count(amount) * n)
            pkg[field] = (pkg[field] + "," + chunk).strip(",")
        elif field in ("gun_id", "equip_ids"):
            pkg[field].extend([key_id] * n)
        elif field == "fairy_ids":
            pkg[field].extend(["%d-%s" % (key_id, amount)] * n)
        else:
            sep = ";" if field == "vehicle_component" else ","
            pkg[field] = sep.join(filter(None, [pkg[field]] + [str(key_id)] * n))
    return pkg


PRIZE_POOLS_FILE = os.path.join(STC_DIR, "prize_pools.json")


def skin_id_set():
    """皮肤表（stc skin.json）全量 id 集合，mtime 热加载——自选条目按它
    区分皮肤/道具。"""
    path = os.path.join(STC_DIR, "skin.json")
    with _lock:
        mtime = os.path.getmtime(path)
        rec = _cache.get("skin_ids")
        if not rec or rec[0] != mtime:
            with open(path, encoding="utf-8") as f:
                _cache["skin_ids"] = (mtime,
                                      {r["id"] for r in json.load(f)})
        return _cache["skin_ids"][1]


def _derive_prize_pools(raw):
    """补全 prize_pools.json 未显式登记的 5079 多值选择池盒（Bumdle_* /
    package_choose 等）。

    判定完全取自 present_info.gift_id → prize_all 行：
      · sangvis 列去重 >1 个 id → kind=sangvis（1500154 等 10 箱）
      · vehicle_component 列去重 >1 个 id → kind=vehicle_component（1800011 等）
      · gun_id 列去重 >1 个 id → kind=gun（32 个 rank4/5 人形池盒）
    单值奖包不登记（走普通 _grant_prize 分支）。只在内存里补，不改数据文件。
    """
    pools = dict(raw) if isinstance(raw, dict) else {}
    try:
        pres = present_rows()
        rows = stc("prize_all")
    except (OSError, ValueError, TypeError):
        return pools
    if isinstance(rows, dict):
        rows = rows.get("rows") or []
    pa = {}
    if isinstance(rows, list):
        for r in rows:
            if isinstance(r, dict):
                pa[str(r.get("id"))] = r
    if not isinstance(pres, dict):
        return pools
    for box_id, box in pres.items():
        if box_id in pools:
            continue
        if not isinstance(box, (list, tuple)) or len(box) <= 3:
            continue
        gid = str(box[3] or "")
        prow = pa.get(gid)
        if not isinstance(prow, dict) or not gid.isdigit():
            continue
        sv = [x.strip() for x in str(prow.get("sangvis") or "")
              .replace(";", ",").split(",") if x.strip().isdigit()]
        if len(set(sv)) > 1:
            pools[box_id] = {"kind": "sangvis", "gift_id": int(gid),
                             "pool": ",".join(sv)}
            continue
        vc_ids = _pkg_vehicle_component_ids(
            {"vehicle_component": prow.get("vehicle_component")})
        if len(set(vc_ids)) > 1:
            pools[box_id] = {"kind": "vehicle_component",
                             "gift_id": int(gid),
                             "pool": ",".join(str(x) for x in vc_ids)}
            continue
        gun = [x.strip() for x in str(prow.get("gun_id") or "").split(",")
               if x.strip().isdigit() and int(x.strip()) > 0]
        if len(set(gun)) > 1:
            pools[box_id] = {"kind": "gun", "gift_id": int(gid),
                             "pool": ",".join(gun)}
    return pools


def prize_pools():
    """自选盒 → 池型映射（data/stc/prize_pools.json，mtime 热加载）。

    由 5079 奖池表全列反推 + 实抓印证的列语义生成：col10=人形、col12=道具、
    col14=皮肤、col15=装备、sangvis=融合单位列；漏登记的 sangvis /
    vehicle_component / 多人形池盒由 _derive_prize_pools 从 present+prize_all
    自动补齐。键=礼盒道具 id，值={kind, gift_id, pool}。这里只供离线核查；
    实际发放以 5180 / 5079（随机池另查 5183 / 5182）为准。"""
    with _lock:
        mtime = os.path.getmtime(PRIZE_POOLS_FILE)
        rec = _cache.get("prize_pools_raw")
        if not rec or rec[0] != mtime:
            with open(PRIZE_POOLS_FILE, encoding="utf-8") as f:
                rec = _cache["prize_pools_raw"] = (mtime, json.load(f))
        raw = rec[1]
    return _derive_prize_pools(raw)


def _present_pool(drop_id):
    """5183 明列的 content_ids 保序查 5182 主键。1800008/9 不能按 5182[1] 反查。"""
    drops = {r[0]: r[1] for r in _stc_zip_rows("5183")}
    contents = {r[0]: r for r in _stc_zip_rows("5182")}
    rows = [contents[_positive_count(cid)] for cid in drops[drop_id].split(",")]
    kind = rows[0][2]
    if kind not in (10, 101, 102) or any(r[2] != kind for r in rows):
        raise ValueError("invalid drop type")
    if kind == 101:
        guns = {r[0] for r in _stc_rows("5005")}
    skins = {}
    if kind == 102:
        skins = {r[0]: r[6] for r in _stc_rows("5087") if r[6]}
    pool = []
    for _, _, _, pid in rows:
        row = _prize_all_row(pid)
        if not isinstance(row, dict) or any(k not in row for k in _PKG_KEYS):
            raise ValueError("missing drop prize")
        if kind == 101:
            gid = _positive_count(row["gun_id"])
            if gid not in guns:
                raise ValueError("missing gun")
            pool.append((gid, _package(gun_id=[gid])))
        elif kind == 102:
            gift = str(row["gift"])
            gid = _positive_count(gift.split("-")[0])
            if gift != "%d-1" % gid or gid not in skins:
                raise ValueError("invalid skin gift")
            pool.append((gid, _package(gift=gift)))
        elif row.get("vehicle_component"):
            cid = _positive_count(row["vehicle_component"])
            if not _vehicle_component_5218_row(cid):
                raise ValueError("missing vehicle component")
            pool.append((cid, _package(vehicle_component=str(cid))))
        else:
            pkg = _prize_for_grant(pid)
            if not pkg or not any(pkg[k] for k in (*state.WALLET_KEYS, "core", "item_ids", "gift")):
                raise ValueError("invalid supply prize")
            pool.append((pid, pkg))
    return kind, pool, skins


def _random_present(d, box_id, drop_id, n, sel):
    """APPROX：表中无权重，按候选等权逐箱抽。批内新收集也算已拥有。"""
    kind, pool, skins = _present_pool(drop_id)
    if sel:
        if box_id not in (1500205, 1500226, 1500227) or kind != 102:
            raise ValueError("selection on random box")
        # 这三张券的 present 文案为自选，item 文案为随机。只接受池内的完整选择。
        gift_row = {"gift": ",".join(p["gift"] for _, p in pool)}
        try:
            return _selected_package(gift_row, sel, n)
        except ValueError:
            pass

    preferred = []
    if kind == 101:
        from .factory import _gun_collect_ids
        _, collected = _gun_collect_ids(d)
        preferred = [p for p in pool if str(p[0]) not in collected]
    elif kind == 102:
        owned = d.get("skin_with_user_info") or {}
        held = {int(g["item_id"]) for g in d.get("gift_with_user_info") or []
                if int(g.get("number") or 0) > 0}
        preferred = [p for p in pool if str(skins[p[0]]) not in owned and p[0] not in held]
    pkg = _package()
    components = []
    for _ in range(n):
        choice = random.choice(preferred or pool)
        if preferred:
            preferred.remove(choice)
        part = choice[1]
        if part.get("vehicle_component"):
            components.append(part["vehicle_component"])
        else:
            _merge_package(pkg, part)
    pkg["vehicle_component"] = ";".join(components)
    return pkg


def _present_package(d, box_id, box, n, sel):
    kind, _, multi, pid, drop_id = box[:5]
    if kind in (1, 4):
        row = _prize_all_row(pid)
        if not isinstance(row, dict) or any(k not in row for k in _PKG_KEYS):
            raise ValueError("missing choice pool")
        pkg = _selected_package(row, sel, n * (multi if kind == 4 else 1),
                                repeat_single=kind == 1)
    elif kind == 2:
        pkg = _random_present(d, box_id, drop_id, n, sel)
    elif kind == 3 and not sel:
        row = _prize_all_row(pid)
        if row and row.get("vehicle_component"):
            # 固定组件箱允许单一组件的规格后缀；多组件选择池仍不得整包发放。
            components = _pkg_vehicle_component_ids(row)
            full = _prize_package(pid, require_full=True)
            if not full or not components or _pkg_has_multi_pool(full):
                raise ValueError("invalid fixed component prize")
            pkg = _scale_prize_package(full, n)
            pkg["vehicle_component"] = ";".join(str(cid) for cid in components * n)
        else:
            pkg = _prize_for_grant(pid, n)
        if not pkg:
            raise ValueError("invalid fixed prize")
    else:
        raise ValueError("invalid present")

    for field in ("item_ids", "gift", "coins"):
        amounts = {}
        for i, count in _item_chunks(pkg[field]):
            amounts[i] = amounts.get(i, 0) + count
        pkg[field] = ",".join("%d-%d" % pair for pair in amounts.items())
    if pkg.get("vehicle_component"):
        # _new_component_row 遇非字典会重置旧表，开箱时必须拒单保留存量。
        if not isinstance(d.get("vehicle_component_with_user_info", {}), dict):
            raise ValueError("invalid component inventory")
        if any(not _vehicle_component_5218_row(cid) for cid in pkg["vehicle_component"].split(";")):
            raise ValueError("unknown component")
    return pkg


def _package_asset_rows(d, key):
    rows = d.get(key)
    if isinstance(rows, dict):
        rows = rows.values()
    elif not isinstance(rows, list):
        return ()
    return (r for r in rows if isinstance(r, dict) and 'id' in r)


def _package_instance_ids(d):
    keys = ('gun_with_user_info', 'fairy_with_user_info')
    return {k: {str(r['id']) for r in _package_asset_rows(d, k)} for k in keys}


def _project_package_instances(d, pkg, before):
    """仅将本批新行投影为 506 Package.GetPackage 对象，不改 L1 原行。"""
    def added(key):
        return (r for r in _package_asset_rows(d, key) if str(r['id']) not in before[key])

    if pkg.get('gun_id'):
        gun_fields = ("gun_id", "gun_level", "gun_exp", "number", "skill1",
                      "life", "pow", "hit", "dodge", "rate")
        pkg["guns"] = [
            {"gun_with_user_id": int(r["id"]), **{k: int(r[k]) for k in gun_fields}}
            for r in added('gun_with_user_info')]
    if pkg.get('fairy_ids'):
        pkg["fairys"] = [
            {"fairy_with_user_id": int(r["id"]), "fairy_id": int(r["fairy_id"]),
             "passive_skill": int(r["passive_skill"] or 0), "fairy_exp": int(r["fairy_exp"]),
             "quality_exp": int(r["quality_exp"])}
            for r in added('fairy_with_user_info')]

    # 其余三类逐行进构造函数。装备的 gun_with_user_id 是穿戴者，实例键仍是 id。
    if pkg.get("equips"):
        equip_fields = ("id", "equip_id", "gun_with_user_id", "pow", "hit", "dodge", "speed",
                        "rate", "critical_percent", "critical_harm_rate", "armor_piercing",
                        "armor", "shield", "damage_amplify", "damage_reduction", "night_view_percent",
                        "bullet_number_up", "equip_level", "equip_exp", "adjust_count")
        pkg["equips"] = [
            {**{k: int(r[k]) for k in equip_fields}, "is_locked": bool(int(r["is_locked"]))}
            for r in pkg["equips"]]


def _grant_present(d, pkg):
    before = _package_instance_ids(d)
    _grant_prize_assets(d, pkg)
    _project_package_instances(d, pkg, before)
    if pkg.get("sangvis_list"):
        unit_fields = ("id", "sangvis_id", "sangvis_exp", "sangvis_advance",
                       "sangvis_resolution", "sangvis_shape_n", "can_click", "favor", "life",
                       "soul_bond_time", "skin", "sign", "special_effect")
        flags = ("soul_bond", "is_locked", "is_collect", "sangvis_is_special")
        skills = ("skill1", "skill2", "skill3", "skill_advance")
        units = []
        for r in pkg["sangvis_list"]:
            unit = {k: int(r[k]) for k in unit_fields}
            # SangvisGun 对 user_id 先 Contains 再 get_Int，非数值或超出 Int32 就省略。
            if r["user_id"].isdecimal() and int(r["user_id"]) <= 0x7fffffff:
                unit["user_id"] = int(r["user_id"])
            unit.update({k: bool(int(r[k])) for k in flags})
            unit.update({k: r[k] for k in skills})
            units.append(unit)
        pkg["sangvis_list"] = units
    if pkg.get("vehicle_component"):
        from .activity import _new_component_row
        pkg["vehicle_component_list"] = []
        for cid in pkg["vehicle_component"].split(";"):
            row = _new_component_row(d, int(cid))
            component = _vehicle_component_resp(row)
            component["skill"] = row["skill"]  # 506 构造函数 get_String 后按逗号拆分。
            pkg["vehicle_component_list"].append(component)


@handler("Giftbox/open")
def giftbox_open(uid, req):
    """根 Package 直接回本批资产。正常打开省略 is_due 和顶层 gun_with_user_id。"""
    try:
        box_id = _positive_count(req.get("gift_box_id"))
        n = _positive_count(req.get("open_num", 1))
        box = present_rows().get(str(box_id))
    except (IndexError, OSError, TypeError, ValueError):
        return {"status": 0}
    if not box:
        return {"status": 0}
    sel = req.get("select_list")

    class RejectPresent(Exception):
        pass

    def apply(d):
        # mutate 对正常返回（含 None）一律保存。池外、缺自选和余额不足均不扣箱。
        if _item_num(d, box_id) < n:
            raise RejectPresent
        try:
            pkg = _present_package(d, box_id, box, n, sel)
            _normalize_package_inventory(d, pkg)
        except (IndexError, KeyError, TypeError, ValueError) as exc:
            raise RejectPresent from exc

        state.add_item(d, box_id, -n)
        _grant_present(d, pkg)
        reply = {"id": box_id, "icon": "", "name": "", "content": "", "bp": 0,
                 "gem_pay": 0, "commander_uniform_id": 0, "furniture_id": 0,
                 "sangvis": "", "vehicle_component": ""}
        reply.update(pkg)
        return reply

    try:
        return state.mutate(apply, "Giftbox/open id=%s num=%d" % (box_id, n))
    except RejectPresent:
        return {"status": 0}


@handler("Giftbox/checkOverTime")
def giftbox_check_over_time(uid, req):
    """礼盒过期检查（实抓请求 {}，8 次）。

    语义是「有没有到期该回收的」：没有样本 → 回空对象（= 无过期），另铺
    多别名的空数组键给按数组读的调用点。"""
    return {"over_time_list": [], "list": [], "prize_list": [], "items": []}
