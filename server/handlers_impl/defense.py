"""防御演习/模拟作战/妖精指令·机动装甲能源 —— 原样自 server/handlers.py 搬运（分节 3930-4166 妖精指令/机动装甲能源、23180-23595 模拟作战、23597-24161 防御演习）。"""
import json
import os

import state

from .common import _rb_tick, _NoAction, _commit_action, _develop_number, _develop_reject, _prize_for_grant
from .common import l1, handler, _req_int, _stc_objs, _game_config_int, _game_config_str, _item_num, _bj_day_start, _quest_tick, _item_chunks, _merge_package, _package, _grant_package, BASE


# ---------------------------------------------------------------- 妖精指令 / 机动装甲能源
# 两个资源都不是 user_info 字段，而是**道具**：
#   · 妖精指令 = 道具 509：Data.get_FairySupportCommand 的兜底分支就是
#     `GameData::GetItem(509)`，set 同理 SetItem(509)（dis_one 63579/63580）。
#     实机妖精小屋 200/200 与 L1 item 509=200 对得上。
#   · 机动装甲能源 = 道具 57：CommonResExchangeItem::ShowEnergyWindows
#     (0x3aa36a4) 里 `str [this,#0x48], #0x39` = changeTargetItemId 57，
#     格纳库右上角「能源 4000/4000」与 L1 item 57=4000 对得上。
# 时间恢复的客户端契约（反汇编 RequestRecoverSupportCommand /
# RequestRecoverVehicleEnergy 的 SuccessJsonHandleData）：
#   Index/recoverSsoc   → recover_ssoc(int) + last_ssoc_change_time(int)
#                         （加到 FairySupportCommand / 写回 Data 静态倒计时基准）
#   Index/recoverEnergy → recover_energy(int) + last_energy_recover_time(int)
#                         （加到 UserInfo.vehicleEnergy / 写回静态倒计时基准）
# 速率与上限取自宿舍设施表（客户端同表 furniture_establish_info，
# 按建筑**当前等级**取行；不是常量）：
#   妖精指令：302 的 parameter_1 = 每周期恢复数（lv0=5 … lv10=15），
#             303 的 parameter_1 = 上限（lv0=50 … lv10=200）；
#             周期 = game_config ssoc_change_unit_time（21600s = 6h）
#             （Data.GetFairySupportCommandRecoveryNumber / GetMaxFairySupportCommand）
#   机动装甲能源：1002 的 parameter_1 = 上限 4000，parameter_2 = 每小时恢复 50；
#                 周期 3600s（Data.GetVehicleEnergyRecoverInterval 兜底 0xe10）
_ESTABLISH_TABLE_CACHE = None


def _establish_table():
    """静态设施等级表 furniture_establish_info.json（按 establish_type+lv 取参数）。"""
    global _ESTABLISH_TABLE_CACHE
    if _ESTABLISH_TABLE_CACHE is None:
        try:
            with open(os.path.join(BASE, "data", "stc",
                                   "furniture_establish_info.json"),
                      "r", encoding="utf-8") as fh:
                rows = json.load(fh)
            _ESTABLISH_TABLE_CACHE = rows if isinstance(rows, list) else []
        except Exception:  # noqa: BLE001 —— 缺表时退回 L1 行自己的 parameter
            _ESTABLISH_TABLE_CACHE = []
    return _ESTABLISH_TABLE_CACHE


def _param_int(row, idx, pos=0):
    parts = str((row or {}).get("parameter_%d" % idx) or "").split(",")
    if pos >= len(parts):
        return None
    v = parts[pos].strip()
    return int(v) if v.isdigit() else None


def _establish_param(d, est_type, idx, pos=0):
    """按**建筑当前等级**取参数，返回 None 表示表/行都缺。

    口径（客户端 Data.GetEstablishWithType 0x21b87ec 逐字反汇编）：
    L1 `outhouse_establish_info` 里同一 establish_type 的行带 `establish_lv`，
    客户端拿 (type, level) 去静态设施表取该等级行的 parameter_1/2/3。
    妖精指令恢复 15/上限 200 只是**妖精小屋 lv10** 的值，低级时分别是
    5..14 / 50..185 —— 写死常量会在低级号上算错。
    """
    l1_row = None
    lv = None
    for r in d.get("outhouse_establish_info") or []:
        try:
            if int(r.get("establish_type") or 0) == int(est_type):
                l1_row = r
                lv = int(r.get("establish_lv") or 0)
                break
        except (TypeError, ValueError):
            continue
    table = _establish_table()
    if lv is not None:
        for r in table:
            try:
                if (int(r.get("establish_type") or 0) == int(est_type)
                        and int(r.get("establish_lv") or 0) == lv):
                    v = _param_int(r, idx, pos)
                    if v is not None:
                        return v
                    break
            except (TypeError, ValueError):
                continue
    # 静态表缺行：退回 L1 行自带的 parameter（官方服务器按等级写好的同口径值）
    v = _param_int(l1_row, idx, pos)
    if v is not None:
        return v
    # 最后退等级 0 行；都没有就返回 None（调用方按「不恢复」处理，不乱填数）
    for r in table:
        try:
            if (int(r.get("establish_type") or 0) == int(est_type)
                    and int(r.get("establish_lv") or 0) == 0):
                return _param_int(r, idx, pos)
        except (TypeError, ValueError):
            continue
    return None


def _item_number(d, item_id):
    for it in d.get("item_with_user_info") or []:
        if str(it.get("item_id")) == str(item_id):
            return int(it.get("number") or 0)
    return 0


def _settle_cycle_income(d, item_id, max_count, interval, per_cycle,
                         owner_key, ts_key):
    """整周期结算时间恢复，返回 (recovered, new_ts)。

    只把时间戳推进**整数个周期**，零头留到下次，避免每次查询都把进度抹掉。
    """
    now = int(state.now())
    owner = d.get(owner_key)
    if not isinstance(owner, dict):
        src_owner = owner
        owner = {}
        d[owner_key] = owner
        if src_owner is not None:
            state.log_note("_settle_cycle_income: %s=%s 坏档已归一为 dict"
                           % (owner_key, type(src_owner).__name__))
    last = int(owner.get(ts_key) or 0)
    if last <= 0:
        owner[ts_key] = str(now)
        return 0, now
    if interval <= 0 or per_cycle <= 0:
        return 0, last
    cycles = (now - last) // interval
    if cycles <= 0:
        return 0, last
    cur = _item_number(d, item_id)
    gain = min(cycles * per_cycle, max(0, max_count - cur))
    new_ts = last + cycles * interval
    owner[ts_key] = str(new_ts)
    if gain > 0:
        state.add_item(d, item_id, gain)
    return gain, new_ts


def _ssoc_interval():
    try:
        return int(_game_config_str("ssoc_change_unit_time", "21600") or 21600)
    except (TypeError, ValueError):
        return 21600


def _settle_ssoc(d):
    """妖精指令（道具 509）恢复结算；恢复量/上限按妖精小屋当前等级。"""
    return _settle_cycle_income(
        d, 509,
        _establish_param(d, 303, 1) or 0,
        _ssoc_interval(),
        _establish_param(d, 302, 1) or 0,
        "user_info", "last_ssoc_change_time")


def _settle_energy(d):
    """机动装甲能源（道具 57）恢复结算；上限/恢复量按能源生产器当前等级。"""
    return _settle_cycle_income(
        d, 57,
        _establish_param(d, 1002, 1) or 0,
        3600,
        _establish_param(d, 1002, 2) or 0,
        "user_record", "last_energy_recover_time")


def _recovery_due(d, owner_key, ts_key, interval):
    owner = d.get(owner_key) if isinstance(d, dict) else None
    if not isinstance(owner, dict):
        return False
    try:
        last = int(owner.get(ts_key) or 0)
    except (TypeError, ValueError):
        last = 0
    return last > 0 and interval > 0 and (int(state.now()) - last) >= interval


@handler("Index/recoverSsoc")
def index_recover_ssoc(uid, req):
    """妖精指令恢复（妖精小屋/部署面板打开时客户端会打）。

    响应键名是客户端字面量：recover_ssoc / last_ssoc_change_time，
    缺键会 `Instance of JsonData doesn't hold an int`（同 abortMission 的死法）。
    """
    gain, ts = state.mutate(_settle_ssoc, "Index/recoverSsoc 妖精指令恢复")
    print("[recover] ssoc +%s ts=%s" % (gain, ts), flush=True)
    return {"recover_ssoc": gain, "last_ssoc_change_time": ts}


@handler("Index/recoverEnergy")
def index_recover_energy(uid, req):
    """机动装甲能源恢复（格纳库「能源生产器」面板刷新时打）。"""
    gain, ts = state.mutate(_settle_energy, "Index/recoverEnergy 装甲能源恢复")
    print("[recover] energy +%s ts=%s" % (gain, ts), flush=True)
    return {"recover_energy": gain, "last_energy_recover_time": ts}


def _vehicle_energy_exchange_ratios():
    """game_config vehicle_energy_exchange（本档 1,1,1,1）→ [mp,ammo,mre,part]."""
    raw = _game_config_str("vehicle_energy_exchange", "1,1,1,1") or "1,1,1,1"
    vals = []
    for part in raw.replace(";", ",").split(","):
        try:
            vals.append(max(0, int(float(part.strip()))))
        except ValueError:
            vals.append(0)
    while len(vals) < 4:
        vals.append(0)
    return vals[:4]


@handler("Vehicle/exchangeEnergy")
@handler("Vehicle/exchangeEnergyMission")
def vehicle_exchange_energy(uid, req):
    """资源转化：基础资源 → 机动装甲能源（道具 57）。

    CommonResExchangeItem::ShowEnergyWindows(0x3aa36a4) 定案：
      [this+0x48]=57（changeTargetItemId）、
      比例来自 game_config vehicle_energy_exchange（1,1,1,1）；
    请求只有 `add_num`（RequestVehicleExchangeEnergy..ctor 只写这一个键），
    成功后客户端自己 `SetItem(57, 当前+add_num)` 且**不读响应键**；
    所以服务端必须真的扣掉对应的 mp/ammo/mre/part 并给能源记账，
    否则重登就回滚（客户端本地加的数会被登录数据覆盖）。
    """
    n = int(req.get("add_num") or req.get("num") or 0)
    if n <= 0:
        return {}

    def apply(d):
        max_count = _establish_param(d, 1002, 1) or 0
        room = max(0, max_count - _item_number(d, 57))
        n2 = min(n, room)
        ratios = _vehicle_energy_exchange_ratios()
        u = state.ui(d)
        keys = ("mp", "ammo", "mre", "part")
        limits = [int(u.get(k) or 0) // r
                  for k, r in zip(keys, ratios) if r > 0]
        if limits:
            n2 = min(n2, min(limits))
        if n2 <= 0:
            return 0
        state.add_wallet(d, **{k: -(n2 * r)
                               for k, r in zip(keys, ratios) if r > 0})
        state.add_item(d, 57, n2)
        return n2

    gained = state.mutate(
        apply, "Vehicle/exchangeEnergyMission add_num=%s" % n)
    print("[exchange] vehicle energy +%s (req %s)" % (gained, n), flush=True)
    d = state.load()
    return {"add_num": gained, "vehicle_energy": _item_number(d, 57),
            "mp": int(state.ui(d).get("mp") or 0),
            "ammo": int(state.ui(d).get("ammo") or 0),
            "mre": int(state.ui(d).get("mre") or 0),
            "part": int(state.ui(d).get("part") or 0)}


# ------------------------------------------------------- 模拟作战（Mission/simulation）
# 数据源：data/stc/5235.json（15 行，行形状 [id, item_ids, prize_id]），
# 客户端 logcat 多次出现 `stcSimulation_battle_rewardList解析完成，条目数量15`
# ⇒ 5235 = StcSimulation_battle_reward。注意 _table_meta.json 把 5235 误标成
# StcExplore_area，不要按那个类名取列。
# 506 普通扫荡读 user_info.bp/bp_pay。535 保留原每日补给，不替代动能。
# 资料采样 m_type=2 同样扣动能。融合演习不使用普通 5235 奖励表。
# **603 例外**：它同时是融合演习的免费势能，客户端 UserInfo::.cctor 的
# free 上限是 6（FUSION_BATTERY_CONTRACT §3.4 的 cap 冲突），所以 603 每日
# 只补到 SANGVIS_BP_CAP=6，与融合顶栏同口径。
SIMULATION_REWARD_TABLE = "5235"
SIMULATION_TICKET_GUN = 535
SIMULATION_TICKET_SANGVIS = 603
SIMULATION_DAILY_TICKETS = 12
SIMULATION_MISSION_MIN = 1101
SIMULATION_MISSION_MAX = 1503
# 强化练习（1201-1203）item9 胶囊数量 —— 两个口径：
#   · 用户口径（当前启用）：1201/1202/1203 = 1/2/6；
#   · 官方表 game_config duplicate2_win_item9 = "1-2-3"。
# 切回官方口径（一行切换）：把下行改成
#   dict(zip((1201, 1202, 1203), (int(x) for x in
#           _game_config_str("duplicate2_win_item9").split("-"))))
SIMULATION_ITEM9_NUMS = {1201: 1, 1202: 2, 1203: 6}


# ---- 旧票券口径兼容（main 费用与券修复保留，506 主流程已改按 costbp 扣动能）----
# PR5 的 Mission/simulation 与 battle_settle._simulation_step 走
# _simulation_order/_trial_pay_bp（user_info.bp/bp_pay，5016.costbp）。以下
# 票券计费函数保留 main 的修复与外部调用面：主票 535/603、回退票 510/10603，
# 不再被 PR5 的动能流程调用，避免对同一请求重复扣票。
SIMULATION_TICKET_FALLBACK_GUN = 510
SIMULATION_TICKET_FALLBACK_SANGVIS = 10603
SIMULATION_COST = {1: 1, 2: 2, 3: 3, 4: 3, 5: 3}


def _simulation_item_pairs(text):
    """'511' / '46,511' / 'id-num,...' → [(id, num), ...]。

    不能复用 _item_chunks：它会丢掉裸 id（5235 大量行就是裸 id，默认数量 1）。
    """
    out = []
    for chunk in str(text or "").replace("|", ",").split(","):
        chunk = chunk.strip()
        if not chunk:
            continue
        iid, sep, num = chunk.partition("-")
        iid = iid.strip()
        if not iid.isdigit():
            continue
        n = int(num) if sep and num.strip().isdigit() else 1
        out.append((int(iid), n))
    return out


def _simulation_cost(m_type, m_id):
    """单次消耗票数：防御/融合（m_type 4/5）=3；否则 m_id 末位 1/2/3。"""
    if int(m_type) in (4, 5):
        return 3
    tail = int(m_id) % 10
    if tail in (1, 2, 3):
        return tail
    return SIMULATION_COST.get(int(m_type), 1)


def _simulation_ticket_kinds(m_type):
    """该模式的主票/回退票（铁血系 m_type 4/5 用 603/10603）。"""
    if int(m_type) in (4, 5):
        return SIMULATION_TICKET_SANGVIS, SIMULATION_TICKET_FALLBACK_SANGVIS
    return SIMULATION_TICKET_GUN, SIMULATION_TICKET_FALLBACK_GUN


def _simulation_pay(d, m_type, cost):
    """扣票（主票优先、不足用回退票）。合计不足返回 None（整单不发奖）。"""
    cost = max(0, int(cost))
    if cost <= 0:
        return 0, 0
    primary, fallback = _simulation_ticket_kinds(m_type)
    have = _item_num(d, primary)
    left_have = _item_num(d, fallback)
    if have + left_have < cost:
        return None
    take = min(have, cost)
    if take:
        state.add_item(d, primary, -take)
    left = cost - take
    if left:
        state.add_item(d, fallback, -left)
    return take, left


def _simulation_reward_row(mid):
    """5235 必须有且仅有一条完整的三列奖励行。"""
    matches = []
    for r in _stc_objs(SIMULATION_REWARD_TABLE):
        if isinstance(r, dict):
            if str(r.get("id")) == str(mid):
                matches.append(r)
        elif isinstance(r, (list, tuple)) and r and str(r[0]) == str(mid):
            matches.append(dict(zip(("id", "item_ids", "prize_id"), r)))
    if len(matches) != 1 or "prize_id" not in matches[0]:
        return None
    return matches[0]


def _simulation_gc_count(name, mid):
    """只认本关唯一的正整数数量，不能退回裸 ID 默认值或同号奖包。"""
    values = []
    for chunk in _game_config_str(name).split(";"):
        key, _, value = chunk.partition(":")
        if key.strip() == str(mid):
            values.append(_develop_number({"n": value.strip()}, "n", minimum=1))
    return values[0] if len(values) == 1 else None


def _simulation_package(row, count):
    """5235 行 × 批次 → Package。数量口径按 mission 分流（全部 ×count）：

    · 1101-1103 经验特训：item_ids 照发（511 ×1/次）；prize 列的 200001
      **不是 5079 prize**，是 5087 StcGift_item（battle_report，exp=3000，
      5087 行 200001 实证）——按 game_config duplicate1_giftitem200001
      （"1101:8;1102:32;1103:96"）走 pkg["gift"]="200001-<n>"，由
      _simulation_response 回 gift_item 键（0x2383C08 有该键解析）。
    · 1104-1106 经验特训：item 46 数量 = duplicate1_item46
      （"1104:8;1105:32;1106:96"），511 照发。
    · 1201-1203 强化练习：item 9 数量 = SIMULATION_ITEM9_NUMS（用户口径
      1/2/6，官方 duplicate2_win_item9="1-2-3"，切换见常量处注释）。
    · 其余行（1301-1303/1501-1503）按 5235 道具发放，无关联奖包。
    """
    mid = _develop_number(row, "id", minimum=SIMULATION_MISSION_MIN, maximum=SIMULATION_MISSION_MAX)
    if mid is None:
        return None
    items = {}
    for chunk in str(row.get("item_ids") or "").replace("|", ",").split(","):
        iid, sep, num = chunk.strip().partition("-")
        key = _develop_number({"i": iid}, "i", minimum=1)
        n = _develop_number({"n": num if sep else 1}, "n", minimum=1)
        if not key or not n or key in items:
            return None
        items[key] = n
    prize = str(row.get("prize_id") or "0").strip()
    pkg = _package()
    if 1101 <= mid <= 1106:
        normal = mid <= 1103
        if (items != ({511: 1} if normal else {46: 1, 511: 1})
                or prize != ("200001" if normal else "0")):
            return None
        name = "duplicate1_giftitem200001" if normal else "duplicate1_item46"
        n = _simulation_gc_count(name, mid)
        if not n or n * count > 2147483647:
            return None
        if normal:
            pkg["gift"] = "200001-%d" % (n * count)
        else:
            items[46] = n
    elif prize != "0" or 46 in items or 511 in items:
        return None
    if mid in SIMULATION_ITEM9_NUMS:
        if 9 not in items:
            return None
        items[9] = SIMULATION_ITEM9_NUMS[mid]
    pkg["item_ids"] = ",".join("%d-%d" % (iid, n * count) for iid, n in items.items())
    return pkg


def _simulation_order(mid, count=1, *, mode=None):
    """手打和扫荡共用 5016 单价与 5235 预检。506 只将资料采样映射为类型 2。"""
    from .battle_settle import _mission_row
    mission = _mission_row(mid)
    kind = _develop_number(mission, "duplicate_type")
    cost = _develop_number(mission, "costbp", minimum=1)
    if (not cost or _develop_number(mission, "if_emergency") != 2
            or kind not in (1, 2, 3, 5) or mid // 100 != 10 + kind
            or (mode is not None and mode != (2 if kind == 3 else 1))):
        return None
    row = _simulation_reward_row(mid)
    if _develop_number(row, "id") != mid:
        return None
    pkg = _simulation_package(row, count)
    return (cost * count, pkg) if pkg else None


def _simulation_grant(d, mid, count, *, pkg=None):
    """在调用方草稿中核对实增，主奖励与任务进度一起提交。"""
    if pkg is None:
        order = _simulation_order(mid, count)
        if not order:
            return None
        _, pkg = order

    def balance(field, iid):
        rows = state.rows_list(d, field)
        return sum(int(r.get("number") or 0) for r in rows if str(r.get("item_id")) == str(iid))

    expected = {(field, iid): balance(field, iid) + num
                for key, field in (("item_ids", "item_with_user_info"), ("gift", "gift_with_user_info"))
                for iid, num in _item_chunks(pkg.get(key))}
    _grant_package(d, pkg)
    if not expected or any(balance(*key) != n for key, n in expected.items()):
        return None
    # 手打只在整关判胜时调用。扫荡按批次计入 5189 和 5188。
    _quest_tick(d, "combat_simulation", n=max(1, int(count or 1)))
    # 5188 identity=13「完成3次模拟作战（不包括融合演习）」（type=coin_mission,
    # count=3，官方文案）；同上只在真发奖后落账，融合演习不走本函数。
    _quest_tick(d, "coin_mission", n=max(1, int(count or 1)))
    return pkg


def _simulation_response(pkg):
    """Package → RequsetSimulationRaid::SuccessJsonHandleData 的增量键。

    0x2383c08 逐个 Contains 并累加：mp / ammo / mre / part / user_exp /
    coin1 / coin2 / coin3（ItemPackage）/ item / gift_item（{"<id>": count}）。
    全部是**增量**，不是绝对值。

    口径统一（计划 §23 验收）：mp/ammo/mre/part/user_exp **零值也下发**，
    item 恒为 object（可为空）；增量为 0 对客户端无副作用。coin1/2/3 与
    gift_item 没有对应数据时不出现。coins 里 1/2/3 映射 coin1/2/3，其余
    币种 id 与 _grant_package 同口径当道具发，所以并进 item。
    """
    pkg = pkg or {}
    resp = {}
    for k in ("mp", "ammo", "mre", "part", "user_exp"):
        try:
            v = int(pkg.get(k) or 0)
        except (TypeError, ValueError):
            v = 0
        resp[k] = v
    items = {}
    for iid, num in _item_chunks(pkg.get("item_ids")):
        if num:
            items[str(iid)] = items.get(str(iid), 0) + int(num)
    for cid, cnt in _item_chunks(pkg.get("coins")):
        if cid in (1, 2, 3):
            key = "coin%d" % cid
            if cnt:
                resp[key] = resp.get(key, 0) + int(cnt)
        elif cid and cnt:
            items[str(cid)] = items.get(str(cid), 0) + int(cnt)
    gifts = {}
    for gid, num in _item_chunks(pkg.get("gift")):
        if num:
            gifts[str(gid)] = gifts.get(str(gid), 0) + int(num)
    resp["item"] = items
    if gifts:
        resp["gift_item"] = gifts
    return resp


def settle_simulation_daily(d):
    """每日补票（幂等：user_record.simulation_ticket_day 记日期）。

    535（普通人形模拟票）→ 12；603（融合势能，同时是铁血模拟票）→ 6
    （SANGVIS_BP_CAP，见常量处注释与 FUSION_BATTERY_CONTRACT §3.4）。
    """
    day = str(_bj_day_start(state.now()))
    rec = d.setdefault("user_record", {})
    if str(rec.get("simulation_ticket_day") or "") == day:
        return 0
    caps = ((SIMULATION_TICKET_GUN, SIMULATION_DAILY_TICKETS),
            (SIMULATION_TICKET_SANGVIS, SANGVIS_BP_CAP))
    for iid, cap in caps:
        cur = _item_num(d, iid)
        if cur < cap:
            state.add_item(d, iid, cap - cur)
    rec["simulation_ticket_day"] = day
    return 1


def settle_simulation_daily_now():
    """登录/主界面路径的模拟票补充（没跨日不写盘）。"""
    rec = l1().get("user_record") or {}
    if str(rec.get("simulation_ticket_day") or "") == str(
            _bj_day_start(state.now())):
        return 0
    return state.mutate(settle_simulation_daily,
                        "settleSimulationDaily: 模拟作战票补到 12")


def _simulation_table_ids():
    """5235 全部 mission_id（字符串化，保持表序）。"""
    out = []
    for r in _stc_objs(SIMULATION_REWARD_TABLE):
        rid = r.get("id") if isinstance(r, dict) else (r[0] if r else None)
        if rid is not None:
            out.append(str(rid))
    return out


def _trial_user_id_fix(d):
    """官方 dump 导入的 trial 两键 user_id=2184747 ≠ 本档 uid，落账前归一。"""
    uid = str(state.ui(d).get("id") or "")
    if not uid:
        return 0
    n = 0
    for key in ("trial_with_user_info", "trial_exercise_info"):
        row = d.get(key)
        if isinstance(row, dict) and str(row.get("user_id") or "") != uid:
            row["user_id"] = uid
            n += 1
    return n


def settle_simulation_missions(d):
    """播种模拟作战 mission 行（幂等）。

    L1 官方 dump 只有 1101-1203 行，缺 1301-1303/1501-1503（资料采样/云图
    回廊）→ 客户端 mission_with_user_info 查不到行就判 locked。按 5235 表
    全部 mission_id 用 _mission_user_row 补行（新行 is_open="1"）；已有行
    （counter/type5_score 等）一律不覆盖。顺带把 trial 两键的 user_id 归一
    成本档 uid。返回改动计数。
    """
    from .battle_settle import _mission_rows_writable
    raw = d.get("mission_with_user_info")
    added = 0
    if isinstance(raw, dict):
        # 部分旧档只在字典键里存 mission_id，行内 id 是玩家关卡实例号。
        for key, row in raw.items():
            if isinstance(row, dict) and not row.get("mission_id") \
                    and str(key).isdigit():
                row["mission_id"] = str(key)
        added += 1
    rows = _mission_rows_writable(d)
    have = {str(r.get("mission_id")) for r in rows if isinstance(r, dict)}
    # 先补普通 1-1，再播种模拟关。后续主线仍由胜场解锁，不插入锁定占位。
    for mid in ["5", *_simulation_table_ids()]:
        if mid not in have:
            _mission_user_row(d, mid)
            added += 1
    return added + _trial_user_id_fix(d)


def settle_simulation_missions_now():
    """登录/主界面路径的播种（没缺就不写盘）。"""
    from .battle_settle import _mission_rows_read
    d = l1()
    have = {str(r.get('mission_id')) for r in _mission_rows_read(d)}
    missing = [m for m in ["5", *_simulation_table_ids()] if m not in have]
    user = d.get('user_info')
    uid = str(user.get('id') or '') if isinstance(user, dict) else ''
    trial_ok = all(not isinstance(r, dict) or str(r.get('user_id') or '') == uid
                   for r in (d.get('trial_with_user_info'), d.get('trial_exercise_info')))
    if not missing and trial_ok and isinstance(d.get('mission_with_user_info'), list):
        return 0

    def apply(draft):
        changed = settle_simulation_missions(draft)
        if not changed:
            raise _NoAction(0)
        return changed

    return _commit_action(apply, "settleSimulationMissions: 归一关卡、补 1-1 和模拟关")


def _simulation_random_gain(d, mid, count):
    """扫荡路径的随机地格资源（强化练习 1201-1203 等）。

    扫荡没有 teamMove，随机事件从不触发 → 这里枚举 5002 该 mission 的
    random_get=1 点（1201:1375；1202:1380,1381；1203:1397,1464,1465，
    数据源 map_spots_extra.json），复用 _random_event_for_spot 掷点、
    复用 _apply_random_event_wallet 的钱包口径（state.add_wallet）落账。
    随机地格现在只产正数（5..20）；战斗随机点（enemy_team_id）在扫荡里
    无意义，跳过。种子取北京日界时间戳：同一天内确定、跨天换一套。
    返回 {mp/ammo/mre/part: +n}（可为空 dict）。
    """
    total = {}
    for row in _map_spots(mid):
        try:
            sid = int(row[0])
        except (IndexError, TypeError, ValueError):
            continue
        if not _spot_if_random(mid, sid):
            continue
        ev = _random_event_for_spot(mid, sid, int(_bj_day_start(state.now())))
        if not ev or "enemy_team_id" in ev:
            continue
        for key in RANDOM_EVENT_RES_KEYS:
            if key not in ev:
                continue
            try:
                val = int(ev[key])
            except (TypeError, ValueError):
                continue
            if val > 0:
                total[key] = total.get(key, 0) + val * count
    if total:
        _apply_random_event_wallet(mid, 0, 0, total, d=d)
    return total


@handler("Mission/simulation")
def mission_simulation(uid, req):
    """模拟作战（实抓 {"m_type":1,"m_id":1103,"count":1}）。

    普通扫荡按 5016.costbp × count 收费，5235 发奖，与演习各自结算。

    响应（RequsetSimulationRaid::SuccessJsonHandleData 0x2383c08）：
    mp / ammo / mre / part / user_exp / coin1 / coin2 / coin3 /
    item / gift_item，全部是增量；item/gift_item 是 {"<id>": count} 对象。
    这里直接从 _simulation_grant 实际发放的 pkg 回显，不另造数值。
    """
    mtype = _develop_number(req, "m_type", default=1, minimum=1, maximum=5)
    mid = _develop_number(req, "m_id", "mission_id", default=0)
    count = _develop_number(req, "count", default=1, minimum=1,
                            maximum=_game_config_int("simulate_sweeping_maxnum", 30))
    if None in (mtype, mid, count):
        return _develop_reject("模拟作战参数无效。")
    trial = mtype == 3 and mid == 0
    if not trial:
        order = _simulation_order(mid, count, mode=mtype)
        if not order:
            return _develop_reject("模拟作战参数无效。")

    def apply(d):
        if trial:
            pkg = _trial_sweep(d, count)
            if pkg is None:
                raise _NoAction(_develop_reject("模拟作战动能不足。"))
            return _simulation_response(pkg)
        cost, pkg = order
        if _trial_pay_bp(d, cost) is None:
            raise _NoAction(_develop_reject("模拟作战动能不足。"))
        pkg = _simulation_grant(d, mid, count, pkg=pkg)
        if not pkg or not (pkg.get("item_ids") or pkg.get("gift")):
            raise _NoAction(_develop_reject("模拟作战奖励无效。"))
        # 扫荡没有 teamMove，强化练习等随机点收入在同一次提交内补发。
        for k, v in _simulation_random_gain(d, mid, count).items():
            pkg[k] = int(pkg.get(k) or 0) + v
        return _simulation_response(pkg)

    return _commit_action(apply, "Mission/simulation mid=%s type=%s count=%s" % (mid, mtype, count))


# ------------------------------------------------------- 防御演习（DefenseTrial）
# 实弹链四端点（全部 2026-10-24 反汇编定案，路由来自 RequestUrls::.cctor
# 0x2372598 静态表，tools/_simrecon_requrls_map.out）：
#   Mission/startTrial          RequestDefenseTrialMissionStart 0x27F0F38
#   Mission/startTrialExercise  RequestDefenseTrialBattleStart  0x27F0770
#   Mission/endTrialExercise    RequestDefenseTrialBattleFinish 0x27EFD98
#   Mission/abortTrial          RequestDefenseTrialAbort        0x27EF120
# 前两个的 SuccessHandleData 都是 WWW::get_text → CheckONE（0x27AB950）
# ⇒ 明文 ack（gfserver.PLAIN_ACK_ROUTES 已同步注册）；后两个是 JSON 对象
#（SuccessJsonHandleData 0x27EF47C / 0x27EEA18，键 reward_voucher /
# guns_real_life / guns_dps，全 Contains 守卫可选）。
# 表 = data/stc/trial_info.json（149 行，列 id/enemy_team_id/enemy_level/
# enemy_type/is_night/reward_voucher/prize_id）；体力 = game_config
# trial_stamina_cost=3，扣 user_info.bp（不足吃 bp_pay；客户端 get_bp
# 0x37834B8 = bpFree + bp 两字段之和，服务端按 bp→bp_pay 顺序扣）。
TRIAL_STAMINA_COST = 3      # trial_stamina_cost 缺表时的兜底
TRIAL_ITEM_VOUCHER = 44     # 校准点券（结算/扫荡按 reward_voucher 定量）
TRIAL_MAX_ID = 149          # trial_info 最大行 id


def _trial_rows():
    return _stc_objs("trial_info")


def _trial_row(tid):
    """trial_info 行（id 匹配）；缺行回 None。"""
    for r in _trial_rows():
        if isinstance(r, dict) and str(r.get("id")) == str(tid):
            return r
    return None


def _trial_cost():
    return _game_config_int("trial_stamina_cost", TRIAL_STAMINA_COST) \
        or TRIAL_STAMINA_COST


def _trial_pay_bp(d, cost):
    """扣演习体力（bp 优先，不足吃 bp_pay）；合计不足回 None（整单不发奖）。"""
    cost = max(0, int(cost))
    if cost <= 0:
        return 0
    u = state.ui(d)
    bp = _develop_number(u, "bp", default=0)
    bp_pay = _develop_number(u, "bp_pay", default=0)
    if bp is None or bp_pay is None or bp + bp_pay < cost:
        return None
    take = min(bp, cost)
    if take:
        u["bp"] = str(bp - take)
    left = cost - take
    if left:
        u["bp_pay"] = str(bp_pay - left)
    return cost


def _trial_info(d):
    """trial_with_user_info（缺键按 L1 官方形状补）。"""
    tw = d.get("trial_with_user_info")
    if not isinstance(tw, dict):
        tw = d["trial_with_user_info"] = {
            "counter": 0, "user_id": str(state.ui(d).get("id") or ""),
            "max_trial": "1", "max_time": "0",
        }
    return tw


def _trial_exercise(d):
    """trial_exercise_info（缺键按 L1 官方形状补，键集镜像官方 dump）。"""
    te = d.get("trial_exercise_info")
    if not isinstance(te, dict):
        te = d["trial_exercise_info"] = {
            "user_id": str(state.ui(d).get("id") or ""), "trial_id": "0",
            "team_ids": "", "guns_info": "{}", "battle_team": "0",
            "start_trial_id": "0", "last_battle_finish_time": "0",
            "guns_dps": "{}", "cheat": "0",
        }
    return te


def _trial_current_id(d):
    """当前 trial 进度行 id（max_trial 夹到 1..149，坏值回 1）。"""
    try:
        cur = int(_trial_info(d).get("max_trial") or 1)
    except (TypeError, ValueError):
        cur = 1
    return max(1, min(TRIAL_MAX_ID, cur))


def _trial_reward_pkg(tid, count=1):
    """trial 行 → Package：道具44 × reward_voucher；检查点行（prize_id 非 0）
    加发完整奖包（Package::GetPackage 读 'DefenseTrial' 表 'prize' 列，
    VA 0x27EF7AC 一带）。"""
    pkg = _package()
    row = _trial_row(tid)
    voucher = _develop_number(row, "reward_voucher")
    prize_id = _develop_number(row, "prize_id")
    if voucher is None or prize_id is None:
        raise _NoAction(_develop_reject("防御演习层配置无效。"))
    if voucher > 0:
        pkg["item_ids"] = "%d-%d" % (TRIAL_ITEM_VOUCHER, voucher * count)
    if prize_id:
        extra = _prize_for_grant(prize_id, count)
        if not extra:
            raise _NoAction(_develop_reject("防御演习奖包无效。"))
        _merge_package(pkg, extra)
    return pkg


def _trial_preflight(start, count, *, sweep=False):
    # 连续场次可能跨过检查点。扫荡仍按起始层 × 次数发放。
    pkg = _trial_reward_pkg(start, count if sweep else 1)
    for tid in range(start + 1, min(TRIAL_MAX_ID + 1, start + count)):
        _trial_reward_pkg(tid)
    return pkg


def _trial_voucher_of(tid):
    try:
        return int((_trial_row(tid) or {}).get("reward_voucher") or 0)
    except (TypeError, ValueError):
        return 0


def _trial_advance(d, steps=1, row=None, count_win=True):
    """trial 进度推进：max_trial 前进、counter 累计、max_time 刷新。

    row=None（扫荡）：max_trial 从当前进度 +steps，行为与旧版一致。
    row=k（会话逐场，含败局/中止）：max_trial 推进到 max(当前, k+1)——
    重打低于当前进度的行不回退也不跳级；败局/中止用 count_win=False，
    只推进指针、不累计 counter；max_time 仅在进度实际前进或胜利时刷新。
    返回写入后的 max_trial（调用方用它同步 trial_exercise_info.trial_id）。
    """
    tw = _trial_info(d)
    cur = _trial_current_id(d)
    if row is None:
        nxt = cur + max(0, int(steps))
    else:
        nxt = max(cur, int(row) + 1)
    new_max = max(1, min(TRIAL_MAX_ID, nxt))
    tw["max_trial"] = str(new_max)
    if count_win:
        try:
            counter = int(tw.get("counter") or 0)
        except (TypeError, ValueError):
            counter = 0
        tw["counter"] = str(counter + max(0, int(steps)))
        if steps > 0:
            # 失败也会推进 max_trial 游标，故只保留实际胜利的最高波。
            cleared = min(TRIAL_MAX_ID, int(row) if row is not None else cur + steps - 1)
            book = d.setdefault("_career_quests", {})
            book["trial_layer"] = max(int(book.get("trial_layer") or 0), cleared)
            _rb_tick(d, "trial_mission", n=steps)
    if new_max != cur or count_win:
        tw["max_time"] = str(state.now())
    _trial_user_id_fix(d)
    return new_max


def _trial_guns_snapshot(d, team_ids):
    """team → gun_id → {"life": n}（内层形状镜像 L1 trial_exercise_info.
    guns_info 的官方值）。"""
    want = {str(t) for t in team_ids or ()}
    out = {}
    for g in d.get("gun_with_user_info") or []:
        tid = str(g.get("team_id") or "")
        if tid not in want:
            continue
        try:
            life = int(g.get("life") or 0)
        except (TypeError, ValueError):
            life = 0
        out.setdefault(tid, {})[str(g.get("id"))] = {"life": life}
    return out


def _trial_sweep(d, count):
    """先核对本批层和检查点，再扣动能、发奖并推进。"""
    pkg = _trial_preflight(_trial_current_id(d), count, sweep=True)
    if _trial_pay_bp(d, _trial_cost() * count) is None:
        return None
    _grant_package(d, pkg)
    _trial_advance(d, count)
    # 任务进度：模拟作战（5189 combat_simulation「模拟作战 12 次」）。扫荡
    # 一次 = 即时演习胜利 ×count，按场次记；放在发奖/推进之后，bp 不足在
    # 上面已提前返回，走不到这里。
    _quest_tick(d, "combat_simulation", n=max(1, int(count or 1)))
    # 5188 identity=13「完成3次模拟作战（不包括融合演习）」（type=coin_mission,
    # count=3，官方文案）：防御演习扫荡同样计入模拟作战。
    _quest_tick(d, "coin_mission", n=max(1, int(count or 1)))
    return pkg


TRIAL_SESSION_KEY = "trial_exercise_paid_row"   # user_record 内的会话键
TRIAL_SESSION_LEFT_KEY = "trial_exercise_paid_left"    # 剩余可结算场次
TRIAL_SESSION_TOTAL_KEY = "trial_exercise_paid_total"  # 本次付费会话总场次
TRIAL_SESSION_DONE_KEY = "trial_exercise_paid_done"    # 已结算场次（逐场行号）
TRIAL_SESSION_ARMED_KEY = "trial_exercise_paid_armed"  # 当前场已开战待结算


def _trial_session_clear(d):
    """清掉全部付费会话键（含旧版没有的 done/armed）。"""
    rec = d.get("user_record")
    if not isinstance(rec, dict):
        return
    for key in (TRIAL_SESSION_KEY, TRIAL_SESSION_LEFT_KEY,
                TRIAL_SESSION_TOTAL_KEY, TRIAL_SESSION_DONE_KEY,
                TRIAL_SESSION_ARMED_KEY):
        rec.pop(key, None)


def _trial_session_set(d, row, left=1):
    """startTrial 扣完 bp 建档时记录「已付 bp 待结算」行号与剩余场次。

    单队伍（1:1，客户端现行为）只写行号键，与旧档/旧行为逐字节一致；
    复数 team_ids 才额外写剩余/总场次/已结算场次/已开战四个键（按队伍
    数记可结算场次）。armed=1 表示首场已开战；后续每场由
    Mission/startTrialExercise 重新置 1（客户端逐场发 BattleStart）。
    """
    rec = d.setdefault("user_record", {})
    _trial_session_clear(d)
    rec[TRIAL_SESSION_KEY] = str(int(row))
    left = max(1, int(left))
    if left > 1:
        rec[TRIAL_SESSION_LEFT_KEY] = str(left)
        rec[TRIAL_SESSION_TOTAL_KEY] = str(left)
        rec[TRIAL_SESSION_DONE_KEY] = "0"
        rec[TRIAL_SESSION_ARMED_KEY] = "1"


def _trial_session_read(d):
    """读付费会话；无会话/坏行号回 None。

    旧档兼容：没有 done 键的 1:N 会话按 total-left 推算已结算场次；
    没有 armed 键的会话视作已开战（旧行为：任何结算都消费）。
    """
    rec = d.get("user_record")
    if not isinstance(rec, dict) or TRIAL_SESSION_KEY not in rec:
        return None
    try:
        row = int(rec.get(TRIAL_SESSION_KEY))
    except (TypeError, ValueError):
        row = 0
    if not 1 <= row <= TRIAL_MAX_ID:
        _trial_session_clear(d)
        return None
    legacy = TRIAL_SESSION_LEFT_KEY not in rec
    try:
        left = int(rec.get(TRIAL_SESSION_LEFT_KEY) or 1)
        total = int(rec.get(TRIAL_SESSION_TOTAL_KEY) or left)
    except (TypeError, ValueError):
        left, total = 1, 1
    if left <= 0:
        # 坏值（正常路径剩余归零即清键）→ 视为无剩余场次。
        _trial_session_clear(d)
        return None
    total = max(left, total)
    if TRIAL_SESSION_DONE_KEY in rec:
        try:
            done = int(rec.get(TRIAL_SESSION_DONE_KEY) or 0)
        except (TypeError, ValueError):
            done = 0
        done = max(0, min(done, total - left))
    else:
        done = max(0, total - left)
    if TRIAL_SESSION_ARMED_KEY in rec:
        armed = str(rec.get(TRIAL_SESSION_ARMED_KEY) or "0") != "0"
    else:
        armed = True
    return {"row": row, "left": left, "total": total, "done": done,
            "armed": armed, "legacy": legacy, "rec": rec}


def _trial_session_arm(d):
    """Mission/startTrialExercise：标记当前场已开战（重放守卫的边界）。

    1:1 旧档没有 armed 键（行号键在场即已开战），保持零新增键；复数会话
    把 armed 置 1，endTrialExercise/abortTrial 各消费一次后置 0，重复的
    endTrialExercise（HTTP 超时重试/截包重发）因此不再扣场、不再发奖。
    """
    st = _trial_session_read(d)
    if st is None:
        return False
    _trial_reward_pkg(min(TRIAL_MAX_ID, st["row"] + st["done"]))
    if not st["legacy"]:
        st["rec"][TRIAL_SESSION_ARMED_KEY] = "1"
        st["rec"][TRIAL_SESSION_DONE_KEY] = str(st["done"])
    return True


def _trial_session_consume(d):
    """消费当前已开战的一场付费会话。

    返回 (会话行, 本场之前的已结算场次, 消费前剩余场次, 会话总场次)；
    无会话、当前场未开战（重复结算/已中止）或场次耗尽回 None。消费即
    扣 1 场并把 armed 清 0，下一场必须重新 startTrialExercise。
    """
    st = _trial_session_read(d)
    if st is None or not st["armed"]:
        return None
    rec = st["rec"]
    row, done, left, total = st["row"], st["done"], st["left"], st["total"]
    left -= 1
    if left <= 0:
        _trial_session_clear(d)
    else:
        rec[TRIAL_SESSION_LEFT_KEY] = str(left)
        rec[TRIAL_SESSION_TOTAL_KEY] = str(total)
        rec[TRIAL_SESSION_DONE_KEY] = str(done + 1)
        rec[TRIAL_SESSION_ARMED_KEY] = "0"
    return row, done, left, total


def _trial_session_take(d):
    """取走并清空整场会话（剩余场次一并丢弃）；无有效会话回 None。

    保留给「放弃整场」的调用方；endTrialExercise/abortTrial 走
    _trial_session_consume 按场消费。
    """
    st = _trial_session_read(d)
    if st is None:
        return None
    row = st["row"]
    _trial_session_clear(d)
    return row


@handler("Mission/startTrial")
def mission_start_trial(uid, req):
    """防御演习开局（明文 ack []）。body {"team_ids":"3,12,6,5",
    "battle_team":<int>,"start_trial_id":<int>}。

    服务端：扣 trial_stamina_cost bp、trial_exercise_info 建档（trial_id/
    start_trial_id/team_ids/battle_team + guns_info 生命快照）+ 记
    「已付 bp 待结算」会话（user_record.trial_exercise_paid_row，
    endTrialExercise 发奖的前提）。team_ids 为复数（如 "3,12,6,5"）时按
    队伍数记剩余可结算场次（trial_exercise_paid_left/total/done/armed），
    首场直接 armed=1，后续每场由 startTrialExercise 重新置 1；每次
    endTrialExercise/abortTrial 消费当前已开战的一场。单队伍（客户端
    现行为 1:1）只写行号键，与旧行为完全一致。客户端本地
    RecoveryToMaxLife (0x2278338) + 扣 bp，成功回 []（PLAIN_ACK）。
    """
    team_ids = str(req.get("team_ids") or "")
    battle_team = _req_int(req, "battle_team", 0)
    start_id = _req_int(req, "start_trial_id", 0)
    # 复数 team_ids 按**去重后的队伍数**记可结算场次；空/坏值按 1 场。
    team_count = len(set(_route_ids(team_ids))) or 1

    def apply(d):
        # 开局行必须夹到**当前进度**（max_trial）以内：评审 2026-10-27 指出
        # 只夹 1..149 时，客户端可以传一个高行号直接领后面的阶梯奖励/检查点。
        # 0（客户端未指定）也按当前进度开局。
        limit = _trial_current_id(d)
        if not start_id:
            start_id_fix = limit
        else:
            start_id_fix = max(1, min(limit, start_id))
        _trial_preflight(start_id_fix, team_count)
        if _trial_pay_bp(d, _trial_cost()) is None:
            raise _NoAction(_develop_reject("防御演习动能不足。"))
        te = _trial_exercise(d)
        _trial_user_id_fix(d)
        te["trial_id"] = str(start_id_fix)
        _trial_session_set(d, start_id_fix, team_count)
        te["start_trial_id"] = str(start_id_fix)
        te["team_ids"] = team_ids
        te["battle_team"] = str(battle_team)
        te["guns_info"] = json.dumps(
            _trial_guns_snapshot(d, _route_ids(team_ids)),
            ensure_ascii=False, sort_keys=True)
        te["guns_dps"] = json.dumps(
            {t: {g: {"dps": 0} for g in guns}
             for t, guns in _trial_guns_snapshot(d, _route_ids(team_ids)).items()},
            ensure_ascii=False, sort_keys=True)
        te["cheat"] = "0"
        return []

    return _commit_action(apply, "Mission/startTrial trial=%s teams=%r bp-%d sessions=%d"
                          % (start_id or "auto", team_ids, _trial_cost(), team_count))


@handler("Mission/startTrialExercise")
def mission_start_trial_exercise(uid, req):
    """防御演习单场开战（明文 ack []）。body {"team_id":<int>,"team_ids":…}。

    只记 battle_team，并把当前场标记为「已开战待结算」（1:N 会话的重放/
    中止守卫；1:1 旧档不新增键）。客户端不读响应体 → 恒回 []。"""
    battle_team = _req_int(req, "team_id",
                           _req_int(req, "battle_team", 0))

    def apply(d):
        te = _trial_exercise(d)
        _trial_user_id_fix(d)
        te["battle_team"] = str(battle_team)
        _trial_session_arm(d)
        return []

    return _commit_action(apply, "Mission/startTrialExercise battle_team=%s" % battle_team)


@handler("Mission/endTrialExercise")
def mission_end_trial_exercise(uid, req):
    """防御演习单场结算。body {"if_win":0/1,"battle_guns":{"<gunId>":
    {"life":n,"dps":n},…},"user_rec":…}（user_rec/伤害明细服务器忽略）。

    会话/幂等（2026-10-24 评审返修；2026-10-25 计数式扩展；
    2026-10-26 逐场开战/逐场行号返修）：发奖只认 Mission/startTrial 扣过
    bp 且 Mission/startTrialExercise 标记为「本场已开战」的会话
    （user_record.trial_exercise_paid_row/left/total/done/armed）。
    每次结算——不论胜负——消费 1 场；只有当前场已开战且 if_win=1 才发奖。
    单队伍（1:1，客户端现行为）startTrial 即视为开战、一场即清零；未开局、
    中止后、以及同一场的重放（HTTP 超时重试/截包重发）一律 voucher=0：
    不发奖、不扣场、不推进进度，生命/DPS 账本照常落账。复数 team_ids
    开局（trial_exercise_paid_left=N）允许连续 N 场结算，每场结算后 armed
    清 0，下一场必须重新 startTrialExercise；第 k 场按会话内行号
    paid_row+k-1 发奖（voucher/检查点 prize 随阶梯变化），胜利后
    trial_id 推进到该行+1。

    响应（SuccessJsonHandleData 0x27EF47C，非明文 ack）：
      reward_voucher  本场校准点券量（int，进 this+0x40）
      guns_real_life  team→gun→{"life":n}，形状镜像 L1 guns_info
      guns_dps        team→gun→{"dps":n}
    （recover_bp_and_item603 子键名未定案 → 不发，客户端 Contains 守卫。）

    空闲态清理（2026-11-02）：本次结算没有推进游标（settled=False）且付费
    会话已耗尽/本就不存在（_trial_session_read 回 None）时，把
    trial_exercise_info.trial_id/battle_team 清回 "0" 并记 log_note。
    否则客户端冷启动会凭残留的 trial_id/battle_team 恢复一场已结束的演习
    （l1 实测残留 trial_id=131/battle_team=6 → 进图约 16s 判负 → if_win=0
    结算又不清 trial_id → 无限重放）。胜利分支的 trial_id=row+1 语义不变。
    """
    if_win = _req_int(req, "if_win", 0)
    battle_guns = req.get("battle_guns") if isinstance(
        req.get("battle_guns"), dict) else {}

    def apply(d):
        te = _trial_exercise(d)
        _trial_user_id_fix(d)
        try:
            cur = int(te.get("trial_id") or 0)
        except (TypeError, ValueError):
            cur = 0
        sess = _trial_session_consume(d)
        voucher = 0
        settled = False
        # 只对「已付 bp 且当前场已开战」的会话发奖。1:N 以
        # Mission/startTrialExercise 的 armed 边界做重放/中止守卫（同一场
        # 的重复 end 不会再扣场）；1:1（total=1）沿用旧 trial_id 守卫
        # （trial_id=0 的宽容仅限 startTrial 未回写 trial_id 的异常档）。
        # 每场按会话内逐场行号发奖：首场 paid_row，第 k 场 paid_row+k-1。
        if sess is not None:
            paid_row, done_before, _left_before, total = sess
            row = max(1, min(TRIAL_MAX_ID, paid_row + done_before))
            pkg = _trial_reward_pkg(row, 1)
            if if_win and (total > 1 or cur in (0, paid_row)):
                _grant_package(d, pkg)
                voucher = _trial_voucher_of(row)
                # trial_id 是**会话游标**（本场行 +1），不是进度指针：
                # 低行重打时 max_trial 保持不动，两者可以不同（评审
                # 2026-10-27 的可接受口径，断言见 verify_plan2 item62：
                # max_trial=137 / trial_id=135）。发奖/进度都按会话行计算，
                # 客户端也只把 trial_id 当展示用，故不做强制同步。
                _trial_advance(d, 1, row=row)
                te["trial_id"] = str(max(1, min(TRIAL_MAX_ID, row + 1)))
                settled = True
            elif total > 1:
                # 1:N 会话里败局/被守卫拒绝的结算也消费了场次：推进 max_trial
                # 指针（不计 counter），避免下一次 startTrial 按 max_trial
                # 开局时重复奖励本行（含检查点 prize）。
                # 1:1（total=1）保持旧行为：败局不推进进度，下一次仍是同一行
                # （评审 2026-10-27：1:1 的败局/中止不得把 max_trial 推过当前行）。
                _trial_advance(d, 0, row=row, count_win=False)
        # 空闲态清理：没有推进游标且会话已经不存在（本次消费完最后一场/
        # 会话耗尽/本来就没有付费会话）→ 清掉演习占位。否则客户端下次
        # 冷启动会凭 trial_id/battle_team 直接恢复这场演习（2026-11-02 根因：
        # l1 残留 trial_id=131/battle_team=6，进图约 16s 判负，败局分支不清
        # trial_id → 无限重放 114 次）。胜利分支 trial_id=row+1 不受影响。
        cleared_note = ""
        if not settled and _trial_session_read(d) is None:
            old_tid = str(te.get("trial_id") or "0")
            old_team = str(te.get("battle_team") or "0")
            te["trial_id"] = "0"
            te["battle_team"] = "0"
            cleared_note = ("Mission/endTrialExercise 无付费会话可结算且未推进"
                            "游标，清 trial_id/battle_team（原 %s/%s）"
                            % (old_tid, old_team))
        # 生命/DPS 账本：battle_guns 按 gun_id 反查所属 team，镜像官方形状
        guns_life = {}
        guns_dps = {}
        for g in d.get("gun_with_user_info") or []:
            gid = str(g.get("id"))
            info = battle_guns.get(gid)
            if not isinstance(info, dict):
                continue
            tid = str(g.get("team_id") or "")
            try:
                life = int(info.get("life") or 0)
            except (TypeError, ValueError):
                life = 0
            try:
                dps = int(info.get("dps") or 0)
            except (TypeError, ValueError):
                dps = 0
            guns_life.setdefault(tid, {})[gid] = {"life": life}
            guns_dps.setdefault(tid, {})[gid] = {"dps": dps}
            g["life"] = str(life)
        te["guns_info"] = json.dumps(guns_life, ensure_ascii=False,
                                     sort_keys=True)
        te["guns_dps"] = json.dumps(guns_dps, ensure_ascii=False,
                                    sort_keys=True)
        te["last_battle_finish_time"] = str(state.now())
        denied = bool(if_win) and not settled
        return voucher, guns_life, guns_dps, denied, cleared_note

    result = _commit_action(apply, "Mission/endTrialExercise win=%s" % if_win)
    if isinstance(result, dict):
        return result
    voucher, guns_life, guns_dps, denied, cleared_note = result
    if denied:
        state.log_note("Mission/endTrialExercise win=1 无已开战付费场次"
                       "（未开局/本场未开战/已结算重放/已中止/场次耗尽/"
                       "trial_id 不符），未发奖未推进")
    if cleared_note:
        state.log_note(cleared_note)
    return {"reward_voucher": voucher,
            "guns_real_life": guns_life,
            "guns_dps": guns_dps}


@handler("Mission/abortTrial")
def mission_abort_trial(uid, req):
    """防御演习中止。body {"uid":…}。响应键集与 endTrialExercise 一致
    （SuccessJsonHandleData 0x27EEA18）：不发奖（reward_voucher=0）、
    回放当前生命/DPS 账本、trial_id 清 0（L1 官方空闲态就是 "0"）、
    「已付 bp 待结算」会话只消费当前已开战的那一场并清 armed（单队伍
    1:1 即整场结束；复数会话只损失当前这一场，中止后再补
    endTrialExercise 没有新的 startTrialExercise 则不发奖、不扣场）；
    中止也把 max_trial 推进到 max(当前, 该行+1)（不计 counter），
    避免下一次 startTrial 按 max_trial 开局时重复奖励本行。
    **1:1 会话例外**（评审 2026-10-27）：单队伍中止是「重打同一行」的
    既有行为，不推进 max_trial，保持旧档语义。"""

    def apply(d):
        te = _trial_exercise(d)
        _trial_user_id_fix(d)
        sess = _trial_session_consume(d)
        if sess is not None:
            paid_row, done_before, _left_before, total = sess
            row = max(1, min(TRIAL_MAX_ID, paid_row + done_before))
            # 1:N 中止消费了当前场：推进 max_trial 指针（不计 counter），
            # 防止下一次 startTrial 按 max_trial 开局时重复奖励本行；
            # 1:1 保持旧行为（不推进，下一次仍是同一行）。
            if total > 1:
                _trial_advance(d, 0, row=row, count_win=False)
        try:
            guns_life = json.loads(te.get("guns_info") or "{}")
        except (TypeError, ValueError):
            guns_life = {}
        try:
            guns_dps = json.loads(te.get("guns_dps") or "{}")
        except (TypeError, ValueError):
            guns_dps = {}
        if not isinstance(guns_life, dict):
            guns_life = {}
        if not isinstance(guns_dps, dict):
            guns_dps = {}
        te["trial_id"] = "0"
        return guns_life, guns_dps

    guns_life, guns_dps = state.mutate(apply, "Mission/abortTrial")
    return {"reward_voucher": 0,
            "guns_real_life": guns_life,
            "guns_dps": guns_dps}
