"""shop.py：商城/商店/养成设施域——原文搬运自 server/handlers.py 的分节「部门悬赏领取/商城/商城购买/拆解·内核商店/芯片（S8）/后勤（写）/5068 公式池/建筑升级（S9）/组件强化（含 Gun memoir 子段）」；_item_chunks/_ensure_plain_ack/_stc_rows 定义上提 .common，跨域符号一律从 .common 取用。"""
import json
import math
import os
import random
import re
import struct
import time

import state
import mall_admin_store as mall_store
from .common import _rb_tick, _fi_int, _bj_day_start
from .common import (_change_locks, _commit_action, _NoAction, _develop_number,
                     _develop_reject, _instance_key)

from .common import l1, stc, handler, ui, _cache, _lock, _item_chunks, _ensure_plain_ack, _stc_rows, _stc_zip_rows, _package, _grant_package, _prize_package, _merge_package, _game_config_str, _game_config_int, _quest_tick, BP_REWARD_FILE, BP_UNLOCK_ITEM, MAX_COST_FILE, PRODUCTS_FILE, STC_DIR
from .common import (
    _PKG_KEYS, MALL_SAMPLE_FILE, MALL_KEEP_TOKEN_FILE, MALL_AB_FILE,
    MALL_GEM_TARGET_CLS, PRIZE_FILE, _prize_for_grant, _grant_prize_assets,
    _int_csv, _uniform_ids,
    _item_num, _prize_all_row,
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
    """5114 已由 _stc_zip_rows 按列命名。坏行或重号不能静默缩减应发集合。"""
    out = {}
    for row in _stc_zip_rows(ORG_BOUNTY_TABLE_ID):
        if not isinstance(row, dict) or any(
                type(row.get(k)) is not int or row[k] <= 0
                for k in ("id", "org_id", "reward", "quantity", "organization_level")):
            return {}
        if row["id"] in out:
            return {}
        out[row["id"]] = row
    return out


def _org_bounty_claimed(d):
    """只回 get_time != 0 的行——客户端把「出现过的行」一律当已领取。

    2026-11-11 反汇编实证：GameData::ReadUserInfo（VA 0x210c6d4）在
    0x211cc4c 无条件 List<int>.Add(listOrgRewardReceived, org_bounty_id)，
    RequestFetterBaseInfo::SuccessJsonHandleData（VA 0x2b1cdac）同样；
    两处都**不读 get_time**（整个 .so 元数据里没有代码引用该键）。
    OrganizationSkillsRewardController::InitRewardList（0x2770380）逐行
    listOrgRewardReceived.Contains(5114.id) 决定 received。下发全部预置行
    会把未领等级也判成已领；只下发已领行才会出现「领取」按钮。
    仅过滤查询结果，L1 中的未领行仍然保留。
    """
    return [r for r in (d.get("org_bounty_with_user") or [])
            if isinstance(r, dict) and str(r.get("get_time") or "0") != "0"]


def _org_request_int(req, *keys):
    """506 请求只收非负整数，别名不能掩盖坏值或互相冲突。"""
    if not isinstance(req, dict):
        return None
    values = [req[k] for k in keys if k in req]
    if not values or any(type(v) is not int or not 0 <= v <= 2147483647 for v in values):
        return None
    return values[0] if len(set(values)) == 1 else None


def _org_department_level(d, org_id):
    """存档兼容十进制字符串。部门缺失、等级损坏或记录互相矛盾时拒领。"""
    rows = d.get("org_department_info")
    if not isinstance(rows, list):
        return 0
    levels = {_fetter_id(r.get("level")) for r in rows
              if isinstance(r, dict) and _fetter_id(r.get("department_id")) == org_id}
    return levels.pop() if len(levels) == 1 else 0


def _org_bounty_plan(d, dept_id, level, candidates):
    """锁内按 ID 汇总历史。空列表可以补行，整块历史缺失时不能推定从未领过。"""
    cur = _org_department_level(d, dept_id)
    if cur <= 0 or level > cur:
        return []
    # 5184 原始列为 id / department_id / level / exp / ...
    levels = {r[2] for r in _stc_zip_rows(5184) if len(r) >= 3 and r[1] == dept_id
              and type(r[2]) is int and r[2] > 0}
    if cur not in levels or (level and level not in levels):
        return []
    history = d.get("org_bounty_with_user")
    if not isinstance(history, list):
        return []
    claimed, pending = set(), {}
    for row in history:
        if not isinstance(row, dict):
            return []
        bid = _fetter_id(row.get("org_bounty_id"))
        if not bid:
            return []
        stamp = row.get("get_time")
        if stamp == "0" or (type(stamp) is int and stamp == 0):
            pending.setdefault(bid, row)
        elif _instance_key(stamp):
            claimed.add(bid)
        else:
            return []

    plan = []
    for info in sorted(candidates, key=lambda r: (r["organization_level"], r["id"])):
        bid, tier = info["id"], info["organization_level"]
        if bid in claimed or tier > cur or (level and tier != level):
            continue
        if tier not in levels:
            return []
        # 单份走 require_full=True 和非空/数量校验。5114 倍率只放大可叠加项。
        pkg = _prize_for_grant(info["reward"])
        if not pkg:
            return []
        pkg = _scale_package(pkg, min(info["quantity"], ORG_BOUNTY_MAX_QTY))
        plan.append((bid, pending.get(bid), pkg))
    return plan


def _claim_org_bounties(uid, dept_id, level, candidates, *, single=False):
    plan = []

    def validate(d):
        plan.extend(_org_bounty_plan(d, dept_id, level, candidates))
        return bool(plan)

    def apply(d):
        stamp = str(state.now())
        if not _instance_key(stamp):  # 零时间会在下一次请求中再次判为未领
            raise ValueError("invalid org bounty timestamp")
        if single:
            pkg = plan[0][2]
        else:
            pkg = _package()
            for _, _, part in plan:
                _merge_package(pkg, part)
        _grant_package(d, pkg)
        for bid, row, _ in plan:
            if row is None:
                row = {"user_id": str(uid), "org_bounty_id": str(bid)}
                d["org_bounty_with_user"].append(row)
            row["get_time"] = stamp
        if single:
            pkg["id"] = plan[0][0]
            if not pkg["chip"]:
                pkg["chip"] = ""  # 旧单 ID 沿用 5079 空串，批领的顶层 chip 仍为数组
            return {"status": 1, "prize": pkg, "id": pkg["id"],
                    "fetter": d.get("fetter_with_user", []),
                    "org_bounty_with_user": _org_bounty_claimed(d),
                    "org_department_info": d["org_department_info"]}
        return {**_empty_package(), **pkg, "status": 0,
                "get_org_bounty_ids": [bid for bid, _, _ in plan]}

    route = "Fetter/receiveOrgBounty" if single else "Fetter/receiveAllOrgBounty"
    try:
        _, result = state.mutate_if(validate, apply, "%s dept=%d level=%d" % (route, dept_id, level))
        return result
    except (OSError, ValueError, TypeError, OverflowError) as exc:
        # save 的原子替换未成功时，不能把草稿中的奖包返回给客户端。
        print(route, "结算失败", type(exc).__name__)
        return None


@handler("Fetter/receiveOrgBounty")
def fetter_receive_org_bounty(uid, req):
    """旧协议按 5114 ID 单领，成功 status=1，prize.id 为该 ID。"""
    bid = _org_request_int(req, "org_bounty_id", "bounty_id", "id")
    info = _org_bounty_table().get(bid) if bid else None
    if not info:
        return {"status": 0}
    return _claim_org_bounties(uid, info["org_id"], info["organization_level"],
                               [info], single=True) or {"status": 0}


class _OrgBountyRefusal(dict):
    """网关 after_request 用 get("result") 判断拒单，单看 status=1 会写成就。
    只向进程内钩子提供拒绝信号，506 的 JSON 仍严格只有 status 和 ID 空数组。
    """
    def get(self, key, default=None):
        return False if key == "result" else super().get(key, default)


@handler("Fetter/receiveAllOrgBounty")
def fetter_receive_all_org_bounty(uid, req):
    """506 级别奖励：正数只领指定档，0 一键领本部门所有已达档。"""
    dept_id = _org_request_int(req, "department_id", "id")
    level = _org_request_int(req, "level", "lev")
    denied = _OrgBountyRefusal(status=1, get_org_bounty_ids=[])
    if not dept_id or level is None:
        return denied
    candidates = [r for r in _org_bounty_table().values() if r["org_id"] == dept_id]
    if not candidates:
        return denied
    return _claim_org_bounties(uid, dept_id, level, candidates) or denied


# 506 Data.FetterTaskAwardState：只有 win 比对悬赏行的 value。
# 其余条件可在没有用户悬赏行时达成，不能信任请求中的进度或积分。
def _fetter_id(value):
    if type(value) is int and value > 0:
        return value
    if isinstance(value, str) and re.fullmatch(r"[0-9]{1,10}", value):
        return int(value)
    return 0


def _fetter_groups():
    # 5110: id / name / actor / code / 五对 (累计点数, p:5079 奖品号)
    groups = {}
    for row in _stc_zip_rows(5110):
        if len(row) != 14:
            continue
        tiers = []
        for points, reward in zip(row[4::2], row[5::2]):
            if points <= 0 or not re.fullmatch(r"p:[0-9]+", reward):
                break
            tiers.append((points, int(reward[2:])))
        if len(tiers) == 5:
            groups[row[0]] = tiers
    return groups


def _fetter_collected(d):
    from .factory import _gun_collect_ids
    # 图鉴保留已退役人形。506 GetGunOrgAndModId 把本体与心智升级视作同一角色。
    _, ids = _gun_collect_ids(d)
    ids.update(str(r.get("gun_id")) for r in _rows_of(d, "gun_with_user_info"))
    return {n - 20000 if n > 20000 else n for n in map(_fetter_id, ids) if n}


def _fetter_earned(d, kind, condition, row, collected):
    from .battle_settle import _gun_battle_level
    actor, _, threshold = condition.partition(";")
    need = _fetter_id(threshold)
    if kind == "win":
        return need > 0 and _fetter_id(row.get("value")) >= need
    gun_id = _fetter_id(actor[2:]) if actor.startswith("g:") else 0
    if not gun_id:
        return False
    if kind == "collect":
        return gun_id in collected
    if kind == "collect_skin":
        skins = d.get("skin_with_user_info")
        return ((isinstance(skins, dict) and str(gun_id) in skins)
                or any(_fetter_id(r.get("skin_id")) == gun_id
                       for r in _rows_of(d, "skin_with_user_info")))
    for gun in _rows_of(d, "gun_with_user_info"):
        if _fetter_id(gun.get("gun_id")) not in (gun_id, gun_id + 20000):
            continue
        if kind == "upgrade_lv" and need and _gun_battle_level(gun) >= need:
            return True
        if kind == "upgrade_love" and need and _fetter_id(gun.get("favor")) >= need * 10000:
            return True
        if kind == "marry" and str(gun.get("soul_bond")) == "1":
            return True
    return False


@handler("Fetter/receiveBounty")
def fetter_receive_bounty(uid, req):
    """506 发送数组，CheckONE 只认明文 []。同批只结算达成且未领的不同项。"""
    if not isinstance(req, dict):
        return []
    if "fetter_bounty_ids" in req:
        raw = req["fetter_bounty_ids"]
        if not isinstance(raw, list):
            return []
    else:
        raw = [next((req[k] for k in ("fetter_bounty_id", "bounty_id", "id")
                     if req.get(k) not in (None, "", 0, "0")), None)]
    ids = set(map(_fetter_id, raw)) - {0}
    if not ids:
        return []
    groups = _fetter_groups()
    tasks = [r for r in _stc_zip_rows(5112)
             if len(r) == 7 and r[0] in ids and r[1] in groups and r[4] > 0]
    if not tasks:
        return []
    with state._lock:
        d = state.load()
        claims = d.setdefault("fetter_bounty_with_user", [])
        totals = d.setdefault("fetter_with_user", [])
        if (not isinstance(claims, list) or not isinstance(totals, list)
                or any(not isinstance(r, dict) for r in claims + totals)):
            return []
        owner = str(state.ui(d)["id"])
        collected = _fetter_collected(d)
        by_id = {_fetter_id(r.get("fetter_bounty_id")): r for r in claims}
        by_group = {_fetter_id(r.get("fetter_id")): r for r in totals}
        next_id = max((_fetter_id(r.get("id")) for r in claims), default=0)
        next_group = max((_fetter_id(r.get("id")) for r in totals), default=0)
        count = 0
        for bid, gid, kind, condition, points, _, _ in tasks:
            row = by_id.get(bid)
            if row is not None and str(row.get("is_received")) != "0":
                continue
            if not _fetter_earned(d, kind, condition, row or {}, collected):
                continue
            if row is None:
                next_id += 1
                row = {"id": str(next_id), "fetter_bounty_id": str(bid), "value": "0"}
                row["user_id"] = owner
                claims.append(row)
                by_id[bid] = row
            row["is_received"] = "1"
            if gid not in by_group:
                next_group += 1
                total = {"id": str(next_group), "fetter_id": str(gid), "milestone": "0",
                         "milestone_reward": ",".join("0" for _ in groups[gid])}
                total["user_id"] = owner
                totals.append(total)
                by_group[gid] = total
            total = by_group[gid]
            total["milestone"] = str(int(total["milestone"]) + points)
            count += 1
        if count:
            state.save(d, "Fetter/receiveBounty count=%d" % count)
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
    if os.path.exists(MALL_KEEP_TOKEN_FILE):
        return {"default": "keep"}
    try:
        with open(MALL_AB_FILE, encoding="utf-8") as f:
            return json.load(f)
    except OSError:
        return {}


_MALL_POLICY_UNSET = object()  # 区分单件调用省略策略和配置文件中的非法 null。


def _gem_convert(r, ab_policy=_MALL_POLICY_UNSET):
    """把「活动」页的代币价商品改写成钻石价并搬进「礼包 → 七日礼包」。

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
    礼包→七日礼包（3001，本身就是钻石价页、顶栏无货币条），商品照常显示、照常售卖。

    诊断开关：data/_mall_keep_token 存在时不转换（A/B 对照用）；
    data/_mall_ab.json 可按 classification 分臂（见 _mall_ab_policy）。
    """
    if ab_policy is _MALL_POLICY_UNSET:
        ab_policy = _mall_ab_policy()
    policy = ab_policy.get(str(r.get("classification_id")), ab_policy.get("default", "gem"))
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


def _mall_access(d):
    """506 FunctionControl。前置关卡已开放即可，铜章按 mission.medal1 逐关计。"""
    missions = {str(x["mission_id"]): x for x in d.get("mission_with_user_info") or []
                if isinstance(x, dict) and x.get("mission_id")
                and _fi_int(x.get("is_open", 1)) == 1 and not _fi_int(x.get("is_close"))}
    medals = sum(_fi_int(x.get("medal1")) > 0 for x in missions.values())
    level = _fi_int(d.get("user_info", {}).get("level"))
    unlocked = set()
    if mall_store.extension():
        for f in stc("function_control_info"):
            pre = str(f.get("pre_mission") or "0")
            if (str(f.get("turn_on")) == "1" and level >= _fi_int(f.get("need_level"))
                    and medals >= _fi_int(f.get("need_copper_medal"))
                    and (pre == "0" or pre in missions)):
                unlocked.add(f["function_name"])
    owned = {("skin", str(k)) for k in d.get("skin_with_user_info") or {}}
    owned.update(("item", str(x.get("item_id"))) for x in d.get("item_with_user_info") or []
                 if _fi_int(x.get("number")) > 0)
    owned.update(("commander_uniform", str(x.get("commander_uniform_id")))
                 for x in d.get("commander_uniform_info") or [])
    return unlocked, owned


def _mall_open(row, access):
    return all(k in access[0] for k in mall_store.policy(row).get("features", ()))


def _shelf():
    return mall_store.active_rows(stc("mall_info"))


def _event_offer(row, selected):
    # 活动保留自己的货币、上下架和原始编号，只共享手动限次。
    chosen = mall_store.extension().get("aliases", {}).get(str(row["id"]), str(row["id"]))
    return mall_store.limit_row(row, selected.get(chosen, {}).get("_mall_limit"))


def _mall_quota(d, good, now, access=None):
    """同一商品切换活动币和钻石时共享次数，按 506 的日限或总限显示剩余量。"""
    mid = str(good["id"])
    if mid in _MONTHCARD_TYPE_BY_ID:
        return 1, 0, 0  # 每次只购一份，续费从有效期末顺延。
    daily = int(good.get("daily_quota") or 0)
    quota = int(good.get("quota") or 0)
    if mall_store.fixed_reason(good):
        _, owned = access if access is not None else _mall_access(d)
        if any((k, str(v)) in owned for k, v in mall_store.policy(good).get("once", ())):
            return 0, 0, 1
        cap, period = 1, 0
    elif daily or quota == 1:
        cap, period = daily or 1, _bj_day_start(now)
    elif 2000 < quota < 3000:
        cap, period = quota - 2000, 0
    else:
        return -1, 0, 0
    ext = mall_store.extension()
    key = ext.get("aliases", {}).get(mid, mid)
    history = d.get("_mall_purchases", {})
    bought = 0
    for k in ext.get("groups", {}).get(key, (mid,)):
        record = history.get(k, {})
        if period == 0:
            bought += record.get("total", record.get("count", 0))
        elif record.get("day", record.get("period")) == period:
            bought += record.get("today", record.get("count", 0))
    # 旧版「1 钻换 60 钻」也记在 98001。保留原账，默认一次的离线首充仍应可见。
    if (mid == "98001" and quota == 2001 and not daily and not good.get("_mall_limit")
            and bought and "_gf_first_recharge" not in d
            and _zero_spend(d.get("user_record", {}))):
        return 1, period, bought
    return max(0, cap - bought), period, bought


def _zero_spend(record):
    return isinstance(record, dict) and re.fullmatch(r"0+(?:[.]0+)?", str(record.get("spend_point", 0)))


def _mall_transaction(good, num, apply, note, *, check_order=None):
    """在同一把存档锁内核限、扣费、发货并记次数。拒单抛出以丢弃整个草稿。"""
    class Rejected(Exception):
        pass

    def purchase(d):
        mid = str(good["id"])
        access = _mall_access(d)
        if (not _mall_open(good, access) or str(good["type"]) == "9"
                or (mid.isdigit() and int(mid) >= 1000000 and not mall_store.policy(good))):
            raise Rejected
        if check_order is not None:
            check_order(d)
        now = state.now()
        rest, period, _ = _mall_quota(d, good, now, access)
        if num <= 0 or num > 9999 or (rest >= 0 and num > rest):
            raise Rejected
        if str(good["type"]) == "66":
            ids = _uniform_ids(good.get("prize_id"))
            owned = {str(r.get("commander_uniform_id")) for r in d.get("commander_uniform_info") or []}
            if num != 1 or not ids or any(str(i) in owned for i in ids):
                raise Rejected
        result = apply(d)
        if not result or (isinstance(result, list) and any("prize_missing" in row for row in result)):
            raise Rejected
        if rest >= 0 and mid not in _MONTHCARD_TYPE_BY_ID:
            history = d.setdefault("_mall_purchases", {})
            prev = history.get(mid, {})
            day = _bj_day_start(now)
            today = prev.get("today", prev.get("count", 0)) if prev.get("day", prev.get("period")) == day else 0
            total = prev.get("total", prev.get("count", 0)) + num
            history[mid] = {"period": period, "count": today + num if period else total,
                            "day": day, "today": today + num, "total": total}
        return result

    try:
        return state.mutate(purchase, note)
    except Rejected:
        return None


@handler("Mall/staticTables")
def mall_static_tables(uid, req):
    """商城静态表。样本 schema（gfport 0135 响应，2.15MB）。

    mall_list 逐行来自静态表 mall_info，补到期时间与余量，不限购为 -1；
    max_limit / monthlycard 取玩家 L1；max_cost_list 读 content/mall（见下）。

    **type=9 的行必须丢掉**：客户端 RequestMallListHandler 会把它们建成
    MallGood，但随后 MallController.CreateGood 必炸 NullReferenceException
    （2026-10-08 二分实证：sample 3651 行 + 我方 311 行 type=9 → 必炸；
    去掉 type=9 即恢复）。官方服务端同样一行 type=9 都不下发。CreateGood 一炸，
    紧随其后的 LoadNpc() 就不会执行 → 商店里格林娜整只消失、货架也只剩零星几个。

    活动页代币价统一改钻石价，见 _gem_convert。
    """
    settle_monthly_cards_now()
    data, now = state.load(), state.now()
    u = state.ui(data)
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
    access = _mall_access(data)
    selected = {str(r["id"]): r for r in _shelf()}
    ev_end_ts = now + 30 * 86400
    visible = [(r, False) for mid, r in selected.items() if mid not in ev_shop_ids]
    visible.extend((r, True) for r in ev_shop_rows)
    ab_policy = _MALL_POLICY_UNSET
    for row, event in visible:
        mid = str(row["id"])
        if str(row.get("type")) == "9" or not _mall_open(row, access):
            continue
        if event:
            r = _event_offer(row, selected)
        else:
            if ab_policy is _MALL_POLICY_UNSET:
                ab_policy = _mall_ab_policy()
            r = _gem_convert(mall_store.limit_row(row, row.get("_mall_limit")), ab_policy)
        r.pop("_mall_saved", None)
        if mid == "98001":
            # 506 MallGood.pointPrice。仅本地 6 元档用于识别配套服务端，不改 SDK 商品。
            r["pointprice"] = "6"
        if mid in _MONTHCARD_TYPE_BY_ID:
            r["month_card_type"] = _MONTHCARD_TYPE_BY_ID[mid]
        r["end_time"] = ev_end_ts if event else -1
        r["rest_num"] = _mall_quota(data, r, now, access)[0]
        r.pop("_mall_limit", None)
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
        "battlepass_pt_item": _bp_pt_view(data),
        "mall_score": {},
        "monthlycard1_end_time": u.get("monthlycard1_end_time", "0"),
        "monthlycard2_end_time": u.get("monthlycard2_end_time", "0"),
        "monthlycard3_end_time": u.get("monthlycard3_end_time", "0"),
        "gem_mall_ids": data.get("user_record", {}).get("gem_mall_ids", ""),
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
_MONTHCARD_IDS = {key: name[-1] for key, name in _MONTHCARD_TYPE_BY_ID.items()}
_MONTHCARD_DAYS = 30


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
    with state.account_write(), state._lock:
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
            if (amount := _mc_int(pending, k)) > 0}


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


def _grant_good(d, good, num, *, reply=None):
    """同一份 Package 负责入账和回显。缺表、选择池和空奖均由外层放弃整笔草稿。"""
    pid = str(good.get("prize_id") or "0")
    # 含人形时保持 506 的逐份实例关联，避免把同一实例显示在所有奖包。
    if num > 1 and (mall_store.policy(good).get("gun") or
                    (pid != "0" and (_prize_all_row(pid) or {}).get("gun_id") not in (0, "0", None, ""))):
        prizes = []
        for _ in range(num):
            part = {}
            got = _grant_good(d, good, 1, reply=part)
            if "prize" not in part:
                return got
            prizes.extend(part["prize"])
        if reply is not None:
            reply["prize"] = prizes
        return [{"package": pid, "num": num}]
    pkg = _prize_for_grant(pid, num) if pid != "0" else _package()
    if not pkg:
        return [{"prize_missing": pid}]
    direct = {}
    for key in (*state.WALLET_KEYS, "gem", "bp_pay", "core", "gem_pay"):
        raw = str(good.get(key) or 0)
        if not re.fullmatch(r"[0-9]{1,10}", raw) or int(raw) * num > 2147483647:
            return [{"prize_missing": pid}]
        direct[key] = int(raw) * num
    for key in ("gift", "item_ids"):
        raw = str(good.get(key) or "")
        if not raw or raw == "0":
            continue
        pairs = _item_chunks(raw)
        if (len(pairs) != len(raw.replace("|", ",").split(","))
                or any(i <= 0 or n <= 0 or n * num > 2147483647 for i, n in pairs)):
            return [{"prize_missing": pid}]
        direct[key] = ",".join("%d-%d" % (i, n * num) for i, n in pairs)
    if int(good.get("skin") or 0):
        direct["skin"] = str(good["skin"])
    gun = mall_store.policy(good).get("gun")
    if gun:
        pkg["gun_id"] = [int(gun)] * num + pkg["gun_id"]
    _merge_package(pkg, direct)
    if pkg["gun_id"]:
        from .factory import _gun_5005
        if not all(_gun_5005(gid) for gid in pkg["gun_id"]):
            return [{"prize_missing": pid}]
        state.rows_list(d, "gun_with_user_info")
    mc = _MONTHCARD_IDS.get(str(good.get("id")))
    if any(pkg.values()):
        # 5079 已通过 _prize_for_grant，另加的直售人形是确定奖励。
        _grant_present(d, pkg, selected=True)
    elif not mc:
        return [{"prize_missing": pid}]
    if mc:
        now = int(state.now())
        key = "monthlycard%s_end_time" % mc
        u = state.ui(d)
        u[key] = str(max(now, _mc_int(u, key)) + _MONTHCARD_DAYS * 86400)
        for benefit in settle_monthly_cards(d, now):
            if "gem" in benefit:
                pkg["gem"] += benefit["gem"]
        if mc == "2":
            _merge_package(pkg, _take_monthly_card2_delivery(d))
    if reply is not None:
        reply["prize"] = [pkg]
    return [{"package": pid, "num": num}]


def _positive_count(value):
    if not re.fullmatch(r"[1-9][0-9]{0,9}", str(value)) or int(value) > 2147483647:
        raise ValueError("positive integer required")
    return int(value)


def _offline_recharge(uid, req):
    """506 军需页 98001。预期消费点随确认发送，服务端只按已落盘的单调余额结算。"""
    from decimal import Decimal, InvalidOperation
    from .factory import _gun_5005
    from .common import _package_gun

    rejected = {"status": 0}
    if (set(req) != {"mall_id", "num", "spend_before"}
            or type(req["mall_id"]) is not int or req["mall_id"] != 98001
            or type(req["num"]) is not int or req["num"] != 1
            or type(req["spend_before"]) not in (int, float)
            or not 0 <= req["spend_before"] <= 2147483641):
        return rejected
    expected = Decimal(str(req["spend_before"]))

    def check_order(d):
        info = d.get("user_info") or {}
        if not uid or not info.get("id") or str(info["id"]) != str(uid):
            raise _NoAction(rejected)
        rec = d.setdefault("user_record", {})
        if not isinstance(rec, dict):
            raise _NoAction(rejected)
        current = Decimal(str(rec.get("spend_point", 0)))
        if not current.is_finite() or not 0 <= current <= 2147483647:
            raise _NoAction(rejected)
        if "_gf_first_recharge" in d:
            receipt = d["_gf_first_recharge"]
            if not isinstance(receipt, dict) or current <= 0 or str(rec["spend_point"]) != receipt.get("after"):
                raise _NoAction(rejected)
            if Decimal(receipt["before"]) == expected:
                # 回包丢失后即使已售罄也能查回上一单。仅返回已有实例，不再产生奖包增量。
                reply = dict(status=1, replay=1, first=0, gem=int(info["gem"]), spend_point=receipt["after"])
                if receipt.get("fal"):
                    gun = next((r for r in d.get("gun_with_user_info", [])
                                if str(r["id"]) == receipt["fal"] and str(r["gun_id"]) == "106"), None)
                    if gun:
                        reply["sync"] = {"guns": [_package_gun(gun)]}
                raise _NoAction(reply)
        if current != expected:
            raise _NoAction(rejected)

    def apply(d):
        info = state.ui(d)
        if not re.fullmatch(r"[0-9]{1,10}", str(info.get("gem", 0))):
            return None
        balance = int(info.get("gem", 0))
        if not 0 <= balance <= 2147483587:
            return None
        after = format((expected + 6).normalize(), "f")
        receipt = {"before": str(expected), "after": after}
        reply = dict(status=1, replay=0, first=int(expected == 0), gem=balance + 60, spend_point=after)
        if expected == 0:
            # 只接完整 5079。核对所有发奖列，防止残表或错包把首次资格永久吃掉。
            pkg = _prize_for_grant(99999)
            if (pkg != _package(mp=1000, ammo=1000, mre=1000, part=1000, gun_id=[106],
                                item_ids="1-10,3-10", gem_pay=0, sangvis="")
                    or not _gun_5005(106)):
                return None
            state.sync_wallet(d)
            _grant_present(d, pkg, selected=True)
            receipt["fal"] = str(pkg["guns"][0]["gun_with_user_id"])
            reply["prize"] = [pkg]
        state.add_res(d, gem=60)
        d["user_record"]["spend_point"] = after
        d["_gf_first_recharge"] = receipt
        return reply

    try:
        good = next((r for r in _shelf() if str(r["id"]) == "98001"), None)
        if (not good or str(good.get("type")) != "8" or str(good.get("classification_id")) != "2000"
                or str(good.get("gem")) != "60" or str(good.get("prize_id")) != "0"
                or str(good.get("pay_type")) != "0"):
            return rejected
        return _mall_transaction(good, 1, apply, "Mall/gemToGiftbag offline 98001",
                                 check_order=check_order) or rejected
    except _NoAction as skipped:
        return skipped.args[0]
    except (OSError, ValueError, InvalidOperation, OverflowError, KeyError, TypeError, IndexError) as exc:
        print("offline 98001 failed:", type(exc).__name__)
        return rejected


@handler("Mall/gemToGiftbag")
def mall_gem_to_giftbag(uid, req):
    """钻石购买商品（客户端 MallGoodController.BuyGiftbag → Mall/gemToGiftbag）。

    请求 {"mall_id": N, "num": M}（2026-10-08 实机实抓）。
    status==1 时客户端按商品的 Package 本地发奖，再扣钻石或代币。
    含人形时给出逐件的 prize 对象。不能填 [prize_id]，否则在扣款前抛错。

    num>1 的批量折扣（GetBatchGemPrice）未复刻：本服商品 discount=1.00，
    num=1 时与客户端算法同值。
    """
    if not isinstance(req, dict):
        return {"status": 0}
    mid = str(req.get("mall_id") or "")
    if mid == "98001" or "spend_before" in req:
        return _offline_recharge(uid, req)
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
            good = _event_offer(ev_good, {str(r["id"]): r for r in _shelf()})
            is_event_token_good = True
    except Exception as exc:
        print("Mall/gemToGiftbag event lookup failed:", type(exc).__name__)
        return {"status": 0}
    if ev_good is None:
        for row in _shelf():
            if str(row.get("id")) == mid:
                good = _gem_convert(dict(row))
                break
    if good is None:
        return {"status": 0}

    ip = str(good.get("itemprice") or "").strip()
    if is_event_token_good and str(good.get("pay_type")) == "1" and "-" in ip:
        c_head, c_tail = ip.split("-", 1)
        try:
            cost_item_id = int(c_head)
            cost_total = int(c_tail) * num
        except ValueError:
            return {"status": 0}

        label = "Mall/gemToGiftbag token id=%s" % mid
        cost = "item=%d-%d" % (cost_item_id, cost_total)
    else:
        cost_item_id = None
        cost_total = int(good.get("gemprice") or 0) * num
        label = "Mall/gemToGiftbag id=%s" % mid
        cost = "price=%d" % cost_total

    reply = {"status": 1}

    def apply(d):
        # mutate 正常返回即保存，余额不足须在锁内中止。
        if cost_item_id is not None:
            if cost_total > 0:
                if _item_num(d, cost_item_id) < cost_total:
                    return None
                state.add_item(d, cost_item_id, -cost_total)
        else:
            if int(state.ui(d).get("gem") or 0) < cost_total:
                return None
            if cost_total:
                state.add_res(d, gem=-cost_total)

        got = _grant_good(d, good, num, reply=reply)
        if any("prize_missing" in entry for entry in got) or (not got and str(good.get("prize_id") or 0) == "0"):
            return None
        return got

    got = _mall_transaction(good, num, apply, "%s num=%d %s" % (label, num, cost))
    if got is None:
        return {"status": 0}
    state.log_note("%s -> %s" % (label, json.dumps(got, ensure_ascii=False)))
    return reply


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
    10606 += 5×num）。state.add_item 同步协议积分，商城只记录本次增量。

    普通道具仍只回 {"status":1}。含人形时与礼包共用逐件原生投影。
    """
    if not isinstance(req, dict):
        return {"status": 0}
    mid = str(req.get("mall_id") or "")
    if mid == "98001" or "spend_before" in req:
        return {"status": 0}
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
            good = _event_offer(ev_good, {str(r["id"]): r for r in _shelf()})
            is_event_token_good = True
    except Exception as exc:
        print("Mall/gemToItem event lookup failed:", type(exc).__name__)
        return {"status": 0}
    if ev_good is None:
        for row in _shelf():
            if str(row.get("id")) == mid:
                good = _gem_convert(dict(row))
                break
    if good is None:
        return {"status": 0}

    reply = {"status": 1}
    ip = str(good.get("itemprice") or "").strip()
    if is_event_token_good and str(good.get("pay_type")) == "1" and "-" in ip:
        c_head, c_tail = ip.split("-", 1)
        try:
            cost_item_id = int(c_head)
            cost_total = int(c_tail) * num
        except ValueError:
            return {"status": 0}

        def apply_token(d):
            if cost_total > 0 and _item_num(d, cost_item_id) < cost_total:
                return None
            if cost_total > 0:
                state.add_item(d, cost_item_id, -cost_total)
            return _grant_good(d, good, num, reply=reply)

        got = _mall_transaction(good, num, apply_token, "Mall/gemToItem token id=%s num=%d item=%d-%d"
                           % (mid, num, cost_item_id, cost_total))
        if got is None:
            return {"status": 0}
        state.log_note("Mall/gemToItem token id=%s -> %s"
                       % (mid, json.dumps(got, ensure_ascii=False)))
        return reply

    price = int(good.get("gemprice") or 0) * num
    # 协议点数增量 = item_ids 里 10606 的数量 × num（35/36 号 = 5×num）。
    bp_add = sum(cnt for iid, cnt in _item_chunks(good.get("item_ids"))
                 if str(iid) == "10606") * num

    def apply(d):
        u = state.ui(d)
        if int(u.get("gem") or 0) < price:
            if bp_add:
                raise _BpRejected
            return None
        if price:
            state.add_res(d, gem=-price)
        got = _grant_good(d, good, num, reply=reply)
        if bp_add:
            got.append({"battlepass_pt": bp_add})
        return got

    try:
        got = _mall_transaction(good, num, apply, "Mall/gemToItem id=%s num=%d price=%d"
                                  % (mid, num, price))
    except _BpRejected:
        return {"status": 0}
    if got is None:
        return {"status": 0}
    state.log_note("Mall/gemToItem id=%s -> %s"
                   % (mid, json.dumps(got, ensure_ascii=False)))
    return reply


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
    try:
        ctype = int(req.get("type") or 0)
    except (TypeError, ValueError):
        ctype = 0
    try:
        num = max(1, int(req.get("num") or 1))
    except (TypeError, ValueError):
        num = 1
    field = GEM_TO_MAX_FIELDS.get(ctype)
    if field is None:
        return {"status": 0, "error": "bad_type"}

    cap = _max_cost_int(MAX_LIMIT_CAPS.get(field), 0)
    cur = _max_cost_int(ui().get(field), 0)
    rows = [r for r in max_cost_list()
            if str(r.get("max_type")) == str(ctype)]
    if len(rows) > 1:
        # 多行字段：下一档 = max_num 严格大于当前值的最小行（target 语义）
        nxt = sorted((_max_cost_int(r.get("max_num"), 0), r) for r in rows)
        row = next((r for v, r in nxt if v > cur), None)
    elif rows:
        row = rows[0]                      # 单行字段：可重复购买
    else:
        row = None
    if row is None:
        return {"status": 0, "error": "no_row_or_capped"}
    step = _max_cost_int(row.get("step"), 0)
    cost = _max_cost_int(row.get("cost"), 0)
    price = cost * num
    gain = step * num
    if gain <= 0 or price < 0:
        return {"status": 0, "error": "bad_row"}
    if cap and cur + gain > cap:
        return {"status": 0, "error": "cap"}

    def apply(d):
        u = state.ui(d)
        if int(u.get("gem") or 0) < price:
            return None
        if price:
            state.add_res(d, gem=-price)
        u[field] = str(int(u.get(field) or 0) + gain)
        if ctype == 7:
            # 新宿舍房号：电池容器 + 舒适度块 + 墙/地板行（幂等，一次补齐）
            _ensure_bc(d)
            _ensure_room_decoration(d)
            _refresh_dorm_meta(d)
        return u[field]

    new_val = state.mutate(apply, "Mall/gemToMax type=%d num=%d price=%d %s +"
                                    "%d" % (ctype, num, price, field, gain))
    if new_val is None:
        return {"status": 0, "error": "gem"}
    state.log_note("Mall/gemToMax type=%d num=%d %s %d->%s (cost=%d x%d)"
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
    RequestBuyGoodHandle 的 status==1 分支才本地扣款）。
    is_special 只影响客户端拉表参数，这里收下不解读。
    type==9 的丢弃逻辑（mall_static_tables）与此无关，不动。
    """
    mid = str(req.get("mall_id") or "")
    try:
        num = _positive_count(req.get("num", 1))
    except ValueError:
        return {"status": 0}
    good = None
    for row in _shelf():
        if str(row.get("id")) == mid and str(row.get("type")) == "2":
            good = _gem_convert(dict(row))
            break
    if good is None:
        return {"status": 0}
    price = int(good.get("gemprice") or 0) * num

    reply = {"status": 1}

    def apply(d):
        u = state.ui(d)
        if int(u.get("gem") or 0) < price:
            return None
        if price:
            state.add_res(d, gem=-price)
        return _grant_good(d, good, num, reply=reply)

    got = _mall_transaction(good, num, apply, "Mall/gemToResource id=%s num=%d price=%d"
                              % (mid, num, price))
    if got is None:
        return {"status": 0}
    state.log_note("Mall/gemToResource id=%s -> %s"
                   % (mid, json.dumps(got, ensure_ascii=False)))
    return reply


def _mall_req_ids(req, *, single=False):
    """请求里的 mall_list → [(mall_id(str), num)]（键名与容器形状都做兼容）。

    载具皮肤和旧制服单件调用共用。制服原生 mall_ids 由购买入口单独校验。
      · list：元素是 dict{id|mall_id, num} 或裸 id；
      · dict：单行对象（含 id/mall_id）或 {id: num} 表；
      · JSON 字符串（先 json.loads）。
    解析不出回 []，调用方一律回 status=0（不猜、不改档）。
    口径参照 _sangvis_mall_parse（handlers.py:7937），但**不接受 itemId**：
    该字段语义未实证（OneClickBuyPackage 的 itemId 更可能是道具 id），
    拿它当 mall_info.id 会错扣钻石。
    """
    raw = None
    if isinstance(req, dict):
        for key in ("mall_list", "mallList", "mall_data", "mallData"):
            if req.get(key) is not None:
                raw = req.get(key)
                break
    elif isinstance(req, list):
        raw = req
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except (TypeError, ValueError):
            if single:
                return []
            raw = None
    # 旧制服只接受单件，不能跳过一项坏 ID 后把残单当成单件成交。
    if single and raw is not None:
        if isinstance(raw, list):
            if len(raw) != 1:
                return []
        elif not isinstance(raw, dict) or ("id" not in raw and "mall_id" not in raw and len(raw) != 1):
            return []
    out = []

    def add(mid, num=1):
        s = str(mid if mid is not None else "").strip()
        if not s.isdigit():
            return
        try:
            n = _positive_count(num)
        except ValueError:
            n = 0
        out.append((s, n))

    if isinstance(raw, list):
        for item in raw:
            if isinstance(item, dict):
                mid = item.get("id")
                if mid is None:
                    mid = item.get("mall_id")
                add(mid, item.get("num", 1))
            else:
                add(item, 1)
    elif isinstance(raw, dict):
        if any(k in raw for k in ("id", "mall_id")):
            mid = raw.get("id")
            if mid is None:
                mid = raw.get("mall_id")
            add(mid, raw.get("num", 1))
        else:
            for mid, num in raw.items():
                add(mid, num)
    if not out and isinstance(req, dict) and (not single or raw is None):
        mid = req.get("id")
        if mid is None:
            mid = req.get("mall_id")
        if mid is not None:
            add(mid, req.get("num", 1))
    return out


def _mall_info_row(mall_id):
    """mall_info 按 id 取行（**不**限定 type，由调用方判 type / 奖励列）。

    与 mall_gem_to_giftbag（handlers.py:6265-6268）同一查行口径：逐行
    字符串比 id，命中后 _gem_convert（活动页代币价→钻石价）再交调用方。
    无行回 None。
    """
    mid = str(mall_id or "")
    for row in _shelf():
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

    506 RequestClothes.Request 109382 发送 mall_ids 字符串数组。109383
    核对 status 后按下标把等长同序的 prize 逐件交给 Package.GetPackage 入库。
    只回制服 ID 和获得时间，避开 506 对非空 color_get 的死循环。

    落账：商品 = mall_info 里 id==mall_id 且 prize 带制服的 type=66 行
    （实测 120/120 行的 prize_all.commander_uniform 非空，且这些行没有任何
    其它奖励列）；按 chess_uniform_prize 解析并核对 5079 第 24 列。
    例如 91211→"1211"。落账行形状逐键照
    _grant_package 的制服分支（handlers.py:4711-4722；L1
    commander_uniform_info 42 行同形）：{user_id, commander_uniform_id,
    color_get:[], get_color_num:"0", create_time}。幂等：已拥有同 id 时
    不扣钻、回 status=0（重复购买不该白扣）。
    """
    reject = {"status": 0}
    if isinstance(req, dict) and "mall_ids" in req:
        ids = req["mall_ids"]
        legacy = {"id", "mall_id", "num", "mall_list", "mallList", "mall_data", "mallData"}
        if (legacy.intersection(req) or not isinstance(ids, list) or not ids
                or any(not isinstance(mid, str) for mid in ids)):
            return reject
    else:
        pairs = _mall_req_ids(req, single=True)
        if len(pairs) != 1 or pairs[0][1] != 1:
            return reject
        ids = [pairs[0][0]]
    try:
        mids = [str(_positive_count(i)) for i in ids]
    except ValueError:
        return reject
    if len(set(mids)) != len(mids):
        return reject

    def grant_uniform(d, cu_id):
        u = state.ui(d)
        rows = d.get("commander_uniform_info")
        if not isinstance(rows, list):
            rows = d["commander_uniform_info"] = []
        created = int(state.now())
        rows.append({"user_id": str(u.get("id") or 0),
                     "commander_uniform_id": cu_id,
                     "color_get": [], "get_color_num": "0",
                     "create_time": str(created)})
        return {"commander_uniform_id": int(cu_id), "create_time": created}

    def purchase(d):
        rows = d.get("commander_uniform_info")
        if rows is not None and (not isinstance(rows, list) or any(not isinstance(r, dict) for r in rows)):
            raise _NoAction(reject)
        now = state.now()
        uniforms = []
        total = 0
        try:
            access = _mall_access(d)
            shelf = {str(r["id"]): r for r in _shelf()}
            prizes = stc("chess_uniform_prize")
            if not isinstance(prizes, dict):
                raise _NoAction(reject)
            for mid in mids:
                good = shelf.get(mid)
                if (not good or str(good.get("type")) != "66" or str(good.get("pay_type")) != "0"
                        or (int(mid) >= 1000000 and not mall_store.policy(good))
                        or not _mall_open(good, access) or _mall_quota(d, good, now, access)[0] != 1):
                    raise _NoAction(reject)
                # 每件只有一个制服。不能从损坏的逗号串里挑出第一项就扣款。
                pid = str(good.get("prize_id"))
                cid = str(_positive_count(prizes.get(pid)))
                prize = _prize_all_row(pid)
                if (not isinstance(prize, dict) or str(prize.get("commander_uniform")) != cid
                        or cid in uniforms or ("commander_uniform", cid) in access[1]):
                    raise _NoAction(reject)
                uniforms.append(cid)
                total += _positive_count(good.get("gemprice"))
        except (OSError, ValueError):
            raise _NoAction(reject)
        if _fi_int(state.ui(d).get("gem")) < total:
            raise _NoAction(reject)

        state.add_res(d, gem=-total)
        # type 66 固定终身限购一次，前面的 _mall_quota 已核过别名组无购买记录。
        history = d.setdefault("_mall_purchases", {})
        packages = []
        for mid, cid in zip(mids, uniforms):
            item = grant_uniform(d, cid)
            packages.append({"commander_uniform": [item]})
            history[mid] = dict(period=0, count=1, day=_bj_day_start(now), today=1, total=1)
        return {"status": 1, "prize": packages}

    return _commit_action(purchase, "Mall/buyUniform ids=" + ",".join(mids))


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
    if len(pairs) != 1 or pairs[0][1] <= 0:
        state.log_note("Mall/buyVehicleSkin 无可解析 mall_list req=%r"
                       % (str(req)[:200],))
        return {"status": 0}
    mid, num = pairs[0]
    good = _mall_info_row(mid)
    if good is None or str(good.get("type")) != "88":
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

    got = _mall_transaction(good, num, apply, "Mall/buyVehicleSkin id=%s num=%d price=%d"
                              % (mid, num, price))
    if got is None:
        return {"status": 0}
    state.log_note("Mall/buyVehicleSkin id=%s -> %s"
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


def _quick_resource_grant(key, gems):
    """506 报价的两个操作数存为单精度，乘积按双精度向下取整。"""
    def f32(value):
        return struct.unpack("<f", struct.pack("<f", value))[0]
    return math.floor(f32(gems) * f32(2.77 if key == "part" else 8.33))


@handler("Mall/quickBuyResource")
def mall_quick_buy_resource(uid, req):
    """506 midx 101209 的 resource 是各项分配的钻石数，成功仍回 CheckONE 的 []。"""
    invalid = {"_quick_buy_error": "invalid-gems"}
    if isinstance(req, dict) and "resource" not in req:
        return []
    resource = req.get("resource") if isinstance(req, dict) else None
    if isinstance(resource, str):
        try:
            resource = json.loads(resource)
        except (ValueError, RecursionError):
            return invalid
    if not isinstance(resource, dict) or not resource or any(
            k not in state.WALLET_KEYS or type(v) is not int or not 0 <= v <= 2147483647
            for k, v in resource.items()):
        return invalid
    price = sum(resource.values())
    if not price:
        return []
    if price > 2147483647 or not all(resource.values()):
        return invalid

    class _QuickBuyReject(Exception):
        pass

    def apply(d):
        gems = int(state.ui(d).get("gem") or 0)
        if gems < price:
            # mutate 即使返回 None 也会 save，拒单须在锁内中止。
            raise _QuickBuyReject("no-gems")
        grants = {k: _quick_resource_grant(k, v) for k, v in resource.items()}
        ex = d.get("explore_info")
        if gems > 2147483647 or any(
                not 0 <= int(wallet.get(k) or 0) <= 2147483647 - n
                for k, n in grants.items()
                for wallet in (state.ui(d), ex if isinstance(ex, dict) else {})):
            raise _QuickBuyReject("invalid-gems")
        state.add_res(d, gem=-price)
        state.add_wallet(d, **grants)
        return gems, grants

    try:
        before, grants = state.mutate(apply, "Mall/quickBuyResource price=%d" % price)
    except _QuickBuyReject as exc:
        return {"_quick_buy_error": str(exc)}
    state.log_note("Mall/quickBuyResource resource=%s grants=%s gem=%d->%d"
                   % (resource, grants, before, before - price))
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
    5100 查不到时按 5094→5097 初始星回退（3→BOSS、2→精英、1→普通）。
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
    from .sangvis import _sangvis_busy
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
            if _sangvis_busy(d, row):
                skipped.append({"id": key, "why": "busy"})
                continue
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


def _grant_sangvis_mall_prize(d, prize_id, num=1):
    """内核商店发奖：prize_info → 皮肤 → 家具（**推断的优先级**）。

    4204~4208 同时存在于 skin.json 与 furniture.json；4204 在 prize_info 里
    也有一行但没有任何奖励列（所以不能只按「id 存在」判定，必须看该行是否
    真能发出东西）。4341~4346 走 prize_info → item 1500340~1500345。
    """
    pid = str(prize_id or "0")
    row = prize_rows().get(pid)
    if row:
        _, pmp, pammo, pmre, ppart, gun, items = row
        # gun 列的空值是 "0"（不是空串）——旧判定把 "0" 当有奖，导致
        # 4204~4208/4213 这类"prize_info 有空行、真奖在皮肤/家具表"的
        # 商店货发不出去。只有正数 gun 才算真奖励。
        gun_text = str(gun or "").strip()
        gun_ok = gun_text.isdigit() and int(gun_text) > 0
        has_prize = bool(int(pmp or 0) or int(pammo or 0) or int(pmre or 0)
                         or int(ppart or 0) or gun_ok or _item_chunks(items))
        if has_prize:
            pkg = _prize_for_grant(pid, num)
            if not pkg:
                return [{"mall_prize_missing": pid}]
            _grant_present(d, pkg)
            return [{"package": pkg}]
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
    """保留三种 id 和列表/映射两种请求；任一行无效，整单拒绝。"""
    raw = req
    if isinstance(req, dict):
        for key in ("mallData", "mall_data", "mallList", "mall_list"):
            if key in req:
                raw = req[key]
                break
    try:
        if isinstance(raw, str):
            raw = json.loads(raw)
        if isinstance(raw, dict):
            raw = ([raw] if any(k in raw for k in ("id", "mall_id", "mallId")) else
                   [{"id": mid, "num": num} for mid, num in raw.items()])
        if not isinstance(raw, list):
            return []
        out = []
        for item in raw:
            if isinstance(item, dict):
                mid = item.get("id", item.get("mall_id", item.get("mallId")))
                num = item.get("num", item.get("count", 1))
            else:
                mid, num = item, 1
            out.append((str(_positive_count(mid)), _positive_count(num)))
        return out
    except (TypeError, ValueError, RecursionError):
        return []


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
            _merge_package(pkg, e["package"])
            for key in ("fairys", "sangvis_list", "vehicle_component_list"):
                if e["package"].get(key):
                    pkg.setdefault(key, []).extend(e["package"][key])
        elif "skin" in e:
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
    if mall_store.extension() and "sangvis" not in _mall_access(d)[0]:
        return []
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
    now = state.now()

    def apply(d):
        if mall_store.extension() and "sangvis" not in _mall_access(d)[0]:
            return {"why": "locked"}
        rows = {str(r["id"]): r for r in _sangvis_mall_rows(now)}
        plan = []
        planned, costs = {}, {}
        for mid, num in wants:
            r = rows.get(mid)
            if r is None:
                return {"why": "not-active:%s" % mid}
            bought = _sangvis_mall_bought(d, mid, r["end_text"]) \
                + planned.get(mid, 0)
            if bought + num > r["quota"]:
                return {"why": "quota:%s %d+%d>%d"
                               % (mid, bought, num, r["quota"])}
            planned[mid] = bought + num
            need = r["cost_num"] * num
            costs[r["cost_item"]] = costs.get(r["cost_item"], 0) + need
            if _item_num(d, r["cost_item"]) < costs[r["cost_item"]]:
                return {"why": "cost:%d<%d" % (_item_num(d, r["cost_item"]),
                                                need)}
            plan.append((r, num, need))
        # 先扣料，再发奖（整单已通过校验）
        got = []
        for r, num, need in plan:
            state.add_item(d, r["cost_item"], -need)
            got += _grant_sangvis_mall_prize(d, r["prize_id"], num)
            if any("mall_prize_missing" in entry for entry in got):
                raise _NoAction({"why": "missing-prize"})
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

    def commit(d):
        result = apply(d)
        if result["why"]:
            raise _NoAction(result)
        return result

    res = _commit_action(commit, "Sangvis/exchangeMall %s" % wants)
    if not isinstance(res, dict):
        res = {"why": "err"}
    if res.get("why"):
        state.log_note("Sangvis/exchangeMall 未落账 %s 原因=%s"
                       % (wants, res["why"]))
        return {"status": 0}
    if res.get("got"):
        state.log_note("Sangvis/exchangeMall -> %s"
                       % json.dumps(res["got"], ensure_ascii=False))
    return {"status": 1, "prize": res["prize"]}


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


def _sangvis_chip_bindings(d):
    """合并单位侧与持有侧的声明。只要某一端有歧义，就不能据另一端清除它。"""
    chips, slots, owners = {}, {}, {}

    def bind(cid, pos):
        slots.setdefault(pos, set()).add(cid)
        owners.setdefault(cid, set()).add(pos)

    for unit in d.get("sangvis_with_user_info") or []:
        if not isinstance(unit, dict):
            continue
        for i in (1, 2):
            cid = str(unit.get("chip%d" % i) or 0)
            if cid != "0":
                bind(cid, (str(unit.get("id")), i))
    user = str((d.get("user_info") or {}).get("id"))
    pending = {str(r.get("chip_id")) for r in d.get("sangvis_chip_research_act_info") or []
               if isinstance(r, dict)}
    held = d.get("sangvis_chip_with_user_info")
    now = state.now()
    for row in held if isinstance(held, list) else ():
        if not isinstance(row, dict):
            continue
        cid = _instance_key(row.get("chip_id"))
        if not cid:
            continue
        if (cid in chips or cid in pending or str(row.get("user_id", user)) != user
                or not 0 <= _fi_int(row.get("dev_time", 0), -1) <= now):
            chips[cid] = None
        else:
            chips[cid] = row
        owner = str(row.get("sangvis_with_user_id") or 0)
        slot = _develop_number(row, "chip_slot", default=0, maximum=2)
        if owner != "0" or slot != 0:
            bind(cid, (owner, slot))
            if not _instance_key(owner) or not slot:
                chips[cid] = None
    return chips, slots, owners


def _project_sangvis_chips(d):
    """只修登录副本中的唯一单边绑定。冲突档由装卸入口拒单，保留原账。"""
    chips, slots, owners = _sangvis_chip_bindings(d)
    for pos, ids in slots.items():
        if len(ids) != 1:
            continue
        cid = next(iter(ids))
        key, slot = pos
        chip = chips.get(cid)
        if not chip or len(owners[cid]) != 1:
            continue
        unit = _sangvis_row(d, key)
        if unit:
            unit["chip%d" % slot] = cid
            chip.update(sangvis_with_user_id=key, chip_slot=str(slot))


@handler("Sangvis/equipChip")
def sangvis_equip_chip(uid, req):
    """506 按持有的 5093 配置号装卸。转移主人先由旧主人卸下，再由新主人装入。"""
    from .sangvis import _sangvis_busy, _sangvis_config
    error = _develop_reject("请选择有效的铁血单位、芯片及槽位。")
    if not isinstance(req, dict):
        return error
    key = _instance_key(req.get("sangvis_with_user_id", req.get("sangvis_with_user_id_from")))
    on = _develop_number(req, "if_outfit", "onOff", maximum=1)
    slot = _develop_number(req, "chip_slot", "chipIndex", minimum=1)
    native = "chip_slot" in req or "if_outfit" in req
    raw = req.get("chip_id", req.get("chip_with_user_id", req.get("chipCfgId")))
    if not native and on and slot and slot > 2 and raw is None:
        raw, slot = slot, None
    cid = _instance_key(raw)
    if (not key or on is None or (not cid and (native or on or raw not in (0, "0", None)))
            or ("chipIndex" in req and slot is None and (native or "chip_id" in req))
            or any(alias in req and _instance_key(req[alias]) != cid
                   for alias in ("chip_with_user_id", "chipCfgId"))
            or (slot not in (1, 2) and (native or not on or slot is not None))
            or (native and not all(k in req for k in (
                "sangvis_with_user_id", "chip_slot", "chip_id", "if_outfit")))):
        return error

    def apply(d, slot=slot, cid=cid):
        unit = _sangvis_row(d, key)
        if not unit or _sangvis_busy(d, unit):
            raise _NoAction(_develop_reject("队长不存在或正在使用中。"))
        chips, slots, owners = _sangvis_chip_bindings(d)
        if slot is None:
            slot = next((i for i in (1, 2) if cid in slots.get((key, i), ())),
                        1 if (key, 1) not in slots else 2)
        pos = (key, slot)
        here = slots.get(pos, set())
        conflict = _develop_reject("芯片归属或槽位冲突，请重新同步。")
        if len(here) > 1:
            raise _NoAction(conflict)
        old = next(iter(here), None)
        cid = cid or old
        if not cid and not on:
            raise _NoAction([])
        for ident in {old, cid} - {None}:
            if not chips.get(ident):
                raise _NoAction(_develop_reject("未持有该战术芯片或研发尚未完成。"))
            if len(owners.get(ident, ())) > 1:
                raise _NoAction(conflict)
        chip = chips[cid]
        previous = next(iter(owners.get(cid, ())), None)
        if previous and (previous[0] != key or slots[previous] != {cid}):
            raise _NoAction(conflict)
        cfg = _sangvis_config("5094", unit.get("sangvis_id"), 48)
        tech = _sangvis_config("5093", cid, 3)
        if not cfg or cfg[9] != 1 or not tech:
            raise _NoAction(error)
        field = "chip%d" % slot
        if not on:
            if old is None and previous is None:
                raise _NoAction([])
            if old != cid or previous != pos:
                raise _NoAction(conflict)
            unit[field] = "0"
            chip.update(sangvis_with_user_id="0", chip_slot="0")
            return []
        # 271c8ac 的队长槽解锁列表，5094.c47/48 分别限定两个槽的类别。
        levels = _game_config_str("sangvis_strategy_unlocklv").split(",")
        star = _develop_number(unit, "sangvis_advance", default=0, maximum=5)
        if (star is None or len(levels) != 2 or _fi_int(levels[slot - 1]) <= 0
                or max(_sangvis_star(cfg[0]), star) < _fi_int(levels[slot - 1])
                or str(tech[3]) not in str(cfg[46 + slot]).split(",")):
            raise _NoAction(_develop_reject("队长槽位未解锁或芯片类别不符。"))
        if (str(unit.get(field)) == cid and str(chip.get("sangvis_with_user_id")) == key
                and str(chip.get("chip_slot")) == str(slot)):
            raise _NoAction([])
        if previous and previous != pos:
            unit["chip%d" % previous[1]] = "0"
        if old and old != cid:
            chips[old].update(sangvis_with_user_id="0", chip_slot="0")
        unit[field] = cid
        chip.update(sangvis_with_user_id=key, chip_slot=str(slot))
        if old != cid:
            _rb_tick(d, "sangvis_wear_chip")
        return []

    return _commit_action(apply, "Sangvis/equipChip slot=%s on=%s" % (slot, on))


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
    """仅扣请求中实际投入的道具。沿用推断换算 14=10、15=100 经验。"""
    error = _develop_reject("芯片或强化材料无效。")
    cid = _develop_number(req, "chip_id", "chip_with_user_id", minimum=1)
    if cid is None:
        return error
    costs = {i: req[key] for i, key in ((14, "item_14_num"), (15, "item_15_num")) if key in req}
    if (any(type(n) is not int or not 0 <= n <= 2147483647 for n in costs.values())
            or sum(costs.values()) <= 0):
        return error

    def apply(d):
        row = _chip_row(d, cid)
        if row is None or any(_item_num(d, i) < n for i, n in costs.items() if n > 0):
            raise _NoAction(error)
        for i, n in costs.items():
            if n > 0:
                state.add_item(d, i, -n)
        add = _chip_add_exp(row, costs.get(14, 0) * 10 + costs.get(15, 0) * 100)
        out = _chip_payload(d)
        out["chip_add_exp"] = add
        return out

    return _commit_action(apply, "Chip/strengthen chip=%s costs=%s" % (cid, costs))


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


@handler("Chip/changeLock")
def chip_change_lock(uid, req):
    return _change_locks(req, "chip_with_user_info", fields=("lock_chips", "unlock_chips"),
                         legacy=("chip_id", "chip_with_user_id"))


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
    team_id = _develop_number(req, "team_id", minimum=1)
    op_id = _develop_number(req, "operation_id", minimum=1)
    exec_num = _develop_number(req, "exec_num", default=1, minimum=1)
    if not team_id or not op_id or not exec_num or not _operation_schedule(op_id):
        return _develop_reject("后勤任务或梯队无效。")

    def apply(d):
        rows = d.setdefault("operation_act_info", [])
        if any(str(r.get("team_id")) == str(team_id) for r in rows):
            raise _NoAction(_develop_reject("梯队已在执行后勤。"))
        # 同秒中止再派遣会复用“当前最大值 + 1”。独立抽取正 Int32，避开在途实例。
        used = {str(r.get("id")) for r in rows}
        rng = random.SystemRandom()
        ident = str(rng.randrange(1, 2**31))
        while ident in used:
            ident = str(rng.randrange(1, 2**31))
        row = {"id": ident,
               "operation_id": str(op_id), "user_id": str(uid),
               "team_id": str(team_id), "start_time": str(state.now()),
               "exec_num": str(exec_num)}
        rows.append(row)
        return {"operation_act_info": rows, "user_info": state.ui(d)}

    return _commit_action(apply, "Operation/startOperation op=%s team=%s exec=%d"
                          % (op_id, team_id, exec_num))


def _operation_schedule(op_id):
    try:
        row = _operation_stc_row(op_id)
    except (OSError, ValueError):
        return None
    duration = _develop_number(row, "duration", minimum=1)
    return (row, duration) if duration else None


def _settle_operation(req, *, abort):
    """506 通常只传 operation_id。若有梯队或实例号必须同时匹配，歧义时不猜。"""
    op_id = _develop_number(req, "operation_id", minimum=1)
    team = _develop_number(req, "team_id", default=0, minimum=1)
    if not op_id or team is None:
        return []
    ids = {_instance_key(req[k]) for k in ("operation_act_id", "act_id", "id") if k in req}
    schedule = _operation_schedule(op_id)
    if not schedule or None in ids or len(ids) > 1:
        return []
    stc_row, duration = schedule

    def apply(d):
        rows = d.get("operation_act_info") or []
        matches = [r for r in rows if str(r.get("operation_id")) == str(op_id)
                   and (not team or str(r.get("team_id")) == str(team))
                   and (not ids or str(r.get("id")) in ids)]
        if len(matches) != 1:
            raise _NoAction([])
        row = matches[0]
        start = _develop_number(row, "start_time", minimum=1)
        count = _develop_number(row, "exec_num", default=1, minimum=1)
        if not start or not count:
            raise _NoAction([])
        batches = min(count, max(0, state.now() - start) // duration)
        if not batches and not abort:
            raise _NoAction([])
        if batches:
            state.add_wallet(d, **_operation_gain(d, batches, stc_row))
        if abort or batches == count:
            rows.remove(row)
        else:
            # 按整轮推进，保留下轮已经走过的秒数。
            row.update(start_time=str(start + batches * duration), exec_num=str(count - batches))
        if abort:
            return []
        # 日周任务按一次完整派遣计，指定关卡生涯按实际发放轮次计。
        if batches == count:
            _quest_tick(d, "operation")
        if (op_id == 5 and _fi_int(row.get("team_id")) > 0
                and any(str(g.get("team_id")) == str(row["team_id"]) and _fi_int(g.get("gun_id")) > 0
                        for g in d.get("gun_with_user_info") or [])):
            _rb_tick(d, "operation_5", n=batches)
        return [{"item_id": "0", "big_success": 0} for _ in range(batches)]

    action = "abortOperation" if abort else "finishOperation"
    return _commit_action(apply, "Operation/%s op=%s team=%s" % (action, op_id, team))


@handler("Operation/finishOperation")
def finish_operation(uid, req):
    """每个已完成批次返回一项普通成功结果，未到点或重试回空数组。"""
    return _settle_operation(req, abort=False)


@handler("Operation/abortOperation")
def abort_operation(uid, req):
    """中止只发已完成批次的资源，清除对应队伍，不计完成任务。"""
    return _settle_operation(req, abort=True)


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


def _formula_5068_rows():
    """5068 全部行（只读压缩包；缺表/解析失败回 []）。"""
    return [r for r in _stc_zip_rows("5068") if isinstance(r, dict)]


def _formula_5068_quad(row):
    """5068 行的资源四元组 (mp, ammo, mre, part)。"""
    out = []
    for k in ("mp", "ammo", "mre", "part"):
        try:
            out.append(int(row.get(k) or 0))
        except (TypeError, ValueError):
            out.append(0)
    return tuple(out)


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
    try:
        quad = tuple(int(costs.get(k) or 0) for k in ("mp", "ammo", "mre", "part"))
    except (TypeError, ValueError):
        return None
    rows = _formula_5068_rows()
    if not rows:
        if not _FORMULA_5068_WARNED[0]:
            _FORMULA_5068_WARNED[0] = True
            state.log_note("5068 不在盘/解析失败，制造公式回退旧池（GF_FORMULA_5068=0 可关闭）")
        return None
    if kind == "gun":
        dtypes = (1, 2)
    else:
        dtypes = (3, 4)
    cand = [r for r in rows
            if int(r.get("develop_type") or 0) in dtypes]
    exact = [r for r in cand if _formula_5068_quad(r) == quad]
    if exact:
        if kind == "gun":
            want = 2 if (build_heavy or sum(quad) >= FORMULA_5068_HEAVY_TOTAL) else 1
            exact = [r for r in exact
                     if int(r.get("develop_type") or 0) == want]
            return exact[0] if exact else None
        return exact[0]
    if kind != "gun":
        return None
    total = sum(quad)
    want = 2 if (build_heavy or total >= FORMULA_5068_HEAVY_TOTAL) else 1
    pool = [r for r in cand if int(r.get("develop_type") or 0) == want]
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
    out = []
    for part in str((row or {}).get("preview") or "").split("|"):
        _gtype, _sep, rest = part.partition(":")
        for chunk in rest.split(","):
            gid = chunk.strip().split("-")[0]
            if gid.isdigit() and int(gid) > 0:
                out.append(int(gid))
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


def _formula_of(kind, req=None, costs=None):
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
    if FORMULA_5068_ENABLED and isinstance(costs, dict):
        row = _formula_5068_match(kind, costs, 1 if heavy else 0)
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
        r = _stc_5005_row(ident)
        try:
            return int(r[11])
        except (TypeError, IndexError, ValueError):
            return 0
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


def _develop_finished(kind, ident, start_time):
    """该 act 行是否「已完成」（客户端倒计时到 0）。

    判据 = start_time + _develop_duration(kind, ident) <= now。这是领取路径
    唯一该看的「能不能领」条件：导入的官方存档只带 develop_*_act_info
    （start_time/产物 id），本地移植内部键 _*_build_pending 在导出时被清洗掉，
    旧实现拿 pending ∪ act 的并集去领 → 把还在倒计时的槽也直接出货。

    **start_time <= 0 一律视为已完成**（2026-11-20 实机定案）：客户端用
    `剩余 = startTime + duration - now` 画倒计时，startTime=0 时算出来是负数，
    UI 显示「00:00:00 制造完毕」。导入的官方存档里已完成槽正是这个形态。
    改之前这里判 False → 服务端认为未完成、客户端认为可领，`finishAllDevelop`
    全部跳过，客户端算出「需要 N 次快速制造」→ 弹「快速制造契约不足」。
    空槽（act 行存在但产物 id 为 0）不靠时间过滤，由 _develop_collectible
    的产物检查拦掉，所以这里放宽不会白送东西。

    duration 查不到（0）时：start_time 有效即按已完成（客户端同样立刻可领）。
    """
    try:
        st = int(float(start_time or 0))
    except (TypeError, ValueError):
        return True
    if st <= 0:
        return True
    dur = int(_develop_duration(kind, ident) or 0)
    return st + dur <= state.now()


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
    for row in d.get(key) or []:
        if not isinstance(row, dict):
            continue
        s = row.get("build_slot") or row.get("slot")
        if s is None or s == "":
            continue
        out.append((str(s), row))
    return out


def _develop_ident(kind, row):
    """act 行里的产物 id（gun_id / equip_id / fairy_id），解析失败回 0。"""
    key = {"gun": "gun_id", "equip": "equip_id",
           "fairy": "fairy_id"}.get(kind, "")
    try:
        return int((row or {}).get(key) or 0)
    except (TypeError, ValueError):
        return 0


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
    acts = dict(_act_rows_of(d, kind))
    row = acts.get(str(slot))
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
    if quick and _develop_quick_ok(d, quick_need):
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
    upgrade_starttime。已在升级中 / 已满级 / 前置不足走 506 错误回执，不提交。

    响应必须是**明文 ack []**：RequestEstablishUpgradeStart::SuccessHandleData
    (0x2b14ce8) 走 WWW::get_text → ConnectionController::CheckONE
    (0x27ab950，只认解密结果 "[]"/"1")，不解析响应体；升级时间/电池由客户端
    用本地 EstablishInfo 与 UserInfo.buildCoin 自行扣减。回 '#'+gzip 会触发
    ProcessExceptionReport →「程序运行错误！请重新登录！」（2026-10-20 实机
    crashlog 20:35:29 实证）。
    """
    _ensure_plain_ack("Outhouse/establish_upgrade", "EstablishUpgradeStart")
    error = _develop_reject("设施当前无法升级。")
    etype = _develop_number(req, "establish_type", default=0)
    eid = _develop_number(req, "establish_id", default=0)
    if etype is None or eid is None or not (etype or eid):
        return error

    def apply(d):
        row = _establish_row_by(d, etype, eid)
        if (not row or (etype and str(row.get("establish_type")) != str(etype))
                or str(row.get("upgrade_starttime") or "0") != "0"
                or str(row.get("upgrade_establish_id") or "0") != "0"):
            raise _NoAction(error)
        lv = _develop_number(row, "establish_lv")
        if lv is None:
            raise _NoAction(error)
        nxt = _establish_next_row(row.get("establish_type"), lv)
        if not nxt or not _instance_key(nxt.get("establish_id")):
            raise _NoAction(error)
        ok, _ = _establish_prereq_ok(d, nxt.get("upgrade_condition"))
        if not ok:
            raise _NoAction(_develop_reject("设施升级前置条件不足。"))
        coin = _develop_number(nxt, "upgrade_coin")
        have = _develop_number(state.ui(d), "coin1", default=0)
        if coin is None or have is None:
            raise _NoAction(error)
        if coin > have:
            raise _NoAction(_develop_reject("电池不足。"))
        if coin:
            state.add_res(d, coin1=-coin)
            _rb_tick(d, "consume_build_coin", n=coin)
        row["upgrade_establish_id"] = str(nxt["establish_id"])
        row["upgrade_starttime"] = str(state.now())
        return []

    return _commit_action(apply, "Outhouse/establish_upgrade type=%s id=%s" % (etype, eid))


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
        if gid > 0 and sid > 0 and any(
                _fi_int(g.get("gun_id")) == gid for g in d.get("gun_with_user_info") or []):
            _rb_tick(d, "doll_memoris")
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
    except (TypeError, ValueError):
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
    手工补档。pt 视图见 _bp_pt_view（10606 = 当期 pt）。"""
    cur = _bp_current_id()
    if cur is not None and _bp_find_row(l1(), cur) is None:
        state.mutate(lambda d: _bp_ensure_row(d, cur),
                     "Battlepass/index ensure bp=%s" % cur)
    d = l1()
    return {"battlepass_with_user": d.get("battlepass_with_user", []),
            "battlepass_pt_item": _bp_pt_view(d)}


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


def _bp_current_id(now=None):
    """当前前线协议期号（只依赖表 5187 配置，不写死任何期号；支持 event_control 覆盖）。

    口径：start/end 均为本地时间——取覆盖 now 的行；落在空档取最近已开始
    的期；全都未开始取第一期（start 最小）。配置空 / 期号缺 → None，
    调用方保持旧行为（按请求里的 battlepass_id 找行）。配置最后一期
    结束后一直返回最后一期（滚动到新配置为止）。
    """
    try:
        import event_control
        ov = event_control.battlepass_override()
        if ov == "off":
            return None
        if isinstance(ov, int):
            return str(ov)
    except Exception:
        pass
    if now is None:
        now = _bp_test_now()
    rows = []
    for r in battlepass_rewards().values():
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


def _bp_find_row(d, bp_id):
    return next((r for r in d.get("battlepass_with_user") or []
                 if str(r.get("battlepass_id")) == str(bp_id)), None)


def _bp_ensure_row(d, bp_id, now=None):
    """确保期号 bp_id 的 battlepass_with_user 行存在；缺则建行并滚动旧期。

    换期自动滚动的落点（根因：requests.log 2026-10-24 实锤——客户端带
    当期 44 来一键领取，L1 是一次性快照只有到 43 的行，getAllBonus 精确
    匹配不到 → status 0；此前 43 期是 2026-10-08 手工补的，每换一期必复发）。

    只为**当期**（_bp_current_id）建行——客户端只对当期发领奖请求，老期
    缺行是正常历史，不补造（也避免给老期建行时把当期行误标过期）。建行时
    一次性做三件事（幂等，行已存在则原样返回）：
      1. 按官方行形建新行（字段与 L1 既有行同形，全字符串）；
      2. 快照当期 pt 基数到 d["battlepass_pt_base"][bp_id]（全局累计
         battlepass_pt_item.10606 → 当期 pt = 全局 − 基数）：新期等级从
         0 重新起算，旧期行的领取历史一律不动；
      3. 把其它期行标 is_expired="1"（只在建行时做一次）。
    """
    row = _bp_find_row(d, bp_id)
    if row is not None:
        return row
    cur = _bp_current_id(now)
    if cur is None or str(cur) != str(bp_id):
        return _bp_find_row(d, bp_id)
    cfg = battlepass_rewards().get(str(bp_id)) or {}
    rows = d.setdefault("battlepass_with_user", [])
    row = {
        "id": state.next_id(d, "battlepass_with_user"),
        "user_id": str(state.ui(d).get("id") or ""),
        "battlepass_id": str(bp_id),
        "free_bonus": "",
        "paid_bonus": "",
        "extra_bonus": "0",
        "is_expired": "0",
        "start_time": str(_bp_epoch(cfg.get("start")) or 0),
    }
    rows.append(row)
    global_pt, _ = state.battlepass_points(d)
    d.setdefault("battlepass_pt_base", {})[str(bp_id)] = str(global_pt)
    for r in rows:
        if r is not row and str(r.get("is_expired")) != "1":
            r["is_expired"] = "1"
    return row


def _bp_current_pt(d):
    """当期 pt = 全局累计 − 当期建行基数。未建行时预览建行后的 0。"""
    pt, _ = state.battlepass_points(d)
    cur = _bp_current_id()
    if cur is None:
        return pt
    if _bp_find_row(d, cur) is None:
        return 0
    try:
        base = int((d.get("battlepass_pt_base") or {}).get(str(cur)) or 0)
    except (TypeError, ValueError):
        base = 0
    return max(0, pt - base)


def _bp_pt_view(d):
    """对客户端下发的 battlepass_pt_item 视图：10606 换算成当期 pt。

    客户端协议等级/经验条按 pt÷30+1 自算（mall_gem_to_item 实证口径），
    服务端 _bp_level 同口径——两边必须同时切当期，否则换期后客户端
    显示高等级、服务端按当期等级拒绝领取（格子可点却拿不到）。
    """
    view = dict(d.get("battlepass_pt_item") or {})
    view["10606"] = str(_bp_current_pt(d))
    return view


def _bp_level(d):
    """当前协议等级：当期 pt ÷ battlepass_lvup_exp(30) + 1，上限 45。

    与客户端同口径（实机：720 → 等级 25、经验 00/30；见 game_config_info 的
    battlepass_lvup_exp / battlepass_lv_upperlimit）。pt 为**当期**口径
    （_bp_current_pt：换期建行时快照基数，新期从 0 重新起算）。
    """
    return min(_bp_current_pt(d) // 30 + 1, 45)


def bp_price():
    """与 506 的 pass_buy_3010.lua 两个购买按钮保持一致。"""
    return 30


def _has_bp_marker(d):
    """（已退役 2026-10-24）持有标记道具 140085 → 付费轨解锁的全局判定。

    换期滚动后付费解锁改为**按行**（row.extra_bonus=="1"，type=99 购买写
    当期行）；道具 140085 仍照发（客户端 PlayerPrefs/GetItem 兜底显示），
    但不再作为服务端判据——否则老期买过就等于永久解锁每一期。
    """
    for it in d.get("item_with_user_info") or []:
        if (str(it.get("item_id")) == str(BP_UNLOCK_ITEM)
                and int(it.get("number") or 0) > 0):
            return True
    return False


class _BpRejected(Exception):
    """中止本次协议写入。state.mutate 在正常返回 None 时仍会存档。"""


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


def _bp_mutate(bp, apply, note, *, purchase=False):
    def update(d):
        # _bp_ensure_row 也能读到历史行。只有当期有效行可购买或领取。
        now = None
        if purchase:
            import event_control
            try:
                now = int(_bp_test_now())
                cfg = battlepass_rewards().get(bp)
                if not cfg or bp != _bp_current_id(now):
                    raise _BpRejected
                # 默认选期在空档也会返回最近一期。手动开启时客户端 5187 已改为活动窗口。
                if event_control.battlepass_override() is None:
                    start, end = _bp_epoch(cfg.get("start")), _bp_epoch(cfg.get("end"))
                    if not start or not start <= now <= end:
                        raise _BpRejected
            except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError) as exc:
                raise _BpRejected from exc
        elif bp != _bp_current_id() or bp not in battlepass_rewards():
            raise _BpRejected
        row = _bp_ensure_row(d, bp, now)
        if row is None or str(row.get("is_expired")) == "1":
            raise _BpRejected
        result = apply(d, row)
        if result is None:
            raise _BpRejected
        if purchase and not result.pop("_repaired", False) and not result["purchased"]:
            # 已购回执也要在同一把锁内读取余额，但不重写存档或日志。
            raise _BpRejected(result)
        return result

    try:
        return state.mutate(update, note)
    except _BpRejected as exc:
        return exc.args[0] if exc.args else None


def _bp_claim_levels(d, row, field, rewards, lv):
    """在同一次 mutate 中按档落账，只返回本次新领的等级和对应奖包。"""
    claimed = {int(x) for x in str(row.get(field) or "").split(",")
               if x.strip().isdigit()}
    bonus = {}
    for level, pid in sorted(rewards.items()):
        if level <= 0 or level > lv or level in claimed:
            continue
        # 5079 必须取全列。七列投影只要命中道具/资源就会漏掉同包的礼物等。
        if not _prize_all_row(pid):
            continue  # 缺全列时保留该档，恢复后可重领，不能回退到七列。
        pkg = {k: v for k, v in _prize_package(pid).items() if v}
        if not pkg:
            continue
        bonus[str(level)] = _grant_prize_assets(d, pkg)
        claimed.add(level)
    if bonus:
        row[field] = ",".join(str(x) for x in sorted(claimed))
    return bonus


@handler("Battlepass/getAllBonus")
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
    bp = str(req.get("battlepass_id") or "")
    if not bp:
        bp = str(_bp_current_id() or "")
    cfg = battlepass_rewards().get(bp) or {}
    free = _level_map(cfg.get("free"))
    paid = _level_map(cfg.get("paid"))

    def apply(d, row):
        lv = _bp_level(d)
        free_bonus = _bp_claim_levels(d, row, "free_bonus", free, lv)
        paid_bonus = {}
        if str(row.get("extra_bonus")) == "1":
            paid_bonus = _bp_claim_levels(d, row, "paid_bonus", paid, lv)
        return lv, free_bonus, paid_bonus

    res = _bp_mutate(bp, apply, "Battlepass/getAllBonus id=%s" % bp)
    if res is None:
        return {"status": 0}
    lv, free_bonus, paid_bonus = res
    newly = [int(x) for x in free_bonus]
    newly_paid = [int(x) for x in paid_bonus]
    got = ([{"package": str(free[x])} for x in newly]
           + [{"package": str(paid[x])} for x in newly_paid])
    state.log_note("Battlepass/getAllBonus id=%s lv=%s +free=%s +paid=%s -> %s"
                   % (bp, lv, newly, newly_paid, json.dumps(got, ensure_ascii=False)))
    return {
        "battlepass_id": int(bp) if bp.isdigit() else bp,
        "free_bonus": free_bonus,
        "paid_bonus": paid_bonus,
        "extra_bonus": {},
    }


@handler("Battlepass/getBonus")
def battlepass_get_bonus(uid, req):
    """单级领取 / 本地移植购买通道（客户端 RequestGetBonus → Battlepass/getBonus）。

    请求（RequestGetBonus::Request 反汇编定案）：
      {"battlepass_id": X, "type": T, "param": P}
    type=1/2 成功回调按 param 查 bonus。键存在就把请求自带的 Package
    交给 GetPackage，响应值只是附加 JSON。未新领必须省略键，不能用空数组占位。

    - type=99（本地移植约定）：**购买增量补给**。当期行未解锁
      （row.extra_bonus!="1"）时固定扣 30 钻并发标记道具，
      **只解锁不代领**——等级奖励仍留给玩家
      逐格/一键领取（v1 在这里批量写 paid_bonus，结果客户端格子显示可领、
      点了却拿不到，一键领取也跳过：服务端已领 vs 客户端未领互相矛盾，
      2026-10-11 实机复现）。付费解锁只认当期行 extra_bonus，保留旧版标记道具。
      param=1 另回当期确认、扣后余额和是否首购，供购买页立即同步。
      param=0 仍回旧版空 bonus。
      换期后当期行缺失 → 自动建行再买（_bp_ensure_row）。
    - type=1/2（官方口径：1=免费轨 2=付费轨，param=等级）：单级领取，幂等。
      首次领取保留非空数组 ["等级:奖包id"]，GetPackage 会对附加 JSON 取 [0]。
    领取可缺省期号，购买必须明确期号与回执参数。当期行缺失 → 自动建行。
    钻石不够 / 无此协议行 → {"status": 0}。
    """
    # 防止 true 进入免费领奖、99.5 被截断成购买请求。
    if not isinstance(req, dict) or isinstance(req.get("type"), (bool, float)):
        return {"status": 0}
    try:
        btype = int(req.get("type") or 0)
    except (TypeError, ValueError, OverflowError):
        return {"bonus": {}}

    if btype == 99:
        season, param = req.get("battlepass_id"), req.get("param")
        if (type(req.get("type")) is not int or type(season) is not int
                or not 0 < season <= 2**31 - 1 or type(param) is not int or param not in (0, 1)):
            return {"status": 0}
        bp = str(season)

        def apply(d, row):
            u = state.ui(d)
            if (str(row.get("is_expired", 0)) != "0" or str(row.get("extra_bonus", 0)) not in ("0", "1")
                    or not re.fullmatch(r"[0-9]{1,10}", str(u.get("gem"))) or int(u["gem"]) > 2**31 - 1):
                return None
            purchased = str(row.get("extra_bonus", 0)) == "0"
            if purchased:
                price = bp_price()
                if int(u["gem"]) < price:
                    return None
                state.add_res(d, gem=-price)
                row["extra_bonus"] = "1"
                d["_bp_wallet_revision"] = _mc_int(d, "_bp_wallet_revision") + 1
            boxes = _bp_unlock_boxes(battlepass_rewards().get(bp) or {})
            if not boxes:
                return None
            missing = [iid for iid in boxes if _item_num(d, iid) < 1]
            for iid in missing:
                state.add_item(d, iid, 1)
            return {"_repaired": bool(missing), "battlepass_id": season, "gem": int(u["gem"]),
                    "purchased": int(purchased), "unlock_items": boxes,
                    "gf_wallet_revision": _mc_int(d, "_bp_wallet_revision")}

        res = _bp_mutate(bp, apply, "Battlepass/getBonus buy id=%s" % bp, purchase=True)
        if res is None:
            return {"status": 0}
        if param == 1:
            return {"bonus": {}, "battlepass_id": season,
                    "unlock_items": res.pop("unlock_items"),
                    "gf_wallet_revision": res.pop("gf_wallet_revision"), "gf_bp": res}
        return {"bonus": {}}

    if btype in (1, 2):
        bp = str(req.get("battlepass_id") or _bp_current_id() or "")
        try:
            param = int(req.get("param") or 0)
        except (TypeError, ValueError, OverflowError):
            return {"bonus": {}}
        cfg = battlepass_rewards().get(bp) or {}
        field = "free_bonus" if btype == 1 else "paid_bonus"
        tmap = _level_map(cfg.get("free" if btype == 1 else "paid"))

        def apply(d, row):
            if param not in tmap:
                return None
            if btype == 2 and str(row.get("extra_bonus")) != "1":
                return {}
            return _bp_claim_levels(d, row, field, {param: tmap[param]}, _bp_level(d))

        res = _bp_mutate(bp, apply, "Battlepass/getBonus id=%s t=%d p=%d"
                         % (bp, btype, param))
        if res is None:
            return {"status": 0}
        if res:
            return {"bonus": {str(param): ["%d:%d" % (param, tmap[param])]}}
        return {"bonus": {}}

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


def _selected_package(row, sel, required):
    """选择按 5079 原列落账。1500240/1500270 同一池可选融合单位或 512×800。"""
    if not isinstance(sel, dict) or not sel:
        raise ValueError("missing selection")
    pkg = _package(sangvis="", vehicle_component="")
    total = 0
    for key, obj in sel.items():
        field = "gun_id" if key == "gun_ids" else key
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
            if field in ("item_ids", "gift"):
                chunk = "%d-%d" % (key_id, _positive_count(offers[key_id]) * n)
                pkg[field] = (pkg[field] + "," + chunk).strip(",")
            elif field in ("gun_id", "equip_ids"):
                pkg[field].extend([key_id] * n)
            elif field == "fairy_ids":
                pkg[field].extend(["%d-%s" % (key_id, offers[key_id])] * n)
            else:
                sep = ";" if field == "vehicle_component" else ","
                pkg[field] = sep.join(filter(None, [pkg[field]] + [str(key_id)] * n))
    if total != required:
        raise ValueError("selection count does not match box count")
    return pkg


PRIZE_POOLS_FILE = os.path.join(STC_DIR, "prize_pools.json")


def prize_pools():
    """保留旧版离线核查工具的静态投影入口。实际发奖以 5180 / 5079 为准。"""
    with _lock:
        mtime = os.path.getmtime(PRIZE_POOLS_FILE)
        rec = _cache.get("prize_pools")
        if not rec or rec[0] != mtime:
            with open(PRIZE_POOLS_FILE, encoding="utf-8") as f:
                _cache["prize_pools"] = (mtime, json.load(f))
        return _cache["prize_pools"][1]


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
        pkg = _selected_package(row, sel, n * (multi if kind == 4 else 1))
    elif kind == 2:
        pkg = _random_present(d, box_id, drop_id, n, sel)
    elif kind == 3 and not sel:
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


def _grant_present(d, pkg, *, selected=False):
    """发奖后仅将本批新行投影为 506 Package.GetPackage 读取的对象，保留 L1 原行。"""
    start = len(state.rows_list(d, "gun_with_user_info")) if pkg["gun_id"] else 0
    old_fairies = None
    if pkg["fairy_ids"]:
        old_fairies = set(state.instance_map(d, "fairy_with_user_info"))
    _grant_prize_assets(d, pkg, selected=selected)

    # 人形和妖精由 GetPackage 直接读专用实例键，不能用登录行的 id 代替。
    if pkg["gun_id"]:
        gun_fields = ("gun_id", "gun_level", "gun_exp", "number", "skill1",
                      "life", "pow", "hit", "dodge", "rate")
        pkg["guns"] = [
            {"gun_with_user_id": int(r["id"]), **{k: int(r[k]) for k in gun_fields}}
            for r in d["gun_with_user_info"][start:]]
    if old_fairies is not None:
        pkg["fairys"] = [
            {"fairy_with_user_id": int(r["id"]), "fairy_id": int(r["fairy_id"]),
             "passive_skill": int(r["passive_skill"] or 0), "fairy_exp": int(r["fairy_exp"]),
             "quality_exp": int(r["quality_exp"])}
            for i, r in d["fairy_with_user_info"].items() if i not in old_fairies]

    # 其余三类逐行进构造函数。装备的 gun_with_user_id 是穿戴者，实例键仍是 id。
    if pkg.get("equips"):
        equip_fields = ("id", "equip_id", "gun_with_user_id", "pow", "hit", "dodge", "speed",
                        "rate", "critical_percent", "critical_harm_rate", "armor_piercing",
                        "armor", "shield", "damage_amplify", "damage_reduction", "night_view_percent",
                        "bullet_number_up", "equip_level", "equip_exp", "adjust_count")
        pkg["equips"] = [
            {**{k: int(r[k]) for k in equip_fields}, "is_locked": bool(int(r["is_locked"]))}
            for r in pkg["equips"]]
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
    if pkg.get("vehicle_component_list"):
        rows = pkg["vehicle_component_list"]
        pkg["vehicle_component_list"] = []
        for row in rows:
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
        # mutate 对正常返回（含 None）一律保存。校验失败抛出，存档与日志均不写。
        if _item_num(d, box_id) < n:
            raise RejectPresent
        try:
            pkg = _present_package(d, box_id, box, n, sel)
        except (IndexError, KeyError, TypeError, ValueError) as exc:
            raise RejectPresent from exc

        state.add_item(d, box_id, -n)
        _grant_present(d, pkg, selected=True)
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
