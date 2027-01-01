"""handlers.py 战场基础域原文搬运（源：server/handlers.py「战斗（M5.5g）」19383-19621、「随机地格」19622-20617、「友军（mission_ally_spots）」20618-20974、「机场刷敌（summon_enemy1）」20975-21330、「妖精/其它战场技能」26094-26498；段内混入的生涯任务进度域代码 26501-26975 未搬，留在原处）。"""
import hashlib
import json
import math
import os
import random
import re
import struct
import zipfile
import zlib
import time
from copy import deepcopy
from functools import wraps
from pathlib import Path
from uuid import uuid4

import state

from . import battle_field as field
from . import minigame_t2, zlsr_event
from .minigame_t2 import mission_handler as handler
from .common import l1, stc, _cache, _lock, _stc_objs, _fi_int, _mi_int, _game_config_int, _item_chunks, _prize_package, _quest_tick, BASE


# ---------------------------------------------------------------- 战斗（M5.5g）

# 当前战斗态（内存）。**故意不写 L1**：客户端的 GameData 解析器要求
# `mission_act_info` 是字典，写 list 会抛 "Instance of JsonData is not a
# dictionary" → 登录弹"账号数据异常,解析失败"（2026-10-03 实证）。
# 真正的 L1 形态待解；重启服务端会丢战斗态（本阶段可接受）。
#
# 行动点数（AP）账本口径（2026-10-03 逆向 + 实机；2026-10-04 上限口径修正）：
# - AP 存在 `MissionAction+0x3c`，对象 = `[[GameData]]+0xb8+0x3a8`；
# - **客户端不自己扣**：`DeploymentController::RequestMoveTeamHandle`(0x20bb104)
#   在 0x20bc394 处 `MissionAction.ap = json['ap'].ToInt()` —— 即**移动的响应里
#   必须带 `ap`**，否则 LitJson 取缺键 → 0，屏幕立刻变「行动点数 00」（实测踩过）。
# - 每步成本 = `DeploymentTeamController::BaseMoveNeedCostAp`(0x2300ed8) = 1
#   （`CurrentNeedCostApAll` 再叠加 buff 成本，普通梯队就是 1）。
# - **每回合上限 = 己方机场数 + 己方指挥部数 + 己方梯队数**（用户口径，2026-10-04）：
#   机场/指挥部 = 归属为我方(belong=1) 且 type∈{1,3,7} 的点位（STC 5002 的 type：
#   1=指挥部、3=机场、7=重型机场；`DeploymentController::CanDeploy`(0x20dc258)
#   实测这三类都是可部署点，各 +1）；梯队数 = 图上我方梯队条数（spot_act_info）。
#   归属初值取 STC belong 列（_battle_belong），队伍走上敌方/中立机场/指挥部
#   即改写（占领），下回合起算进上限——GFL 口径：AP 每回合**重置**为该上限，
#   不跨回合累积。
# - 旧的「恒定 2」只在拿不到地图点位表时兜底（BATTLE_AP_PER_TURN）。
BATTLE_AP_PER_TURN = 2
BATTLE_MOVE_COST = 1
# 计入 AP 上限的点位类型：1=指挥部 / 3=机场 / 7=重型机场（CanDeploy 0x20dc258 实证）
BATTLE_AP_SPOT_TYPES = (1, 3, 7)
_BATTLE = {"mission_id": 0, "spot_id": 0, "spot_act_info": [], "belong": None,
           "turn": 1, "ap": BATTLE_AP_PER_TURN, "seed": 0,
           # 已结算但客户端还没收到的占领点位（见 _settle_spot_capture）
           "pending_spot_change": [],
           # 规格 C：endTurn 已结算的回合号（迟到 teamMove 兜底判定）。
           "turn_ended": 0,
           # 支援限流账本：-1 = 本局还没算过（_apply_ally_set 会按 5016
           # 重新查）；mission_start 会写成本局的 support_available。
           "support_limit": -1, "support_team_ids": [], "support_result": {}}
_EMPTY_BATTLE = deepcopy(_BATTLE)
# 战斗态落盘：服务端重启（改代码/换清单）不该丢进行中的战斗——重启后按
# 同一份账本接着算 AP/回合。文件在 server/data/，纯运行时状态，可随时删。
_BATTLE_STATE_PATH = state._runtime_path(Path(__file__).resolve().parent.parent / "data" / "battle_state.json")

# 夜战「视野」闸门（2026-10-03 逆向结论，见 docs/M5.5_spotaction_breakthrough.md 续三）：
# 夜战图（specialType==Night）里 DeploymentSpotController::get_Show()(0x2859d04) 在战斗阶段
# 返回的就是 self.show(+0x171)，而 show 全二进制只有 set_Show(0x285d7a4) 一个写入点，
# 其唯一调用者是 DeploymentController::CheckSpotsShow(0x20dba70)，而后者只在
# DeploymentBackgroundController::RequestMissionCombinationHandle(0x2f8c440) 里被调用 ——
# 也就是「作战准备面板打开时」算一次。那一刻队伍还没落位（落位在部署阶段、startMission 之前），
# 可见集合为空 ⇒ 所有点位 show=false（运行时实测：24 个点位只有队伍所在机场 show=1）。
# 之后客户端不再重算，于是点相邻点位命中 `!get_Show()` 分支 → 提示
# 「夜战中非视野单位不可部署！」并把选中取消，队伍永远动不了。
# 绕过办法：把地图模式报成 Normal —— get_Show() 对 specialType != 1 恒返回 true。
# 代价：夜战专属逻辑（AnalysisNightEnemy 的夜战敌队创建、夜战材质/夜视渲染）随之关闭。
# 要恢复夜战：先找到「队伍落位后重算 CheckSpotsShow」的触发点（本 build 里没找到调用者）。
#
# 2026-10-04 定案：**默认按任务真实 special_type 下发**（STC 5016），夜战图走
# night_spots + night_enemy 分支——这是客户端建夜战敌队的唯一路径
# （敌队在 `Mission/startEnemyTurn` 里由 AnalysisNightEnemy(json,true) 创建，
# 实机验证 20/20 建出并显示；白天路径 CheckStartMissionEnemyData 要的
# GameData 点位字典实测为空，建不出敌队）。
# 旧绕过（恒定报 Normal）保留为 GF_DAY=1 排查开关。
NIGHT_VISION_BYPASS = os.environ.get("GF_DAY", "0") == "1"

# 地图点位表：mission_id -> [[spot_id, belong, type, route, enemy_team_id, package], ...]
# 来源 = 客户端 STC 表 5002（Cmd.StcSpot），由 tools/gen_map_spots.py 生成到
# server/data/map_spots.json（3,109 张图 / 61,294 个点位）。
# 表列口径（Cmd.StcSpot 字段序）：id / mission_id / type / special_eft / route /
# coordinator_x / coordinator_y / enemy_team_id / ally_team_id / belong /
# random_get / map_type / curve_control / active_cycle / durability / map_route /
# map_code / hostage_info / building_id / forbid_specialspot / map_num / package /
# auto_teleport / spot_effect / access_type / code。
# route 是邻接点位（逗号分隔），后面做移动合法性校验/自动战斗 AI 要用；
# enemy_team_id 是敌队配置 id（接 enemy_instance_info 时要用）。
_MAP_SPOTS_CACHE = None


def _map_spots(mid):
    """取某任务的全图点位；缺表时退回空（调用方兜底成「只给已知那一个点位」）。"""
    global _MAP_SPOTS_CACHE
    if _MAP_SPOTS_CACHE is None:
        try:
            with open(os.path.join(
                    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                    "data", "map_spots.json"), "r",
                    encoding="utf-8") as fh:
                _MAP_SPOTS_CACHE = json.load(fh)
        except Exception:  # noqa: BLE001 —— 缺文件/坏文件都不该让战斗挂掉
            _MAP_SPOTS_CACHE = {}
    return _MAP_SPOTS_CACHE.get(str(mid)) or []


# 建筑实例表：mission_id -> {spot_id: {building_id, spot, belong, defender}}。
# 由 tools/gen_mission_buildings.py 从官方 5002.building_id + 5015 生成到
# server/data/map_buildings.json（1,583 张图 / 7,790 个建筑实例）。
# 字段依据见该工具 docstring 与 ASSET_DIFF §3.3；运行时客户端
# MissionAction::ReadBuildingAction(0x2965DDC) + BuildingAction::SetData
# (0x2901F90) 只读 building_id/spot/belong/defender 四个 int。
# 开关（2026-10-28 起默认全开：数据全部来自官方 5002/5015，详见
# _building_info_enabled 的 docstring——旧的「只开 OPS20」默认会让 OPS62
# 等活动图 building_info 为空，CheckAnim NRE→部署黑屏）：
#   不设环境变量                        所有有 5002 建筑行的图都下发
#   GF_BUILDING_INFO=0                  全部关闭（回旧空对象）
#   GF_BUILDING_INFO_MISSIONS=11889,..  只对列出的 mission 生效（覆盖默认）
_MAP_BUILDINGS_CACHE = None
_MAP_BUILDINGS_MTIME = None
BUILDING_INFO_DEFAULT_MAPS = ("OPS20_Y",)


def _map_buildings_all():
    global _MAP_BUILDINGS_CACHE, _MAP_BUILDINGS_MTIME
    path = os.path.join(BASE, "data", "map_buildings.json")
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        return {}
    if _MAP_BUILDINGS_CACHE is None or _MAP_BUILDINGS_MTIME != mtime:
        try:
            with open(path, "r", encoding="utf-8") as fh:
                _MAP_BUILDINGS_CACHE = json.load(fh)
            _MAP_BUILDINGS_MTIME = mtime
        except (OSError, ValueError):
            return {}
    return _MAP_BUILDINGS_CACHE or {}


def _building_info_enabled(mid):
    """建筑下发开关（每次读环境变量，方便不重启灰度）。

    默认**开启**：数据只来自官方 5002.building_id + 5015（全部能在 5015
    找到，见 tools/gen_mission_buildings.py），没有建筑行的图自然回 {}。
    2026-10-28 实机（round_i3_16/17）：OPS62 战斗点部署地图全黑 +
    `BuildingAction.get_buildingInfo ← DeploymentSpotController.CheckBuild ←
    DeploymentBackgroundController.CreateSpots` NRE，而该 mission 在
    map_buildings.json 里有 3-21 个建筑实例——旧的“只开 OPS20_Y”默认把
    其余活动图压成空 building_info，是黑屏链的上游。活动/普通图都按
    5002 真值下发；同批灰域 5xxxxx 没有 5002 建筑行，仍回 {}。
      GF_BUILDING_INFO=0/off/false        全部关闭（回旧空对象）
      GF_BUILDING_INFO_MISSIONS=11889,..  只对列出的 mission 生效（覆盖默认）
    """
    mode = (os.environ.get("GF_BUILDING_INFO") or "").strip().lower()
    if mode in ("0", "off", "false"):
        return False
    only = (os.environ.get("GF_BUILDING_INFO_MISSIONS") or "").strip()
    if only:
        return str(mid) in {x.strip() for x in only.split(",") if x.strip()}
    return True


def _mission_buildings(mid):
    """该任务的建筑实例映射；未开启/无数据回 {}（旧图不受影响）。"""
    if not _building_info_enabled(mid):
        return {}
    if _battle_runtime_active(mid):
        return deepcopy(field.current(mid)["buildings"])
    rows = _map_buildings_all().get(str(mid)) or {}
    return {str(sid): dict(v) for sid, v in rows.items()}


# 5002 的额外列（special_eft / ally_team_id / random_get / active_cycle /
# forbid_specialspot / map_code / spot_effect / code / hostage_info），由
# tools/gen_mission_battle_tables.py 生成到 server/data/map_spots_extra.json。
# map_spots.json 保持旧 6 列格式不变，这里按需附加；缺文件时全空
# （不影响移动/敌队）。hostage_info（'hostage_id,hostage_hp'）是 5073
# 1404 saveHostage 的静态人质来源，见 _spot_hostage_fields/_map_hostages。
_MAP_SPOTS_EXTRA_CACHE = None
_MAP_SPOTS_EXTRA_MTIME = None


def _map_spots_extra_all():
    global _MAP_SPOTS_EXTRA_CACHE, _MAP_SPOTS_EXTRA_MTIME
    path = os.path.join(BASE, "data", "map_spots_extra.json")
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        return {}
    if _MAP_SPOTS_EXTRA_CACHE is None or _MAP_SPOTS_EXTRA_MTIME != mtime:
        try:
            with open(path, "r", encoding="utf-8") as fh:
                _MAP_SPOTS_EXTRA_CACHE = json.load(fh)
            _MAP_SPOTS_EXTRA_MTIME = mtime
        except (OSError, ValueError):
            return {}
    return _MAP_SPOTS_EXTRA_CACHE or {}


def _map_spot_extras(mid):
    """mission_id -> {spot_id(str): {special_eft, spot_effect, ...}}。"""
    return _map_spots_extra_all().get(str(mid)) or {}


def _map_spot_extra(mid, spot_id):
    return _map_spot_extras(mid).get(str(spot_id)) or {}


def _parse_hostage_info(raw):
    """5002.hostage_info（'hostage_id,hostage_hp'，如 '9111,1'/'5,1'）→
    (hostage_id, hostage_hp)。空值/坏值回 (0, 0)。

    依据：5002 列序（tools/gen_mission_battle_tables.py）第 17 列
    hostage_info；客户端 spot_act_info 行读 hostage_id/hostage_hp/
    hostage_max_hp（_enemy_spot_rows docstring 的 CheckStartMissionEnemyData
    读点）。旧实现 map_spots.json 只投影 6 列，hostage_info 全丢，
    导致 1404 saveHostage 条件在客户端/服务端都没有人质数据。
    """
    parts = [p.strip() for p in str(raw or "").replace("|", ",").split(",")]
    if not parts or not parts[0].isdigit() or int(parts[0]) <= 0:
        return 0, 0
    hid = int(parts[0])
    try:
        hp = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 1
    except (TypeError, ValueError):
        hp = 1
    return hid, max(1, hp)


def _spot_hostage_fields(mid, spot_id):
    """spot_act_info 行的人质三键（无 static hostage_info 时全 0）。"""
    hid, hp = _parse_hostage_info(
        _map_spot_extra(mid, spot_id).get("hostage_info"))
    return {"hostage_id": hid, "hostage_hp": hp if hid else 0,
            "hostage_max_hp": hp if hid else 0}


def _map_hostages(mid):
    """mission_id -> {spot_id: hostage_id}（来自 5002.hostage_info）。"""
    out = {}
    for sid, extra in _map_spot_extras(mid).items():
        hid, _hp = _parse_hostage_info((extra or {}).get("hostage_info"))
        if hid:
            try:
                out[int(sid)] = hid
            except (TypeError, ValueError):
                continue
    return out


def _spot_if_random(mid, spot_id):
    """5002.random_get（随机地格标志）：extra 里是 1 才回 1，否则 0。

    旧实现把 `if_random` 恒写 0，客户端因此从不触发随机地格事件。
    真源见 map_spots_extra.json（同 spot 也带 ally_team_id，供预设友军
    使用；但随机事件本身与友军无关，见下方「随机地格」注释）。
    """
    try:
        return 1 if int(_map_spot_extra(mid, spot_id).get("random_get") or 0) else 0
    except (TypeError, ValueError):
        return 0


# ---------------------------------------------------------------- 随机地格
# 客户端不掷骰（2026-10-23 运行时反汇编）：
#   `DeploymentController::RequestMoveTeamHandle`(0x20bb104) 把 teamMove 响应的
#   JsonData 原样交给 `DeploymentController::AddPlayRendomPerformance`
#   (0x20bd070；调用点 0x20bc7d8 mov x1,x20 / 0x20bc7dc bl)，后者按**根对象键**
#   建面板：mp/ammo/mre/part → type 0/1/2/3（值写 parameter），enemy_team_id →
#   type 11（值写 parameter）；面板 Play(0x26f03dc) 只做文字/图片展示，没有 RNG。
#   OnClick(0x26e8440) 对四项资源做 `current + parameter`，只改客户端本地
#   UserInfo（set_mp 0x37808cc / set_ammo 0x3780b7c / set_mre 0x3780a24 /
#   set_part 0x3780cd4，无任何 Request/HTTP），所以落账必须由服务端在同一个
#   teamMove 响应里完成，否则重登/换设备就丢。
#   战斗随机点（5002.enemy_team_id 非 0，如 mission 11 spot 153 = 29）由
#   OnClick case11 写 checkSpotAction+0x24 后调 CheckBattle；服务端只要保证
#   响应里的 enemy_team_id 与 startMission 的敌队行（_spot_act_rows）一致。
#
# 随机地格与友军无关：旧实现的 skip_random 是为了等客户端弹 Friend/teamGuns
# 面板，该耦合已证伪并移除（随机点照常占领、响应照常带 new_spot_change）。
RANDOM_EVENT_ENABLED = os.environ.get("GF_RANDOM_EVENT", "1") != "0"
RANDOM_EVENT_RES_KEYS = ("mp", "ammo", "mre", "part")
RANDOM_EVENT_RES_MIN = 5
RANDOM_EVENT_RES_MAX = 20
RANDOM_EVENT_SEED_FALLBACK = 20261003


def _battle_seed():
    """本场战斗种子（mission_start 每局新取）；无账本/坏值时回退常量。

    只读 _BATTLE：响应/点位行里的 seed 必须与随机地格派生的种子同源，
    不能在响应构造处各自写死。
    """
    try:
        return int(_BATTLE.get("seed") or RANDOM_EVENT_SEED_FALLBACK)
    except (TypeError, ValueError):
        return RANDOM_EVENT_SEED_FALLBACK


def _map_spot_enemy_team(mid, spot_id):
    """5002.enemy_team_id（静态列）；缺表/缺行回 0。"""
    try:
        sid = int(spot_id or 0)
    except (TypeError, ValueError):
        return 0
    for row in _map_spots(mid):
        try:
            if int(row[0]) == sid:
                return int(row[4] or 0)
        except (IndexError, TypeError, ValueError):
            continue
    return 0


def _random_event_for_spot(mid, spot_id, seed):
    """随机地格结果（纯函数，可测）：同 (mid, spot_id, seed) 恒返回同一 dict。

    返回 None = 该点不是随机地格；{"enemy_team_id": N} = 战斗随机点；
    否则 {四项资源之一: 正数 int}（5..20，客户端 OnClick 做 current+delta；
    随机地格只有正收益，旧的负值分支已移除）。
    用 sha256(seed:mission:spot) 派生，不依赖全局 random 状态，重放/重启后一致。
    """
    try:
        mid = int(mid or 0)
        spot_id = int(spot_id or 0)
        seed = int(seed or RANDOM_EVENT_SEED_FALLBACK)
    except (TypeError, ValueError):
        return None
    if not spot_id or not _spot_if_random(mid, spot_id):
        return None
    eteam = _map_spot_enemy_team(mid, spot_id)
    if eteam:
        return {"enemy_team_id": eteam}
    digest = hashlib.sha256(
        ("%d:%d:%d" % (seed, mid, spot_id)).encode("ascii")).digest()
    roll = int.from_bytes(digest[:8], "big")
    key = RANDOM_EVENT_RES_KEYS[roll % len(RANDOM_EVENT_RES_KEYS)]
    span = RANDOM_EVENT_RES_MAX - RANDOM_EVENT_RES_MIN + 1
    amount = RANDOM_EVENT_RES_MIN + (roll >> 8) % span
    return {key: amount}


def _spot_runtime_enemy_team(spot_id):
    """运行时 spot_act_info 里该点的 enemy_team_id；没有行回 None。

    战斗随机点打赢后 battleFinish 会把该行 enemy_team_id 清零；用它区分
    「还没打/打输了」与「已击破」，避免打完后重复弹战斗。
    """
    try:
        sid = int(spot_id or 0)
    except (TypeError, ValueError):
        return None
    for row in _BATTLE.get("spot_act_info") or []:
        if int(row.get("spot_id") or 0) == sid:
            try:
                return int(row.get("enemy_team_id") or 0)
            except (TypeError, ValueError):
                return 0
    return None


def _random_event_for_move(mid, frm, to, pid):
    """teamMove 落点随机事件：返回 (幂等键, 事件 dict) 或 (None, None)。

    幂等键 (mission:spot:team) 只对资源事件记账：客户端 OnClick 没有回执，
    teamMove 重试/断线重放若再次扣款就是凭空损失。战斗事件不记 done——
    打输后（敌方行还在）还要能再触发，打赢后运行时行已清零，自然不再触发。
    """
    if not RANDOM_EVENT_ENABLED:
        return None, None
    try:
        mid = int(mid or 0)
        frm = int(frm or 0)
        to = int(to or 0)
        pid = int(pid or 0)
    except (TypeError, ValueError):
        return None, None
    if not to or frm == to:
        return None, None
    key = "%s:%s:%s" % (mid, to, pid)
    done = _BATTLE.setdefault("random_events_done", {})
    if key in done:
        return None, None
    ev = _random_event_for_spot(
        mid, to, int(_BATTLE.get("seed") or RANDOM_EVENT_SEED_FALLBACK))
    if not ev:
        return None, None
    if "enemy_team_id" in ev:
        runtime = _spot_runtime_enemy_team(to)
        if runtime is not None and not runtime:
            return None, None
        return key, ev
    done[key] = dict(ev)
    return key, ev


def _apply_random_event_wallet(mid, spot_id, pid, ev, d=None):
    """把资源事件写 L1（user_info + explore_info），返回实际增量 dict。

    落账口径 = state.add_wallet（state.py:89）：客户端顶栏/扣款钱包从
    explore_info 重建，只写 user_info 会在下次登录被覆盖。
    d=None 时自带 state.mutate（teamMove 路径原口径）；传入 d 时**就地**
    落账（调用方已在 state.mutate 闭包里——嵌套 mutate 会读盘上旧快照、
    外层保存时把内层改动覆盖掉，模拟作战扫荡必须走这个分支）。
    """
    kv = {}
    for key in RANDOM_EVENT_RES_KEYS:
        if key in (ev or {}):
            try:
                val = int(ev[key])
            except (TypeError, ValueError):
                continue
            # 正常路径 _random_event_for_spot 只产正数；旧账本/异常事件里
            # 的负值一律按 0 处理，避免随机地格再出现负收益。
            kv[key] = max(0, val)
    if not kv:
        return {}
    note = ("randomEvent mission=%s spot=%s team=%s %s"
            % (mid, spot_id, pid, json.dumps(kv, ensure_ascii=False,
                                             sort_keys=True)))
    if d is not None:
        state.add_wallet(d, **kv)
    else:
        state.mutate(lambda x: state.add_wallet(x, **kv), note)
    return kv


def _route_ids(text):
    out = []
    for part in str(text or "").split(","):
        part = part.strip()
        if part.isdigit():
            out.append(int(part))
    return out


def _map_spot_routes(mid):
    """spot_id -> 邻接 spot_id 集合（STC 5002 route 列）。"""
    routes = {}
    for sid, _bel, _typ, route, _enemy, _pkg in _map_spots(mid):
        routes[int(sid)] = set(_route_ids(route))
    if not routes:
        # 缺预生成地图时仍以同版 5002 原始出边为准。
        routes = {s: set(_route_ids(row[4])) for s, row in field._table(5002).get(mid, {}).items()}
    return routes


def _route_reachable(routes, start, target):
    """沿 5002 route 邻接做 BFS：start 能否到达 target（同点视为可达）。"""
    try:
        start = int(start)
        target = int(target)
    except (TypeError, ValueError):
        return False
    if start == target:
        return True
    if start not in routes:
        return False
    seen = {start}
    queue = [start]
    while queue:
        cur = queue.pop(0)
        for nxt in routes.get(cur) or []:
            if nxt in seen:
                continue
            if nxt == target:
                return True
            seen.add(nxt)
            queue.append(nxt)
    return False


def _route_next_hop(routes, start, targets, blocked=(), *, max_steps=None, rng=None):
    """沿 route 邻接 BFS 到最近 target，返回从 start 出发的**第一跳**；无路回 0。

    blocked 里的点不作为中转/终点（例如当前敌占点）。targets 为空或
    start 不在图里返回 0。max_steps 限制到目标的总边数，默认不限。
    """
    try:
        start = int(start)
    except (TypeError, ValueError):
        return 0
    if start not in routes:
        return 0
    blocked = {int(x) for x in blocked or ()}
    goals = set()
    for t in targets or ():
        try:
            t = int(t)
        except (TypeError, ValueError):
            continue
        if t != start and t not in blocked:
            goals.add(t)
    if not goals:
        return 0
    parent = {start: 0}
    queue = [(start, 0)]
    nearest = []
    while queue:
        cur, depth = queue.pop(0)
        if max_steps is not None and depth >= max_steps:
            break
        for nxt in sorted(routes.get(cur) or []):
            if nxt in parent or nxt in blocked:
                continue
            parent[nxt] = cur
            if nxt in goals:
                if rng is not None:
                    # 扩张在最近一层的可达目标间等概率抽取，不按路径数加权。
                    nearest.append(nxt)
                    max_steps = depth + 1
                    continue
                hop = nxt
                while parent[hop] not in (0, start):
                    hop = parent[hop]
                return hop if parent[hop] == start else 0
            queue.append((nxt, depth + 1))
    if nearest:
        hop = rng.choice(nearest)
        while parent[hop] != start:
            hop = parent[hop]
        return hop
    return 0


# 任务 special_type 表：mission_id -> special_type（1=夜战）。
# **真源 = STC 5016 的 special_type 列**（列名见 _table_meta.json，0-based 索引 8）。
# server/data/mission_special.json 是早期 tools/gen_mission_special.py 的派生物，
# 已过期（实测 125/131 误报为 1，全表 2 处不一致，夜战数 1142 vs 1140）。
# 现在优先读 5016；只有 5016 缺行/缺列时才退回旧 JSON。
_MISSION_SPECIAL_CACHE = None


def _mission_special_type(mid):
    """任务的 special_type（1=Night）。5016 真值优先，旧派生物仅兜底。"""
    row = _mission_index().get(str(mid))
    if row is not None:
        try:
            return int(row.get("special_type") or 0)
        except (TypeError, ValueError):
            pass
    global _MISSION_SPECIAL_CACHE
    if _MISSION_SPECIAL_CACHE is None:
        try:
            with open(os.path.join(BASE, "data", "mission_special.json"),
                      "r", encoding="utf-8") as fh:
                _MISSION_SPECIAL_CACHE = json.load(fh)
        except Exception:  # noqa: BLE001
            _MISSION_SPECIAL_CACHE = {}
    try:
        return int(_MISSION_SPECIAL_CACHE.get(str(mid)) or 0)
    except (TypeError, ValueError):
        return 0


def _mission_enemy_ai_type(mid):
    """5016.enemy_ai_type（关卡级默认敌方 AI；0-based 列 14）。

    真源优先 `_mission_index()`（列名 enemy_ai_type，见
    data/stc/_table_meta.json 5016.columns）；索引缺该列/缺行时按 STC 5016
    原始行第 14 列兜底。缺省/异常返回 0（调用方按「不动」处理）。
    全表值域：4/2/1/-1/3；-1 由 `_effective_enemy_ai` 归一为 2=随机
    （2026-12-21 用户定案：-1 图标同 ai_random，按随机定）。
    """
    try:
        mid = int(mid or 0)
    except (TypeError, ValueError):
        return 0
    if not mid:
        return 0
    row = None
    try:
        idx = _mission_index()
        if isinstance(idx, dict):
            row = idx.get(str(mid))
    except Exception:  # noqa: BLE001 —— 索引异常只影响默认值，按缺省 0
        row = None
    if isinstance(row, dict) and "enemy_ai_type" in row:
        try:
            return int(row.get("enemy_ai_type") or 0)
        except (TypeError, ValueError):
            return 0
    for r in _stc_objs("5016"):
        try:
            if str(r[0]) == str(mid):
                return int(r[14] or 0)
        except (IndexError, KeyError, TypeError, ValueError):
            continue
    return 0


def _battle_spot_act():
    return _BATTLE.get("spot_act_info") or []


def _battle_belong(*, write=True):
    """运行时点位归属 {spot_id: belong}（1=我方 / 2=敌方 / 3=中立）。

    初值 = STC 5002 的 belong 列，**再用本场 spot_act_info 里「有己方单位」
    的行覆盖为 1**（占领/合围之后由 `_settle_spot_capture` /
    `_settle_surround` 继续改写）。补这一步的原因：部署阶段
    `_BATTLE["belong"]` 被清成 None，首次取用时只读静态列；若部署点位在
    5002 里标的是中立(3)/敌方(2)，夜战图下发的 night_spots 会把**己方梯队
    站着的格子**画成白/红（`AnalysisNightSpots` 是夜战唯一重画通道，读的就是
    本表）。白天图的 spot_act_info 行自带 belong=1 能掩盖这个缺陷，夜战图不行。
    """
    bel = _BATTLE.get("belong")
    if not isinstance(bel, dict):
        bel = {}
        for sid, b, _typ, _route, _enemy, _pkg in _map_spots(_BATTLE.get("mission_id") or 0):
            bel[int(sid)] = int(b)
        # 部署/增援后 spot_act_info 里带己方单位（梯队/铁血/机甲）的点位
        # 归属必为我方；只覆盖这三个字段，友军(ally_instance_ids) 不算
        # 玩家占领（见 `_move_ally_spot_row` 的 ally_captured_spots 口径）。
        rows = _BATTLE.get("spot_act_info")
        for row in rows if isinstance(rows, list) else ():
            if not isinstance(row, dict):
                continue
            try:
                sid = int(row.get("spot_id") or 0)
                friendly = any(int(row.get(k) or 0) for k in _BATTLE_PERSON_FIELDS)
            except (TypeError, ValueError, OverflowError):
                continue
            if sid and friendly:
                bel[sid] = 1
        if write:
            _BATTLE["belong"] = bel
    else:
        # 恢复态键类型归一（2026-11-24 第 8 轮）：服务端重启后
        # `_load_battle_state` 从 battle_state.json 恢复，
        # **JSON 对象的键必然是字符串**（"1348"），而本模块全部用 int 键
        # 读写（`bel.get(int(sid))` / `bel[int(sid)] = 1`）。不归一会出现：
        #   (a) `_night_spots` 的 `bel_runtime.get(int(sid), 静态列)` 全 miss
        #       → 已占领点位被按 5002 静态值重画（1-1 的 1348 静态 belong=3，
        #       占领后回退成中立白格）；
        #   (b) `_settle_surround` 的 norm 全取 0→3，合围条件永不成立
        #       （1-1 的 1351 应被我方 1348/1352 合围，回合 3 内无法实现）；
        #   (c) 重启后 settle 写 int 键、恢复值仍是字符串键，同一点两套归属。
        # 恢复后的内存态只能有**唯一形态**（int 键）。
        # 归一规则 = 按插入序覆盖：字符串键是恢复值、int 键是恢复后新写入的
        # 运行时变化，后者必须胜出（dict 保序，后写覆盖前写）。幂等。
        fixed = {}
        dirty = False
        for k, v in bel.items():
            try:
                norm_k = int(k)
                norm_v = int(v)
            except (TypeError, ValueError):
                dirty = True
                continue
            if not isinstance(k, int):
                dirty = True
            fixed[norm_k] = norm_v
        if dirty:
            bel = fixed
            if write:
                _BATTLE["belong"] = fixed
                print("[battle] belong keys normalized to int (%d spots)"
                      % len(fixed), flush=True)
    return bel


def _battle_ap_max():
    """本回合 AP 上限 = 己方机场 + 己方指挥部 + 己方梯队（口径见上方注释）。

    拿不到地图点位表时退回 BATTLE_AP_PER_TURN（旧口径），保证战斗还能打。
    """
    mid = _BATTLE.get("mission_id")
    spots = _map_spots(mid) if mid else []
    if not spots:
        return BATTLE_AP_PER_TURN
    bel = _battle_belong()
    n = 0
    for sid, b, typ, _route, _enemy, _pkg in spots:
        if int(typ) in BATTLE_AP_SPOT_TYPES and int(bel.get(int(sid), int(b))) == 1:
            n += 1
    for row in _battle_spot_act():
        if int(row.get("team_id") or 0):
            n += 1
    return n if n > 0 else BATTLE_AP_PER_TURN


def _battle_capture(spot_id):
    """队伍走上敌方/中立机场或指挥部即占领（GFL 口径：走到即换归属）。

    只改运行时归属表；AP 上限在**下回合开始**时按新归属重算（不即时加）。

    目标点位上**还有守军**（任一行 enemy_team_id 非 0）时不占领：归属留原值、
    不写 captured_spots。走到敌方指挥部 ≠ 占领指挥部 —— 归属由清敌后的
    battleFinish/endTurn 走 `_settle_spot_capture` 落定；否则队伍一踩上去就
    被记成「已占领」，胜利判定会变成「到达 HQ 就胜利」。

    自 2026-11-22 起全部调用点已移除，占领统一在 Mission/endTurn 结算（用户口径：驻守≠占领）。
    """
    mid = _BATTLE.get("mission_id")
    if not mid or not spot_id:
        return
    for row in _BATTLE.get("spot_act_info") or []:
        if (int(row.get("spot_id") or 0) == int(spot_id)
                and int(row.get("enemy_team_id") or 0)):
            print("[battle] capture skipped spot %s (garrison remains)"
                  % spot_id, flush=True)
            return
    for sid, b, typ, _route, _enemy, _pkg in _map_spots(mid):
        if int(sid) != int(spot_id):
            continue
        if int(typ) in BATTLE_AP_SPOT_TYPES:
            bel = _battle_belong()
            if int(bel.get(int(sid), int(b))) != 1:
                bel[int(sid)] = 1
                # 记下「本场战斗中占领」的点位：win_spot 判定只认这个
                # （否则初始 belong=1 的 4 张图会在第一回合白送胜利）。
                captured = _BATTLE.setdefault("captured_spots", [])
                if int(sid) not in captured:
                    captured.append(int(sid))
                print("[battle] captured spot %s (type=%s)" % (sid, typ), flush=True)
        return


# 点位行上的己方单位字段（占领判定用；ally_instance_ids 另算）。
_BATTLE_PERSON_FIELDS = ("team_id", "sangvis_team_id", "vehicle_with_user_id")


def _spot_has_friendly_units(row):
    """点位行是否有己方单位（梯队 / 铁血 / 机甲 / 友军实例）。"""
    return bool(_spot_person_fields(row) or row.get("ally_instance_ids"))


def _spot_has_friendly_residents(row):
    """行保留/血量投影用；同行小队并不因此取得占领权。"""
    return _spot_has_friendly_units(row) or bool(row.get("squad_instance_ids"))


def _spot_person_fields(row):
    return [key for key in _BATTLE_PERSON_FIELDS if int(row.get(key) or 0) > 0]


def _unit_spot_health(row):
    units = _spot_person_fields(row)
    health = row.get("unit_hp_percent")
    if isinstance(health, dict):
        return {key: health[key] for key in units if key in health}
    if "resident_hp_projection" in row:
        return {}
    if (len(units) == 1 and not _spot_has_enemy_units(row)
            and not row.get("ally_instance_ids") and not row.get("squad_instance_ids")):
        return {units[0]: row.get("hp_percent") or 0.0}
    return {}


def _project_unit_spot_health(row, health, shared=None):
    """保存己方单位的独立血量；没有敌人时可投影回原有共享字段。"""
    units = _spot_person_fields(row)
    health = {key: health[key] for key in units if key in health}
    enemy = _spot_has_enemy_units(row)
    residents = bool(units or row.get("ally_instance_ids") or row.get("squad_instance_ids"))
    lost_projection = not residents and row.pop("resident_hp_projection", None) is not None
    projection = row.get("resident_hp_projection")
    mixed = (enemy or projection is not None or row.get("ally_instance_ids")
             or row.get("squad_instance_ids") or len(units) > 1)
    if health and mixed:
        row["unit_hp_percent"] = health
    else:
        row.pop("unit_hp_percent", None)
    if projection is not None:
        row["hp_percent"] = projection
    elif enemy and lost_projection:
        row["hp_percent"] = row.get("enemy_hp_percent", 0.0)
    elif not enemy:
        if health and (not mixed or shared is None):
            row["hp_percent"] = next(iter(health.values()))
        elif shared is not None:
            row["hp_percent"] = shared


def _swap_spot_teams(src, dst):
    src_hp, dst_hp = _unit_spot_health(src), _unit_spot_health(dst)
    src_team_hp, dst_team_hp = src_hp.pop("team_id", None), dst_hp.pop("team_id", None)
    if dst_team_hp is not None:
        src_hp["team_id"] = dst_team_hp
    if src_team_hp is not None:
        dst_hp["team_id"] = src_team_hp
    src["team_id"], dst["team_id"] = dst["team_id"], src["team_id"]
    for row, health in ((src, src_hp), (dst, dst_hp)):
        # 混编行的共享血量可能属于留守单位，不能拿换入梯队的血量覆盖它。
        # 换入梯队仅携带已知的独立血量（上方）；不能从该投影反推。
        has_resident = (any(key != "team_id" for key in _spot_person_fields(row))
                        or row.get("ally_instance_ids") or row.get("squad_instance_ids"))
        shared = row.get("hp_percent") if has_resident else 0.0
        _project_unit_spot_health(row, health, shared=shared)


def _merge_spot_row_into(dst, src):
    """把同点位的第二行并入 dst（队伍/敌/空行），列表键取并集。"""
    resident_health = _unit_spot_health(dst)
    incoming_health = _unit_spot_health(src)
    enemy_src = dst if _spot_has_enemy_units(dst) else src if _spot_has_enemy_units(src) else None
    if enemy_src is not None:
        enemy_hp = enemy_src.get("enemy_hp_percent", 0.0)
        enemy_shared = (enemy_hp if "resident_hp_projection" in enemy_src
                        else enemy_src.get("hp_percent", enemy_hp))
        if enemy_src is dst:
            iid = state._int_or_zero(dst.get('enemy_instance_id'))
            same_enemy = iid > 0 and iid == state._int_or_zero(src.get('enemy_instance_id'))
            if same_enemy and not _valid_enemy_hp(enemy_hp):
                backup = src.get('enemy_hp_percent')
                if _valid_enemy_hp(backup):
                    enemy_hp = backup
                    if not _valid_enemy_hp(enemy_shared) and not _spot_has_friendly_residents(dst):
                        enemy_shared = backup
    friendly_shared = dst.get("hp_percent") if _spot_has_friendly_residents(dst) else src.get("hp_percent")
    for key in _BATTLE_PERSON_FIELDS:
        resident = int(dst.get(key) or 0)
        incoming = int(src.get(key) or 0)
        if not resident and incoming:
            dst[key] = incoming
        elif resident != incoming:
            incoming_health.pop(key, None)
    for key in ("ally_instance_ids", "squad_instance_ids"):
        cur = list(dst.get(key) or [])
        for x in src.get(key) or []:
            if x not in cur:
                cur.append(x)
        dst[key] = cur
    # 目标点无敌时整体搬入同一个实例，不能用另一行的行动比例抬高残血。
    owner = dst if dst.get("enemy_team_id") else src
    if owner is src and src.get("enemy_team_id"):
        for key in _ENEMY_ROW_FIELDS:
            if key in src:
                dst[key] = src[key]
    if dst.get("enemy_team_id"):
        dst["hp_percent"] = dst["enemy_hp_percent"] = _enemy_row_hp_percent(owner)
    for key in ("hostage_id", "hostage_hp", "hostage_max_hp"):
        if not dst.get(key) and src.get(key):
            dst[key] = src[key]
    for key, v in src.items():
        if key in ("unit_hp_percent", "enemy_hp_percent", "hp_percent") or key in dst or v in (None, "", 0, 0.0, False):
            continue
        dst[key] = v
    if enemy_src is not None:
        dst["enemy_hp_percent"] = enemy_hp
        dst["hp_percent"] = dst.get("resident_hp_projection", enemy_shared)
    _project_unit_spot_health(dst, {**incoming_health, **resident_health}, shared=friendly_shared)
    # belong：任一行是我方就取 1（最终归属由 _settle_spot_capture 落定）。
    if _spot_row_belong(src.get("belong")) == 1:
        dst["belong"] = 1
    return dst


def _merge_spot_rows(rows):
    """按 spot_id 合并重复行（原地改 rows 并返回）。

    同点有**不同**己方单位（极端情况）时保留独立行；队伍行 + 敌行 /
    队伍行 + 空行则合并为一行，避免同点两行（计划 3.3）。
    """
    out = []
    first = {}
    for row in rows:
        try:
            sid = int(row.get("spot_id") or 0)
        except (TypeError, ValueError):
            sid = 0
        if not sid:
            out.append(row)
            continue
        cur = first.get(sid)
        if cur is None:
            first[sid] = row
            out.append(row)
            continue
        conflict = (cur.get("enemy_team_id") and row.get("enemy_team_id")
                    and (cur.get("enemy_instance_id"), cur["enemy_team_id"])
                    != (row.get("enemy_instance_id"), row["enemy_team_id"]))
        for key in _BATTLE_PERSON_FIELDS:
            a = int(cur.get(key) or 0)
            b = int(row.get(key) or 0)
            if a and b and a != b:
                conflict = True
                break
        if conflict:
            out.append(row)
            continue
        _merge_spot_row_into(cur, row)
    rows[:] = out
    return rows


def _move_person_spot(rows, person_key, pid, frm, to):
    """只移动选中的主战队。重装、友军、地块属性与其他守军留在原位。

    尽量复用目标点位行并保留独立血量投影；实际战场行同步 PR5 的实例/点位
    跟踪表（team_spots / sangvis_spots / vehicle_spots / ally_instances）。
    """
    pid = int(pid or 0)
    frm = int(frm or 0)
    to = int(to or 0)
    if not pid or not to:
        return False
    src = None
    for row in rows:
        if (int(row.get("spot_id") or 0) == frm
                and int(row.get(person_key) or 0) == pid):
            src = row
            break
    if src is None:
        return False
    if frm == to:
        # 原地「移动」（客户端不该发，但别在这里凭空多出一行同点位空行）。
        src["spot_id"] = to
        src["belong"] = _spot_row_belong(
            (_battle_belong() or {}).get(to, 0))
        return True
    dst = next((r for r in rows if int(r.get("spot_id") or 0) == to
                and int(r.get(person_key) or 0) == pid), None)
    if dst is None:
        dst = next((r for r in rows if int(r.get("spot_id") or 0) == to
                    and not int(r.get(person_key) or 0)), None)
    if dst is None:
        # 同类型的其他队已占一行，或夜战目标尚无点位行：新建独立行，
        # 不能复用/覆盖同点其它梯队或守军行。
        dst = _ensure_spot_row(rows, {}, to)
        dst["belong"] = _spot_row_belong(
            (_battle_belong() or {}).get(to, dst.get("belong")))
    source_health = _unit_spot_health(src)
    dest_health = _unit_spot_health(dst)
    tracked = person_key in source_health
    moving_hp = source_health.pop(person_key, 0.0)
    occupied = _spot_has_enemy_units(dst) or _spot_has_friendly_residents(dst)
    if tracked:
        dest_health[person_key] = moving_hp
    else:
        dest_health.pop(person_key, None)
    dst[person_key] = pid
    src[person_key] = 0
    _project_unit_spot_health(dst, dest_health,
                              shared=dst.get("hp_percent") if occupied else 0.0)
    src_shared = None if tracked else src.get("hp_percent")
    if not _spot_has_friendly_residents(src) and (tracked or "hp_percent" in src):
        src_shared = 0.0
    _project_unit_spot_health(src, source_health, shared=src_shared)
    if rows is _battle_spot_act():
        if person_key == "team_id":
            _BATTLE.setdefault("team_spots", {})[str(pid)] = to
        for name in {"ally_instance_id": ("ally_instances", "mission_ally_spots"),
                     "squad_instance_id": ("squad_spots",),
                     "sangvis_team_id": ("sangvis_spots",),
                     "vehicle_with_user_id": ("vehicle_spots",)}.get(person_key, ()):
            for row in _BATTLE.get(name) or []:
                if _fi_int(row.get(person_key) or row.get("team_id")
                           or row.get("id")) == pid:
                    row["spot_id"] = to
    return True


def _battle_settle_log(event, mid, endpoint, spots=None, result=""):
    """T0 可观测性：把进关/占领/合围/判胜/判负追加到 logs/battle_settle.log。

    格式（工作流 T0 契约，tools/battle_evidence.py 按此解析）：
      [YYYY-MM-DD HH:MM:SS] event=start|capture|surround|win|lose|enemy_move|enemy_capture
      mid=N turn=T endpoint=<触发端点> spots=[点位…] result=<结果/原因>
    只写文件、不改任何战斗状态；任何异常都被吞掉且只打一行 print，绝不影响
    业务（日志失败不能打断回合）。
    """
    try:
        if spots is None:
            spots = []
        norm = []
        for sid in spots:
            try:
                norm.append(int(sid))
            except (TypeError, ValueError):
                continue
        spots_text = "[" + ",".join(str(s) for s in norm) + "]"
        result_text = str(result if result not in (None, "") else "-")
        # key=value 解析按空白分词，result 里的空格换成下划线。
        result_text = "_".join(result_text.split())
        line = ("[%s] event=%s mid=%s turn=%s endpoint=%s spots=%s result=%s\n"
                % (time.strftime("%Y-%m-%d %H:%M:%S"), str(event),
                   int(mid or 0), int(_BATTLE.get("turn") or 0),
                   str(endpoint or "-"), spots_text, result_text))
        log_dir = os.path.join("logs")
        try:
            os.makedirs(log_dir, exist_ok=True)
        except OSError:
            pass
        with open(os.path.join(log_dir, "battle_settle.log"), "a",
                  encoding="utf-8") as fh:
            fh.write(line)
    except Exception as _e:  # noqa: BLE001 —— 观测日志失败不阻断战斗
        print("[battle] settle log error: %s" % _e, flush=True)


def _capture_candidates(mid=None, rows=None):
    """「回合结束会占领」的点位候选：[(sid, old_belong, row)]（只算不改）。

    条件与 _settle_spot_capture 完全一致：有己方单位、无敌军守军、
    belong 不是 99/100。`_settle_spot_capture` 传真实 rows（merge 后落账）；
    `_note_pending_surround` 传 rows 副本，只做投影，不动真实行。
    """
    mid = int(mid or _BATTLE.get("mission_id") or 0)
    if rows is None:
        rows = _BATTLE.get("spot_act_info") or []
    if not rows:
        return []
    bel = _battle_belong(write=False)
    guarded = set()
    for row in rows:
        try:
            sid = int(row.get("spot_id") or 0)
        except (TypeError, ValueError):
            continue
        if sid and (_spot_has_enemy_units(row)
                    or _spot_row_belong(row.get("belong")) in (99, 100)
                    or _spot_row_belong(bel.get(sid)) in (99, 100)):
            guarded.add(sid)
    _merge_spot_rows(rows)
    hostile = _hostile_npc_ids(mid)
    friendly = {}
    for row in rows:
        try:
            sid = int(row.get("spot_id") or 0)
        except (TypeError, ValueError):
            continue
        if not sid or not _spot_has_friendly_units(row):
            continue
        if hostile.intersection(row.get("ally_instance_ids") or ()):
            continue
        if int(row.get("enemy_team_id") or 0):
            continue
        old = _spot_row_belong(bel.get(sid, row.get("belong")))
        if old in (99, 100):
            continue
        friendly.setdefault(sid, (sid, old, row))
    return [candidate for sid, candidate in friendly.items() if sid not in guarded]


def _settle_spot_capture(mid=None, endpoint="", queue_pending=True):
    """回合/移动后结算点位占领 → 本次「非 1 → 1」的 spot_id 列表。

    口径（计划 3.3）：先按 spot_id 合并 spot_act_info 行；有己方单位且
    归一后 belong 非 99/100 → belong=1，同步 `_battle_belong()`；只把
    「非 1→1」的点位追加 `captured_spots`（win_spot/1303 判定只认这些）。

    `queue_pending`：是否把 changed 追加到 pending_spot_change 供下一次
    Mission/startTurn 的 new_spot_change 补发。endTurn 传 False——它已经用
    change_belong1 在当场把归属变化发给客户端（RequestEndAllFriendTurnHandle
    → AnalysisDaySpot），再进 pending 会让下一次 startTurn 的 change_belong
    重复列出同一批点位（2026-12-14 实机：turn3 startTurn change_belong 同时
    列 90/91，90 是 endTurn 已应用的重复项）。迟到 teamMove 仍传默认 True：
    它的响应客户端不读归属，只能等 startTurn 补发。

    随机地格不特殊对待：随机事件与友军无关（见上方「随机地格」注释），
    客户端面板由 teamMove 响应的根键触发，不需要延迟占领。
    """
    mid = int(mid or _BATTLE.get("mission_id") or 0)
    rows = _BATTLE.get("spot_act_info") or []
    if not rows:
        return []
    bel = _battle_belong()
    # 恢复态类型保护：`captured_spots` / `pending_spot_change` 必须是 list
    # （battle_state.json 恢复/外部改写/旧版本残留都可能给 None）。取到非
    # list 时重建为 list —— 否则 append 抛异常会让占领结算整段失效，
    # 表现就是「回合结束前占领了、回合结束后 belong 没落账」。
    captured = _BATTLE.get("captured_spots")
    if not isinstance(captured, list):
        captured = []
        _BATTLE["captured_spots"] = captured
    changed = []
    candidates = _capture_candidates(mid)
    occupied = {sid for sid, _, _ in candidates}
    for row in rows:
        try:
            sid = int(row.get("spot_id") or 0)
        except (TypeError, ValueError):
            continue
        if sid in occupied:
            row["belong"] = 1
    for sid, old, _ in candidates:
        bel[sid] = 1
        # 只认权威点位实际由非己方变为己方；初始已蓝的守点不算占领。
        if old != 1:
            if sid not in captured:
                captured.append(sid)
            changed.append(sid)
    if changed:
        # 客户端唯一的增量归属变化消费入口是 `MissionAction::ReadChangeSpot`
        # （`DeploymentController::RequestStartTurnHandle` 0x181DD9B60 里
        # 0x181DD9D41 那一处 call），它读的是 new_spot_change；而
        # `RequestMoveTeamHandle` / `RequestBattleFinishHandle` 都不解析归属。
        # 2026-12-14 规格 C 节起，本函数在 Mission/endTurn（以及 endTurn 之后
        # 才补报的迟到 teamMove）结算：
        #   · endTurn 传 queue_pending=False —— 它当场用 change_belong1 经
        #     RequestEndAllFriendTurnHandle → AnalysisDaySpot 把归属变化发给
        #     客户端，不能再进 pending，否则下一次 startTurn 的 change_belong
        #     会重复列出同一批点位（实机 turn3 同时列 90/91，90 无变化）；
        #   · 迟到 teamMove 传默认 True —— 它的响应客户端不读归属，只能攒到
        #     下一次 startTurn 补发（历史现场：打赢敌方机场后点位一直不变蓝，
        #     2026-11-21 用户复报）。
        if queue_pending:
            pend = _BATTLE.setdefault("pending_spot_change", [])
            for sid in changed:
                if sid not in pend:
                    pend.append(sid)
        print("[battle] capture settle mid=%s spots=%s" % (mid, changed), flush=True)
        _battle_settle_log("capture", mid, endpoint, changed, "-")
    return changed


def _night_capture_rows(spots, belong=1):
    """night_spots 的占领变化行；belong 必须是字符串（见 _night_spots）。

    夜战图的归属重画**只有** `AnalysisNightSpots` 一条通道（白天图才有
    change_belong/AnalysisDaySpot），所以任何易手（我方 1 / 敌方 2 / 中立 3）
    都必须走这里。`belong` 参数让合围的敌方易手（`_settle_surround` 的
    enemy_hit）也能下发——旧实现恒发 "1"，把敌方夺点画成我方蓝色。
    """
    out = []
    bel = str(_spot_row_belong(belong))
    for sid in spots or []:
        try:
            sid = int(sid or 0)
        except (TypeError, ValueError):
            continue
        if sid:
            out.append({"spot_id": sid, "belong": bel})
    return out


# 补给点类型 = 机场 / 指挥部（GFL 口径：梯队停在己方机场或指挥部上，回合结束
# 自动补满弹药与口粮，免费、不扣仓库资源）。与 AP 上限同源（BATTLE_AP_SPOT_TYPES）。
BATTLE_SUPPLY_SPOT_TYPES = (1, 3, 7)


def _auto_supply_on_supply_spots(mid=None):
    """回合结束：停在**己方**机场/指挥部上的梯队自动补给 → 被补给的 team_id 列表。

    为什么需要（2026-11-25 第 9 轮）：GFL 官方口径里机场/指挥部就是补给点，
    梯队走上去即补满弹药口粮。本地移植此前只实现了 `Mission/supplyTeam`（由
    客户端 UI 主动发），但实机日志证明 90001 上客户端**从不发** supplyTeam
    （设备 requests.log 里 29 次 supplyTeam 全部是 mid=5、target 3/4、spot 88；
    90001 一次都没有），关卡内也没有补给按钮 —— 于是服务端 L1 弹药只减不增，
    连续作战到第 5 战必判负（C5b 的实机卡点）。这里把「站上补给点即补给」
    做成服务端底层机制，不依赖客户端是否发请求，也不依赖某个 UI 入口。

    通用性：
      · 判定用 **点位类型 + 运行时归属**（`_map_spots` 的 type 列 +
        `_battle_belong()`），不写死任何 mission_id / 点位 id / 路径；
      · 补给对象 = 该点位上所有己方梯队（team_id / sangvis_team_id /
        vehicle_with_user_id 任一非 0），按 team_id 走 `_supply_deployed_teams`
        同款常量（弹药→GUN_SUPPLY_AMMO、口粮→GUN_SUPPLY_MRE，幂等）；
      · 只补**己方**点（belong==1）：踩在敌方机场上不补给（与占领口径一致：
        先清敌+回合结束落成 belong=1，下个回合结束才补给）；
      · 铁血/机甲没有枪行，`_supply_deployed_teams` 自然无操作。

    返回被补给过的 team_id 列表（供调用方打日志/取证）。
    """
    mid = int(mid or _BATTLE.get("mission_id") or 0)
    if not mid:
        return []
    spots = _map_spots(mid)
    if not spots:
        return []
    supply_spots = {int(sid) for sid, _b, typ, _r, _e, _p in spots
                    if int(typ) in BATTLE_SUPPLY_SPOT_TYPES}
    if not supply_spots:
        return []
    bel = _battle_belong()
    # 本模块的补给实现（_supply_deployed_teams）在 battle_settle 里；这里延迟
    # 导入避免循环依赖（battle_settle 顶部 import battle）。
    try:
        from handlers_impl.battle_settle import _supply_deployed_teams
    except Exception:  # noqa: BLE001 —— 取不到补给实现就不补，不影响战斗
        return []
    done = []
    for row in _BATTLE.get("spot_act_info") or []:
        try:
            sid = int(row.get("spot_id") or 0)
        except (TypeError, ValueError):
            continue
        if sid not in supply_spots:
            continue
        if _spot_row_belong(bel.get(sid, 0)) != 1:
            continue
        tid = int(row.get("team_id") or 0)
        if not tid or tid in done:
            continue
        _supply_deployed_teams([tid])
        done.append(tid)
    if done:
        print("[battle] auto supply on supply spots mid=%s teams=%s"
              % (mid, done), flush=True)
    return done



def _night_spots_state(mid):
    """夜战图的**全量** night_spots（运行时归属真值，幂等重画）。

    与 `_night_spots(mid, spot_id)` 的区别只在调用意图：本函数用于
    startTurn / startEnemyTurn / endTurn / battleFinish 这类「回合态同步」
    端点，把整图当前归属一次性推给客户端。夜战客户端对 night_spots 的消费
    是 `set_belong` + `UpdateColor`（`AnalysisNightSpots` 0x20c85c0），
    幂等且无演出副作用，重复下发安全。

    为什么必须全量而不是只发增量：增量只能表达「本次新变 1」的点，
    而 (a) 合围的敌方易手是 2、(b) 客户端重连/重画时可能整图刷新。
    只要有一条通道读 5002 静态列，已占领的点就会回弹（本轮实机根因）。
    全量下发让「服务端账本 = 客户端显示」在任意回合都成立。
    """
    return _night_spots(int(mid or 0), int(_BATTLE.get("spot_id") or 0))


def _surround_hits(mid, bel=None):
    """按给定/当前 belong + route 计算下一次回合开始会易手的合围点（只算不改）。

    返回 `(enemy_hit, friendly_hit)`；敌优先，规则与 _settle_surround 同源。
    `_settle_surround` 用真实 belong；`_note_pending_surround` 传入
    “下一次 startTurn 先 capture 后”的投影 belong，保证 snapshot 与真正结算一致。
    """
    enemy_hit = []
    friendly_hit = []
    rows = _BATTLE.get("spot_act_info") or []
    routes = _map_spot_routes(mid) if mid else {}
    if not rows or not routes:
        return enemy_hit, friendly_hit
    if bel is None:
        bel = _battle_belong()
    norm = {int(sid): _spot_row_belong(bel.get(int(sid), 0))
            for sid in routes}
    for sid in sorted(routes):          # 敌优先
        sid = int(sid)
        if norm.get(sid) in (1, 2):
            continue
        nb = routes.get(sid) or ()
        if nb and all(norm.get(int(n)) == 2 for n in nb):
            norm[sid] = 2
            enemy_hit.append(sid)
    for sid in sorted(routes):          # 再我方合围（可夺取敌方据点 2→1）
        sid = int(sid)
        if mid == 10087 and sid == 6345:
            # 3-6 的唯一邻点 6328 初始是预设友军。不能让友军在第 2 回合自动包围终点。
            continue
        if norm.get(sid) == 1:
            continue
        nb = routes.get(sid) or ()
        if nb and all(norm.get(int(n)) == 1 for n in nb):
            norm[sid] = 1
            friendly_hit.append(sid)
    return enemy_hit, friendly_hit


def _capture_projection(mid):
    """下一次 startTurn 前的 belong 投影（副本）：模拟 endTurn 先结算占领。

    2026-12-14 规格 C 节起，梯队占领唯一结算点是 Mission/endTurn；battleFinish
    到下一次 startTurn 之间必然经过 endTurn，因此这里仍按
    `_capture_candidates` 把「endTurn 将归一为 1」的点位投影进副本；只改副本，
    不动账本。startTurn 自身不再 capture（只 flush pending + 合围）。
    """
    bel = dict(_battle_belong())
    rows_copy = [dict(r) for r in (_BATTLE.get("spot_act_info") or [])]
    for sid, _old, _row in _capture_candidates(mid, rows_copy):
        bel[int(sid)] = 1
    return bel


def _note_pending_surround(mid):
    """T4：battleFinish 后**只登记**待结算的合围态势，不在本回合应用。

    下一次 startTurn 的顺序是「endTurn 已 capture → startTurn flush pending →
    _settle_surround」，这里用 endTurn-capture 投影后的副本算合围，因此快照与
    下一次 startTurn 真正会结算的点位一致。**不修改任何 belong /
    captured_spots / 行**；不打印“预测”日志，startTurn 只在对账不一致时打
    诊断，可信结论以 _settle_surround 为准。玩家在 battleFinish 之后又移动
    时快照会过期（只影响这行诊断，不影响结算）。
    """
    proj_bel = _capture_projection(mid)
    enemy_hit, friendly_hit = _surround_hits(mid, proj_bel)
    hit = sorted(set(enemy_hit) | set(friendly_hit))
    _BATTLE["pending_surround"] = hit
    return hit


def _settle_surround(mid, endpoint=""):
    """回合级「合围」归属结算：某点全部邻居都属于同一方 → 该点易手给该方。

    邻接表 = STC 5002 的 route 列（server/data/map_spots.json 第 4 列，逗号
    分隔的 spot_id），经 `_map_spot_routes(mid)` 读取，与 `_route_reachable`
    等既有用法同口径。

    规则：
      · 敌优先：先算敌方合围，再算我方合围；
      · 敌方合围轮：belong in (1,2) 跳过 —— 敌方点已是 2 无需动，我方点 1
        受保护：**belong==1 永不被敌方合围改写成 2**（`_mission_lose_check`
        的 hq_lost 分支按「我方指挥部 belong != 1」判负，1→2 会直接误判失败）；
      · 我方合围轮：仅 belong==1 跳过 —— **我方合围可夺取敌方据点（2→1，
        包围占领）**；
      · **易手点的守军随点位消失**：我方合围把点位从 2/3 改成 1 时，该点的
        敌方守军字段（enemy_team_id / enemy_instance_id / boss_hp /
        enemy_hp_percent / hp_percent）一并清零。依据（2026-12-12 第 2 轮
        V5 复测 + 用户定案 R3/R4）：
          - 客户端包围占领演出按 belong 重画，敌队图标随 belong=1 消失
            （r1_m11_recheck：159 合围后像素 blue 26% / red 0%）；服务端若
            保留 enemy_team_id，就出现「belong=1 + 有守军」的自相矛盾状态，
            且 `_mission_win_check3` 的 garrison 分支会把已归我方的敌方指挥部
            判成「未占领」，与用户规则「敌方指挥部已归我方 = 胜利」冲突。
          - 清零后同一 `Mission/startTurn` 里的 `_mission_win_check3` 因
            `friendly_hit` 已并入 captured_spots 而返回 True(captureHQ)，
            实现「先合围、后判胜」。
          - 不计入 enemy_kills / 击杀数：合围是包围占领而不是战斗歼灭，
            原版结算的「歼灭敌人」只统计 battleFinish 的击破；这里只清
            点位行上的守军字段。
        与 `mission_battle_finish` 的 enemy_died 分支清敌字段集同构。
      · 结果同步进 `_BATTLE["spot_act_info"]`（客户端 SpotAction 按行内 belong
        画色，DeploymentSpotController::UpdateColor 0x2861524 是唯一被无条件
        消费的归属通道）。

    返回 `(enemy_hit, friendly_hit)`，供调用方拼 change_belong1 /
    change_belong2（object{点位id字符串: int归属}，AnalysisDaySpot 0x20c74d4
    实证）。

    合围只在回合开始（Mission/startTurn）结算并随 change_belong 下发：
    RequestStartTurnHandle 读 change_belong → AnalysisDaySpot（重画+演出）；
    客户端在同一次 startTurn 响应里把结算面板也排进演出队列（反汇编
    0x20c6c34 AnalysisDaySpot → 0x20c6eb0 AnalysisMissionResult → 0x20c6fc0
    AddAndPlayPerformance），因此合围演出先播、结算面板后出。
    Mission/startEnemyTurn、endEnemyTurn、endTurn、teamMove、battleFinish
    都不结算合围；battleFinish 只用 _note_pending_surround 登记待结算态势。
    """
    enemy_hit, friendly_hit = _surround_hits(mid)
    hit = set(enemy_hit) | set(friendly_hit)
    if hit:
        rows = _BATTLE.get("spot_act_info") or []
        bel = _battle_belong()
        for sid in enemy_hit:
            bel[int(sid)] = 2
        for sid in friendly_hit:
            bel[int(sid)] = 1
        friendly_set = set(int(s) for s in friendly_hit)
        for row in rows:
            try:
                rid = int(row.get("spot_id") or 0)
            except (TypeError, ValueError):
                continue
            if rid in hit:
                row["belong"] = _spot_row_belong(bel.get(rid, 0))
                if rid in friendly_set:
                    # 合围易手点 = 直接归我方，敌方守军随点位一并消失。
                    # 字段集与 mission_battle_finish 的 enemy_died 分支同构；
                    # 不计入 enemy_kills（合围是包围占领，不是战斗歼灭）。
                    _clear_enemy_fields(row)
        print("[battle] surround settle mid=%s enemy=%s friendly=%s"
              % (mid, enemy_hit, friendly_hit), flush=True)
        _battle_settle_log("surround", mid, endpoint, hit, "-")
    return enemy_hit, friendly_hit


_ENEMY_AI_CACHE = {}
_ENEMY_IF_STAY_CACHE = {}

# 506 的 5035 个别巡逻串在 5002 中跨图、断边或缺点。只修原串完全吻合的模板。
# 2648 / 6513502 / 61230x 对照同布局 10233 / 11036 / 11445 的逐点坐标。
# 其余按唯一不重复闭环或不折返的最短连线推断，360802 只保留可证实的连续段。
_PATROL_ROUTES = {
    (2648, "11965,11696,11708,11707,11695"): "11695,11696,11708,11707,11695",
    (6513502, "66597,66572,66578,66586,66588"): "66597,66572,66578,66588,66597",
    **{(tid, "79328,79321,79322,79323,79336,79311,79309,79310,79332,79319,79316,79317,79328"):
       "79328,79321,79322,79323,79336,79311,79309,79310,79332,79319,79318,79317,79328"
       for tid in (612301, 612302)},
    (6010503, "63633,63652,63654,63655,63649,63631,63633"): "63633,63652,63654,63656,63649,63631,63633",
    (6480802, "64844,64842,64840,64845,64844"): "64844,64842,64843,64845,64844",
    (6520301, "66839,66844,66829,66824,66839"): "66839,66844,66829,66842,66839",
    (690903, "601764,601765,601778,601777,601764"): "601764,601766,601778,601777,601764",
    (6441203, "62605,62600,62607,62605"): "62605,62600,62607,62626,62605",
    (6440203, "62653,62649,62650,62651,62652,62653"): "62653,62649,62650,62646,62648,62659,62651,62652,62653",
    (360802, "83847,83864,83858,83859,83860,83849,83848"): "83847,83864,83858,83859,83860,83849",
}


def _enemy_team_ai(team_id):
    """enemy_team_id → (ai, ai_content)。

    数据源 = STC 5035（StcEnemy_team）。列口径已实证（字段声明序 + col_types
    已核对）：col10=ai、col11=ai_content；col5=if_stay（见
    `_enemy_team_if_stay`）。缺表/查不到回 (0, "")，与原硬编码行为一致。
    """
    tid = str(int(team_id or 0))
    if tid in _ENEMY_AI_CACHE:
        return _ENEMY_AI_CACHE[tid]
    ai, para = 0, ""
    for r in _stc_objs("5035"):
        try:
            if str(r[0]) == tid:
                ai = int(r[10] or 0)
                para = str(r[11] or "")
                if ai == 101:
                    para = _PATROL_ROUTES.get((int(tid), para), para)
                break
        except (IndexError, KeyError, TypeError, ValueError):
            continue
    _ENEMY_AI_CACHE[tid] = (ai, para)
    return ai, para


def _enemy_team_if_stay(team_id):
    """5035 列 5 = if_stay（0/1；字段声明序 + col_types 已实证）。

    口径（2026-12-19 定案①）：敌队 ai==0 时，if_stay==1 → 驻守不动
    （有效 AI=999，见 `_effective_enemy_ai`）；if_stay==0 → 关卡默认 AI。
    缺表/查不到/坏值返回 0（视为不驻守）。
    """
    try:
        tid = str(int(team_id or 0))
    except (TypeError, ValueError):
        return 0
    if tid in _ENEMY_IF_STAY_CACHE:
        return _ENEMY_IF_STAY_CACHE[tid]
    stay = 0
    for r in _stc_objs("5035"):
        try:
            if str(r[0]) == tid:
                stay = int(r[5] or 0)
                break
        except (IndexError, KeyError, TypeError, ValueError):
            continue
    _ENEMY_IF_STAY_CACHE[tid] = stay
    return stay


def _normalize_enemy_ai_code(ai):
    """有效 AI 码归一：-1（夜战/通用；客户端图标 = ai_random）→ 2=随机。"""
    try:
        val = int(ai or 0)
    except (TypeError, ValueError):
        return 0
    if val == -1:
        return 2
    return val


def _effective_enemy_ai(mid, team_id, row=None):
    """敌方实例移动决策用的有效 AI → (ai, ai_content)（2026-12-19/21 定案）。

    三级优先（用户 2026-12-19 定案①）：
      ① 敌队 ai != 0（STC 5035 列 10）→ 用敌队 ai/ai_content（-1 归一为 2）；
      ② 敌队 ai == 0 且 5035 列 5 if_stay == 1 → (999, "")（驻守不动）；
      ③ 敌队 ai == 0 且 if_stay == 0 → 5016.enemy_ai_type 关卡默认
         （-1 归一为 2=随机；其余原样返回）。
    完全缺省/未知（0/1/99/999/104/203 等）→ 移动分支按不动处理。
    `row` 仅为兼容旧 `_enemy_ai_for_instance(row, team)` 调用签名保留：行上的
    enemy_ai/enemy_ai_para 是给客户端显示用的静态 5035 原值，不参与有效 AI
    判定（2026-12-21 定案：不要把有效 AI 写进行上）。
    """
    ai, para = _enemy_team_ai(team_id)
    try:
        ai = int(ai or 0)
    except (TypeError, ValueError):
        ai = 0
    if ai != 0:
        return _normalize_enemy_ai_code(ai), str(para or "")
    if int(_enemy_team_if_stay(team_id) or 0) == 1:
        return 999, ""
    return _normalize_enemy_ai_code(_mission_enemy_ai_type(mid)), ""


def _spot_row_belong(value):
    """spot_act_info.belong 归一（J1 计划模式白格）。

    `DeploymentSpotController::UpdateColor`(0x2861524) 只对 `belong<=3`
    走颜色表，`>3` 仅在 0x63(99)/0x64(100) 有分支，其余（含 0）落回
    `Color.white`。因此：
      · 1/2/3 原样下发；
      · 99/100 是客户端显式分支（与 `SpotAction::get_CannotSee` 的
        BelongHide/BelongIgnore 命名对应，inferred），保留，避免把隐藏点
        强制画成可点格；
      · 0 与其它未识别值（5002 数据里还有 33）归一为 3（中立），消除白格。
    """
    try:
        b = int(value)
    except (TypeError, ValueError):
        return 3
    if b in (1, 2, 3, 99, 100):
        return b
    return 3


# ---------------------------------------------------------------- 敌方 AI / 运行时位置账本（规格 A2）
# 运行时唯一真源 = _BATTLE["spot_act_info"]；敌方实例身份 = enemy_instance_id
# （初值 = 初始点位 id，移动后保持不变），enemy_team_id 只是模板/组 id。
_ENEMY_ROW_FIELDS = ("enemy_team_id", "enemy_instance_id", "boss_hp",
                     "enemy_hp_percent", "hp_percent", "enemy_ai", "enemy_ai_para")


def _battle_runtime_active(mid):
    """本场战斗是否已激活运行时账本（A2.2 口径）。

    激活条件 = `_BATTLE["mission_id"] == mid` 且 `spot_act_info` 非空。
    静态初始化（mission_start 构造初始行）前必须把账本置为非激活，否则
    重进同一 mid 会读到上一局移动后的残留位置。
    """
    try:
        mid = int(mid or 0)
    except (TypeError, ValueError):
        return False
    if not mid:
        return False
    try:
        cur = int(_BATTLE.get("mission_id") or 0)
    except (TypeError, ValueError):
        cur = 0
    return cur == mid and bool(_BATTLE.get("spot_act_info"))


def _runtime_enemy_instances(mid):
    """运行时账本里的存活敌方实例；非激活返回 None。

    每项 {"row": 行对象, "iid": enemy_instance_id, "spot": 当前位置,
    "team": enemy_team_id}。行上 enemy_team_id=0 表示已击破/已移走，不进入
    枚举（因此不会复活）。
    """
    if not _battle_runtime_active(mid):
        return None
    out = []
    for row in _BATTLE.get("spot_act_info") or []:
        if not isinstance(row, dict):
            continue
        try:
            sid = int(row.get("spot_id") or 0)
            team = int(row.get("enemy_team_id") or 0)
        except (TypeError, ValueError):
            continue
        if not sid or not team:
            continue
        try:
            iid = int(row.get("enemy_instance_id") or 0) or sid
        except (TypeError, ValueError):
            iid = sid
        out.append({"row": row, "iid": iid, "spot": sid, "team": team})
    return out


def _enemy_row_ai_values(row, team):
    """行内 enemy_ai/enemy_ai_para（缺键时查 5035 静态表）。"""
    if isinstance(row, dict) and ("enemy_ai" in row or "enemy_ai_para" in row):
        try:
            ai = int(row.get("enemy_ai") or 0)
        except (TypeError, ValueError):
            ai = 0
        return ai, str(row.get("enemy_ai_para") or "")
    return _enemy_team_ai(team)


def _enemy_ai_for_instance(row, team):
    """敌方实例移动/下发的 (ai, ai_content)。

    A1.3 的真源 = STC 5035 的 ai/ai_content（`_enemy_team_ai(team_id)`）。
    静态表查不到时退回运行时行内字段（兼容只构造了行对象的场景）。
    """
    ai, para = _enemy_team_ai(team)
    if ai or str(para or "").strip():
        return ai, para
    return _enemy_row_ai_values(row, team)


def _valid_enemy_hp(value):
    try:
        hp = float(value)
        return type(value) is not bool and hp > 0 and math.isfinite(hp)
    except (TypeError, ValueError, OverflowError):
        return False


class _HealthError(ValueError):
    """只向客户端返回静态表号和模板号。"""


def _health_rows(blob, table, columns, keys):
    from .common import _parse_stc_blob

    tid, size, count, width = struct.unpack_from("<HIIB", blob)
    start = 11 + width
    first = struct.unpack_from("<I", blob, start + 4)[0]
    if (tid != table or size != len(blob) - 6 or not count or width != columns
            or any(blob[11 + i] not in (5, 8) for i in keys)
            or not start < first < len(blob) or (first - start) % 8):
        raise _HealthError("STC %d 表头无效" % table)
    previous = start
    for p in range(start, first, 8):
        rid, offset = struct.unpack_from("<II", blob, p)
        if not previous < offset < len(blob) or struct.unpack_from("<I", blob, offset)[0] != rid:
            raise _HealthError("STC %d 行块无效" % table)
        previous = offset
    rows = _parse_stc_blob(blob)
    if (len(rows) != count or len({r[0] for r in rows}) != count
            or any(len(r) != width or any(type(r[i]) is not int for i in keys) for r in rows)):
        raise _HealthError("STC %d 行数或列无效" % table)
    return rows


def _boss_index():
    """同一打开的资源包、两个 CRC、一个有序索引。失败不发布部分表或沿用旧版。"""
    from .common import STC_PACKAGE_FILE

    table = "5003/5025"
    try:
        with _lock, open(STC_PACKAGE_FILE, "rb") as stream, zipfile.ZipFile(stream) as package:
            stat = os.fstat(stream.fileno())
            version = [stat.st_dev, stat.st_ino, stat.st_mtime_ns, stat.st_size]
            blobs = {}
            for table in (5003, 5025):
                entries = [i for i in package.infolist() if i.filename.rsplit("/", 1)[-1] == "%d.stc" % table]
                if len(entries) != 1:
                    raise _HealthError("STC %d 缺失或重复" % table)
                entry = entries[0]
                version.extend((entry.file_size, entry.CRC))
                blobs[table] = package.read(entry)  # 即使保留 mtime 原地损坏，也必须通过 CRC。
            cached = _cache.get("boss_hp_by_team")
            if cached and cached[0] == version:
                return cached[1]
            table = 5025
            units = {r[0]: r for r in _health_rows(blobs[table], table, 42, (0, 1, 5))}
            table = 5003
            hp = {}
            for _, team, role, *_ in _health_rows(blobs[table], table, 10, (0, 1, 2)):
                if team <= 0 or not role:
                    continue
                unit = units.get(role)
                # 少量未引用的占位编组单独标成不可用，不影响其它地图。
                if unit is None or (unit[1] == 1 and unit[5] <= 0):
                    hp[team] = None
                elif hp.setdefault(team, 0) == 0 and unit[1] == 1:
                    hp[team] = unit[5]
            _cache["boss_hp_by_team"] = (version, hp)
            return hp
    except (OSError, zipfile.BadZipFile, EOFError, RuntimeError, struct.error, zlib.error, IndexError):
        raise _HealthError("STC %s 读取失败" % table) from None


def _initial_boss_hp(team, percent=1.0, index=None):
    """506 地图分母取编组首个 type 1 成员；0 是无敌队的占位号。"""
    if not team:
        return 0
    full = (index if index is not None else _boss_index()).get(team)
    if full is None:
        raise _HealthError("STC 5003/5025 编组 %d 不可用" % team)
    return max(1, int(full * percent)) if full and percent > 0 else 0


def _initial_health(team, index=None):
    p = (0.02 if os.environ.get("GF_WEAK_ENEMY") == "1" else 1.0) if team else 0.0
    return dict(boss_hp=_initial_boss_hp(team, p, index), enemy_hp_percent=p, hp_percent=p)


def _initial_ally_health(atid, index=None):
    cfg = _ally_team_cfg(atid) or {}
    if cfg.get("initial_type") in (0, 2) and cfg.get("enemy_team_id"):
        health = _initial_health(cfg["enemy_team_id"], index)
        return dict(ally_boss_hp=health["boss_hp"], ally_enemy_hp_percent=health["enemy_hp_percent"])
    return dict(ally_boss_hp=0, ally_enemy_hp_percent=1.0)


def _ally_side(unit, cfg):
    if (_BATTLE.get("mini") or {}).get("friendly") == unit.get("ally_team_id", 0):
        return 1
    if "current_type" not in unit and "ally_type" in unit:
        return _fi_int(unit["ally_type"])
    return field.npc_side(unit, cfg)


def _percent(row, key, default=1.0):
    value = row.get(key)
    return default if value is None else float(value)


def _enemy_row_hp_percent(row):
    """旧行缺主键时兼容别名，0.0 表示非首领部分耗尽。"""
    row = row or {}
    if row.get("enemy_hp_percent") is not None:
        return float(row["enemy_hp_percent"])
    return _percent(row, "hp_percent", 0.02 if os.environ.get("GF_WEAK_ENEMY") == "1" else 1.0)


def _enemy_ai_route_points(ai_content):
    """101/201 的 ai_content 巡逻路线 → [spot_id...]。

    逗号分隔；201 末尾的 `|6400000` 一类后缀只取 `|` 前部分。
    非正整数/空项忽略。
    """
    out = []
    for raw in str(ai_content or "").split(","):
        token = raw.split("|", 1)[0].strip()
        if not token.isdigit():
            continue
        val = int(token)
        if val > 0:
            out.append(val)
    return out


def _enemy_route_successor(ai_content, current, previous=None, *, patrol=False):
    """101/201：按进入当前点的边区分路线中的重复点；无合法下一项回 0。

      · 无来路时按首次出现取下一跳，走完闭环后从首项继续；
      · current 不在路线 / 已是路线末项 / 下一项等于自身 → 0（原地不动）。
    """
    try:
        cur = int(current)
    except (TypeError, ValueError):
        return 0
    pts = _enemy_ai_route_points(ai_content)
    if patrol and len(pts) > 1 and pts[0] != pts[-1]:
        # 开放路线按入边往返。10395 三条路线已带折返后的第一个点。
        if len(pts) >= 3 and pts[-1] == pts[-3]:
            pts.pop()
        pts.extend(pts[-2::-1])
    try:
        idx = pts.index(cur)
    except ValueError:
        return 0
    if previous and pts.count(cur) > 1:
        # A,B,A,C,A：从 B 回到 A 后应去 C，从 C 回到 A 才重启闭环。
        for i in range(1, len(pts)):
            if pts[i - 1] == previous and pts[i] == cur:
                idx = 0 if i == len(pts) - 1 and pts[0] == cur else i
                break
    if idx + 1 >= len(pts):
        return 0
    nxt = pts[idx + 1]
    return nxt if nxt and nxt != cur else 0


def _enemy_patrol_next_point(ai_content, current):
    """101/201 巡逻路线的下一项（闭环循环；开放路线端点折返；无则 0）。

    口径（2026-12-19 定案④）：
      · 闭环 = 首尾同点 → 去掉末尾重复项成环，按环下一项（当前在环末项
        时回到环首项）；
      · 开放路线 → 向前推进；当前在末项时折返到前一项（当前在首项时去
        下一项）；
      · 当前不在路线 / 空路线 / 下一项等于自身 → 0（原地不动，不跳到最近项）。
    注意（2026-12-21 复核）：当前点不在路线但本实例仍有「待追 waypoint」
    （`_BATTLE["enemy_patrol_goals"]`）时，由 `_enemy_move_turn` 继续沿
    5002 邻接向该 waypoint 走一格，而不是按本函数返回的 0 永久停住；
    本函数只负责「从路线项取下一项」，与存续状态解耦。
    2026-12-21 复核（重复途经点）：`_enemy_move_turn` 已改为按持久化进度
    账本 `_BATTLE["enemy_patrol_progress"]` 的出现序号推进路线（重复点按
    下一次出现前进），不再每回合用当前点首次出现反查；本函数保留为
    无状态兼容入口（首次出现口径），同样不再使用 `.index()`。
    """
    try:
        cur = int(current)
    except (TypeError, ValueError):
        return 0
    pts, ring, closed = _enemy_patrol_route_layout(ai_content)
    if not ring:
        return 0
    idx = _enemy_patrol_spot_index(ring, cur)
    if idx is None:
        return 0
    nxt_idx = _enemy_patrol_next_index(ring, closed, idx)
    if nxt_idx is None:
        return 0
    nxt = ring[nxt_idx]
    return nxt if nxt and nxt != cur else 0


# 101/201 巡逻「待追 waypoint」账本（随 _BATTLE 持久化 / 恢复）。
_ENEMY_PATROL_GOALS_KEY = "enemy_patrol_goals"
# 101/201 巡逻路线进度账本（随 _BATTLE 持久化 / 恢复）：
# {str(enemy_instance_id): {"route": 路线签名, "index": 当前路线出现序号,
#                           "dir": 开放路线行进方向 ±1（闭环恒 1）,
#                           "goal_index": 待追 waypoint 出现序号(可选)}}
_ENEMY_PATROL_PROGRESS_KEY = "enemy_patrol_progress"


def _enemy_patrol_route_layout(ai_content):
    """101/201 路线 → (pts, ring, closed)。

    闭环 = 首尾同点：去掉末尾重复项得到 ring（下标 0..len(ring)-1）；
    开放路线 ring = pts。进度下标一律指 ring 中的位置（出现序号），
    同一点位在路线中重复出现时按不同下标区分，避免永远回到首次出现。
    """
    pts = _enemy_ai_route_points(ai_content)
    if len(pts) >= 2 and pts[0] == pts[-1]:
        return pts, list(pts[:-1]), True
    return pts, list(pts), False


def _enemy_patrol_route_signature(pts):
    """路线签名（逗号分隔原始解析点序列），用于校验进度账本是否同路线。"""
    return ",".join(str(int(x)) for x in pts)


def _enemy_patrol_spot_index(ring, spot):
    """spot 在 ring 中首次出现的下标；不在/坏值 → None。"""
    try:
        cur = int(spot)
    except (TypeError, ValueError):
        return None
    for idx, sid in enumerate(ring or ()):
        if int(sid) == cur:
            return idx
    return None


def _enemy_patrol_next_step(ring, closed, index, direction=1):
    """按进度下标与方向取下一 waypoint → (下一项下标, 折返后方向)。

    闭环（closed=True）：模环前进，方向恒为 +1（闭环无折返）。
    开放路线（closed=False，2026-12-21 复核）：沿 direction（+1 向前 /
    -1 向后）推进，到端点折返——末项且 +1 → 前一项且方向翻为 -1；首项
    且 -1 → 后一项且方向翻为 +1；长度 1 的开放路线没有其它项 → None。
    非法方向按 +1；非法下标/空路线 → None。
    """
    try:
        idx = int(index)
    except (TypeError, ValueError):
        return None
    n = len(ring or ())
    if not n or idx < 0 or idx >= n:
        return None
    if closed:
        return (idx + 1) % n, 1
    if n == 1:
        return None
    try:
        step = -1 if int(direction) < 0 else 1
    except (TypeError, ValueError):
        step = 1
    nxt = idx + step
    if nxt >= n:
        step = -1
        nxt = idx + step
    elif nxt < 0:
        step = 1
        nxt = idx + step
    if nxt < 0 or nxt >= n:
        return None
    return nxt, step


def _enemy_patrol_next_index(ring, closed, index, direction=1):
    """按进度下标取下一 waypoint 下标（兼容入口；方向语义见 next_step）。"""
    step = _enemy_patrol_next_step(ring, closed, index, direction)
    return None if step is None else step[0]


def _enemy_patrol_take_next_step(ring, closed, entry):
    """对进度 entry 取路线下一项，并把折返后的方向写回 entry["dir"]。

    开放路线靠持久化方向 dir 沿整条路线往返（不再到达末项后锁在末两项）；
    entry 为空/下标非法 → None（不改 entry）。闭环写回 +1。
    """
    if not isinstance(entry, dict):
        return None
    step = _enemy_patrol_next_step(
        ring, closed, entry.get("index"), entry.get("dir", 1))
    if step is None:
        return None
    nxt_idx, nxt_dir = step
    entry["dir"] = int(nxt_dir)
    return int(nxt_idx)


def _enemy_patrol_occurrence(ring, spot, after_index=None, closed=False):
    """spot 在 ring 中的出现下标；有 after_index 时优先其后下一次出现。

    旧状态（只有待追 spot、没有 goal_index）在重复点路线中恢复目标出现
    序号时使用；找不到回 None。
    """
    try:
        want = int(spot)
    except (TypeError, ValueError):
        return None
    n = len(ring or ())
    if not n:
        return None
    if after_index is not None:
        try:
            start = int(after_index)
        except (TypeError, ValueError):
            start = -1
        for step in range(1, n + 1):
            idx = start + step
            if closed:
                idx %= n
            elif idx >= n:
                break
            if int(ring[idx]) == want:
                return idx
    for idx, sid in enumerate(ring):
        if int(sid) == want:
            return idx
    return None


def _enemy_patrol_goal_map():
    """待追巡逻 waypoint 账本 {str(enemy_instance_id): spot_id}（原地归一）。

    为什么需要（2026-12-21 复核）：101/201 的 ai_content 路线项之间在 5002
    邻接表上不一定直接相邻（例如真实 10808 的 64842→64840 要经
    off-route 中间点）。旧实现每回合只按「当前点是否在路线里」取下一项，
    走到中间点后下一回合 `_enemy_patrol_next_point` 判「不在路线」返回 0 →
    敌实例永久停在 off-route 点。这里把最终 waypoint 按 enemy_instance_id
    记进 `_BATTLE`（随 `_persist_battle`/`_save_battle_state` 落盘），
    当前点离开路线时继续每回合沿 5002 邻接走一格，到达后清目标再取
    路线下一项。

    恢复态（battle_state.json）的键必为字符串、旧包可能缺键/坏值：统一
    归一为正整数 id→正整数 spot_id；非 dict/缺键回空 dict（并写回
    `_BATTLE`，保证内存态只有一种形态）。
    """
    raw = _BATTLE.get(_ENEMY_PATROL_GOALS_KEY)
    goals = {}
    if isinstance(raw, dict):
        for k, v in raw.items():
            try:
                iid = int(k)
                sid = int(v)
            except (TypeError, ValueError):
                continue
            if iid > 0 and sid > 0:
                goals[str(iid)] = sid
    _BATTLE[_ENEMY_PATROL_GOALS_KEY] = goals
    return goals


def _enemy_patrol_progress_map():
    """路线进度账本 {str(iid): {"route": 签名, "index": 下标, "dir": ±1,
    ["goal_index"]}}。

    恢复态（battle_state.json）键必为字符串、旧包可能缺键/坏值：只保留
    正整数 id + 非空路线签名 + 非负 index / goal_index，dir 只认 -1，其余
    （缺失/非 ±1/坏值）一律归一为 +1（旧状态迁移兼容）；非 dict/缺键回空
    dict（并写回 `_BATTLE`）。
    """
    raw = _BATTLE.get(_ENEMY_PATROL_PROGRESS_KEY)
    out = {}
    if isinstance(raw, dict):
        for k, v in raw.items():
            try:
                iid = int(k)
            except (TypeError, ValueError):
                continue
            if iid <= 0 or not isinstance(v, dict):
                continue
            route = str(v.get("route") or "")
            try:
                index = int(v.get("index"))
            except (TypeError, ValueError):
                continue
            if not route or index < 0:
                continue
            try:
                direction = int(v.get("dir"))
            except (TypeError, ValueError):
                direction = 1
            if direction != -1:
                direction = 1
            entry = {"route": route, "index": index, "dir": direction}
            if v.get("goal_index") is not None:
                try:
                    gi = int(v.get("goal_index"))
                except (TypeError, ValueError):
                    gi = -1
                if gi >= 0:
                    entry["goal_index"] = gi
            out[str(iid)] = entry
    _BATTLE[_ENEMY_PATROL_PROGRESS_KEY] = out
    return out


def _enemy_patrol_progress_entry(progress, gkey, pts, ring, spot):
    """取/初始化实例路线进度 entry；签名不匹配/下标越界则按当前点重建。

    当前点在路线中：初始化出现序号为首次出现（只在无进度/旧状态时发生，
    之后按持久化下标+方向推进，重复点不会退回首次出现）；当前点不在路线
    且无有效进度：返回 None（不凭空白跳到最近路线点，保持原口径）。
    恢复态/旧状态缺 dir 或 dir 非 ±1 → 归一为 +1（开放路线默认向前）。
    """
    sig = _enemy_patrol_route_signature(pts)
    entry = progress.get(gkey)
    if isinstance(entry, dict) and entry.get("route") == sig and ring:
        try:
            idx = int(entry.get("index"))
        except (TypeError, ValueError):
            idx = -1
        if 0 <= idx < len(ring):
            try:
                direction = int(entry.get("dir"))
            except (TypeError, ValueError):
                direction = 1
            entry["dir"] = -1 if direction == -1 else 1
            gi = entry.get("goal_index")
            if gi is not None:
                try:
                    gi = int(gi)
                except (TypeError, ValueError):
                    gi = -1
                if 0 <= gi < len(ring):
                    entry["goal_index"] = gi
                else:
                    entry.pop("goal_index", None)
            else:
                entry.pop("goal_index", None)
            return entry
    progress.pop(gkey, None)
    idx = _enemy_patrol_spot_index(ring, spot)
    if idx is None:
        return None
    entry = {"route": sig, "index": int(idx), "dir": 1}
    progress[gkey] = entry
    return entry


def _enemy_ai_range(ai_content):
    """102/202 警戒范围：ai_content 第一个数字段（整数）；解析失败回 0。

    仅 99 = 全图（调用方按「不限距离」处理；>99 按普通半径）；"2|750000" → 2
    （`|` 后缀自然被「第一个数字段」忽略）；负数/0/无数字 → 0（按不动处理）。
    """
    m = re.search(r"-?\d+", str(ai_content or ""))
    if not m:
        return 0
    try:
        val = int(m.group(0))
    except (TypeError, ValueError):
        return 0
    return val if val > 0 else 0


def _enemy_ai_target_spot(ai_content):
    """106 锁定引用：ai_content 首个带符号整数 token；无/非正 → 0。

    真实 5035 的 106 配置形如 '<ally_team_id>:<range>'（如 '541400:15' /
    '6580118:15'）：首段是 5061 ally_team_id，由 `_enemy_ai_lock_goals`
    按 5002.ally_team_id 映射到本图 ally 点；也兼容直接写 spot_id（'15'）。
    负 token（如 '-5'）显式拒绝，不跳过取后面的数字（'-5:15' 也回 0）。
    """
    m = re.search(r"-?\d+", str(ai_content or ""))
    if not m:
        return 0
    try:
        val = int(m.group(0))
    except (TypeError, ValueError):
        return 0
    return val if val > 0 else 0


def _enemy_ai_target_range(ai_content):
    """106 第二段可选范围（'<ref>:<range>' 的 range，与 102 范围同形）。

    无第二数字段 / 非正 → 0（不限制距离）。
    """
    toks = re.findall(r"-?\d+", str(ai_content or ""))
    if len(toks) < 2:
        return 0
    try:
        val = int(toks[1])
    except (TypeError, ValueError):
        return 0
    return val if val > 0 else 0


def _enemy_ai_lock_goals(mid, ai_content, valid_ids):
    """106 锁定目标点集合：先按本图 spot_id，否则按 5002 ally_team_id 映射。

    真实 5035.106 的 ai_content 首段（541400 / 6580118）不是 spot_id，
    而是 5061 的 ally_team_id；map_spots_extra.json（5002.ally_team_id）
    给出该图对应 ally 点位（11146→77744、11151→77818、11156→77250、
    11359→68423、11385→68350）。首段若本身是有效 spot_id 则直接作目标。
    """
    ref = _enemy_ai_target_spot(ai_content)
    if not ref:
        return set()
    valid = set()
    for sid in valid_ids or ():
        try:
            valid.add(int(sid))
        except (TypeError, ValueError):
            continue
    if ref in valid:
        return {ref}
    out = set()
    for raw_sid, extra in (_map_spot_extras(mid) or {}).items():
        if not isinstance(extra, dict):
            continue
        try:
            atid = int(extra.get("ally_team_id") or 0)
        except (TypeError, ValueError):
            continue
        if atid != ref:
            continue
        try:
            sid = int(raw_sid)
        except (TypeError, ValueError):
            continue
        if sid in valid:
            out.add(sid)
    return out


def _enemy_bfs_dist(adj, start, blocked=()):
    """沿无向邻接 adj 做 BFS → {可达点位: 步数}（start 恒在表内=0）。

    blocked 里的点既不作为中转也不作为终点（其它敌实例当前占点）。
    """
    try:
        start = int(start)
    except (TypeError, ValueError):
        return {}
    blocked = {int(x) for x in blocked or ()}
    dist = {start: 0}
    if start in blocked:
        return dist
    queue = [start]
    while queue:
        cur = queue.pop(0)
        for nxt in sorted(adj.get(cur) or set()):
            if nxt in dist or nxt in blocked:
                continue
            dist[nxt] = dist[cur] + 1
            queue.append(nxt)
    return dist


def _enemy_undirected_routes(routes, map_ids=None):
    """5002 route → 无向邻接表（只在已知点位集合 map_ids 内建边）。

    A2.2 103 的 BFS 口径：5002.route 常按单向存储（mission_team_move
    0x... 也把反向边当相邻），这里统一按「邻接」无向建边，避免方向差异
    改变最近点/首跳。
    """
    if map_ids is None:
        map_ids = set()
        for k in (routes or {}):
            try:
                map_ids.add(int(k))
            except (TypeError, ValueError):
                continue
    out = {int(s): set() for s in map_ids}
    for raw_sid, nbs in (routes or {}).items():
        try:
            sid = int(raw_sid)
        except (TypeError, ValueError):
            continue
        if sid not in out:
            continue
        for raw_n in nbs or ():
            try:
                nxt = int(raw_n)
            except (TypeError, ValueError):
                continue
            if nxt not in out or nxt == sid:
                continue
            out[sid].add(nxt)
            out[nxt].add(sid)
    return out


def _clear_enemy_fields(row):
    """清空点位行的敌方字段（A2.1 清理集合）。"""
    if not isinstance(row, dict):
        return
    health = _unit_spot_health(row)
    had_enemy = _spot_has_enemy_units(row)
    row["enemy_team_id"] = 0
    row["enemy_instance_id"] = 0
    row["boss_hp"] = 0
    row["enemy_hp_percent"] = 0.0
    row["enemy_ai"] = 0
    row["enemy_ai_para"] = ""
    shared = (None if health else 0.0) if had_enemy else row.get("hp_percent", 0.0)
    _project_unit_spot_health(row, health, shared=shared)


def _ensure_enemy_spot_row(rows, mid, sid):
    """取 / 补 sid 的点位行（只补空点位行，不覆盖已有行）。"""
    try:
        sid = int(sid)
    except (TypeError, ValueError):
        return None
    for row in rows:
        try:
            if int(row.get("spot_id") or 0) == sid:
                return row
        except (TypeError, ValueError):
            continue
    bel_map = _battle_belong() or {}
    if sid in bel_map:
        static_bel = bel_map.get(sid)
    else:
        static_bel = 0
        for rsid, b, _typ, _route, _enemy, _pkg in _map_spots(mid):
            if int(rsid) == sid:
                static_bel = b
                break
    row = {
        "spot_id": sid, "team_id": 0, "sangvis_team_id": 0,
        "vehicle_with_user_id": 0, "enemy_team_id": 0,
        "enemy_instance_id": 0, "boss_hp": 0,
        "enemy_hp_percent": 0.0, "enemy_ai": 0, "enemy_ai_para": "",
        **_spot_hostage_fields(mid, sid),
        "belong": _spot_row_belong(static_bel),
        "supply_count": 0, "fix_count": 0,
        "if_random": _spot_if_random(mid, sid),
        "ally_instance_ids": [], "squad_instance_ids": [],
        "seed": _battle_seed(),
    }
    rows.append(row)
    return row


def _guard_home(mid, inst, instances):
    """新局按实例记出生点；旧局只有初始点、模板和实例身份都对上才回填。"""
    iid, spot, team = inst["iid"], inst["spot"], inst["team"]
    homes = _BATTLE.get("guard_home")
    if "guard_home" in _BATTLE:
        home = _fi_int(homes.get(str(iid))) if isinstance(homes, dict) else 0
        return home if home > 0 else spot
    if (iid <= 0 or _fi_int(inst["row"].get("enemy_instance_id")) != iid
            or _map_spot_enemy_team(mid, iid) != team
            or sum(x["iid"] == iid for x in instances) != 1):
        return spot
    dead = {_fi_int(x) for x in _BATTLE.get("ach_killed_enemy_iids") or []}
    if iid in dead:
        return spot
    # 同模板可能另有守卫阵亡；击杀实例记录不全时才按模板保守退回。
    if any(_fi_int(x) == team for x in _BATTLE.get("killed_enemy_teams") or []):
        if not dead or len(dead) != _fi_int(_BATTLE.get("enemy_kills")):
            return spot
    return iid


def _guard_routes(mid, routes, valid, person=4):
    """原始有向路只作输入。按本局耐久、标记和目标准入实时过滤入边。"""
    denied = field.closed_spots(mid, person)
    return {s: {n for n in routes.get(s, ()) if n in valid and n not in denied} for s in valid}


def _special_203_hop(inst, routes):
    """203 独立于警戒、巡逻及普通扩张。尚无可验证的分叉选择规则。"""
    return 0


def _guard_wire_rows(rows, *, homes=None):
    """506 ShowGuardInfo 解析中心,半径。只投影回包，不写回 5035 参数或战局。"""
    out = []
    legacy = None
    for source in rows:
        r = dict(source)
        if (r.get("enemy_team_id") and "hp_percent" in r
                and not _spot_has_friendly_residents(r)):
            # 混编行保留己方共享血量与敌方投影两个字段；纯敌方行才同步投影。
            r["hp_percent"] = r["enemy_hp_percent"] = _enemy_row_hp_percent(r)
        ai = _mi_int(r, "enemy_ai")
        raw = str(r.get("enemy_ai_para") or "")
        param, _, buff = raw.partition("|")
        prefix = buff + "@" if buff and ai in (201, 202) else ""
        if ai == 201:
            r["enemy_ai_para"] = prefix + param
        elif ai in (102, 202):
            if "," in param:
                r["enemy_ai_para"] = prefix + param
                out.append(r)
                continue
            radius = _fi_int(param)
            sid = _mi_int(r, "spot_id") or _mi_int(r, "to_spot_id")
            iid = _fi_int(r.get("enemy_instance_id")) or sid
            mid = _BATTLE.get("mission_id")
            if homes is None and "guard_home" not in _BATTLE and legacy is None:
                legacy = _runtime_enemy_instances(mid) or []
            if homes is None:
                home = _guard_home(mid, {"iid": iid, "spot": sid, "row": r,
                                         "team": _mi_int(r, "enemy_team_id")}, legacy)
            else:
                home = _fi_int(homes.get(str(iid))) or sid
            if home > 0 and (radius > 0 or param == "0"):
                r["enemy_ai_para"] = prefix + "%d,%d" % (home, radius)
        out.append(r)
    return out


def _guard_next_hop(adj, spot, home, radius, friendly_spots, other_enemy):
    """以出生点圈定警戒区，按当前位置和可通行路径选择一步。"""
    if radius <= 0 or spot in friendly_spots or home not in adj:
        return 0
    if radius == 99:
        goals = friendly_spots & adj.keys()
    else:
        area = _enemy_bfs_dist(adj, home)
        goals = {sid for sid in friendly_spots if sid in area and area[sid] <= radius}
    if not goals:
        return _route_next_hop(adj, spot, {home}, blocked=other_enemy)
    dist = _enemy_bfs_dist(adj, spot, blocked=other_enemy)
    reachable = goals & dist.keys()
    if not reachable:
        # 区内还有我方目标，但其它敌队堵路：原地等待，不切换为归位。
        return 0
    nearest = min(reachable, key=lambda sid: (dist[sid], sid))
    return _route_next_hop(adj, spot, {nearest}, blocked=other_enemy)


def _enemy_phase():
    return [_mi_int(_BATTLE, "mission_id"), _BATTLE.get("battle_started_ns") or _battle_seed(),
            _mi_int(_BATTLE, "turn") or 1]


_CONTACT_ERROR = {"__raw_text__": "error:202|接战未结束或战局不匹配。"}


def _contact_matches(uid, req, contact):
    if not isinstance(req, dict) or str(uid) != str(_BATTLE.get("uid") or uid):
        return False
    mid, started, turn = contact["phase"]
    expected = {"mission_id": mid, "battle_started_ns": started, "turn": turn,
                "seed": contact.get("seed", _BATTLE.get("seed")),
                "enemy_instance_id": contact["enemy_instance_id"],
                "enemy_team_id": contact["enemy_team_id"]}
    for field in _BATTLE_PERSON_FIELDS:
        expected[field] = contact.get(field, 0)
    return all(k not in req or str(req[k]) == str(v) for k, v in expected.items())


def _contact_key(spot, iid):
    return "%d:%d" % (spot, iid)


def _defense_members(player, field, tid):
    """按实例取本场成员。铁血编成存于槽位，载具外层键不一定等于实例号。"""
    if field == "team_id":
        members = [g for g in player.get("gun_with_user_info") or []
                   if _fi_int(g.get("team_id")) == tid]
    elif field == "sangvis_team_id":
        slots = [t.get("info") for t in player.get("sangvis_team_with_user_info") or []
                 if _fi_int(t.get("team_id")) == tid]
        if len(slots) != 1 or not isinstance(slots[0], dict):
            return {}
        ids = [_fi_int(slot.get("sangvis_with_user_id")) for slot in slots[0].values()
               if isinstance(slot, dict) and _fi_int(slot.get("sangvis_with_user_id"))]
        members = [s for s in player.get("sangvis_with_user_info") or [] if _fi_int(s.get("id")) in ids]
        if len(members) != len(ids):
            return {}
    else:
        members = [v for v in (player.get("vehicle_with_user_info") or {}).values()
                   if _fi_int(v.get("id")) == tid]
    snapshot = {str(_fi_int(m.get("id"))): _fi_int(m.get("max_life")) for m in members
                if 0 < _fi_int(m.get("id")) < 2**63}
    return snapshot if len(snapshot) == len(members) else {}


def _pending_contacts():
    # 兼容升级前保存的单场。只在恢复旧局时补取一次名单。
    previous = _BATTLE.pop("enemy_contact", None)
    if previous:
        previous.update(field="team_id", seed=_BATTLE.get("seed"),
                        members=_defense_members(state.load(), "team_id", previous["team_id"]))
        key = _contact_key(previous["spot_id"], previous["enemy_instance_id"])
        _BATTLE.setdefault("enemy_contacts", {})[key] = previous
    return _BATTLE.get("enemy_contacts") or {}


def _active_contacts():
    """有可验证防守成员名单的待结接战。

    player=None 的直接移动只生成测试/诊断用接触记录，不能解析成员，也不应
    阻塞真实回合阶段；真实 startEnemyTurn 总会传入玩家档并写入成员名单。
    返回原账本引用，调用方的 pop 必须真正移除待结项。
    """
    contacts = _pending_contacts()
    if isinstance(contacts, dict):
        for key, item in list(contacts.items()):
            if not isinstance(item, dict) or not item.get("members"):
                contacts.pop(key, None)
    return contacts if isinstance(contacts, dict) else {}


def _contact_stage(step):
    """只有未结战局和冲突的换阶段操作互斥。读盘、重送和整关撤退另有入口。"""
    def decorate(fn):
        @wraps(fn)
        def checked(uid, req):
            with state._lock:
                if _BATTLE_STATE_PATH.with_suffix(".reinforce").exists():
                    try:
                        _recover_contact(reinforce=True)
                    except OSError:
                        return {"__raw_text__": "error:202|部署保存失败，请重试。"}
                _recover_contact()
                pending = _active_contacts()
                if _BATTLE.get("range_pending") and step != "abort":
                    return _CONTACT_ERROR
                if step == "abort":
                    return fn(uid, req)
                if pending:
                    # 已结束的我方回合原样重送只读当前盘面，不能重跑占点、补给。
                    if (step == "finish_player" and not req and _BATTLE.get("turn_ended")
                            and str(uid) == str(_BATTLE.get("uid"))):
                        return {"spot_act_info": _guard_wire_rows(_battle_spot_act())}
                    return _CONTACT_ERROR
                if step == "start":
                    return fn(uid, req)
                last = _BATTLE.get("enemy_receipt")
                if (last and not _BATTLE.get("mission_id") and step == "next"
                        and ("mission_lose_result" in last.get(step, {})
                             or "mission_win_result" in last.get(step, {}))
                        and _contact_matches(uid, req, last)):
                    return deepcopy(last[step])
                if not last or last["phase"][:2] != _enemy_phase()[:2]:
                    return fn(uid, req)
                if "next" in last and (step not in ("end", "next") or _BATTLE.get("turn_ended")
                                       or _mi_int(_BATTLE, "turn") != last["phase"][2] + 1):
                    return fn(uid, req)
                if not _contact_matches(uid, req, last):
                    return _CONTACT_ERROR
                if step in last:
                    return deepcopy(last[step])
                if step not in ("end", "next") or (step == "next" and "end" not in last):
                    return _CONTACT_ERROR
                before = deepcopy(_BATTLE)
                try:
                    reply = fn(uid, req)
                    last[step] = deepcopy(reply)
                    _commit_contact()
                    return reply
                except Exception:
                    if _BATTLE.get("mission_id"):
                        _BATTLE.clear()
                        _BATTLE.update(before)
                    raise
        return checked
    return decorate


def _contact_teams(mid, rows):
    """仅近战主队可接战。同行的友军和重装保留，专属玩法仍走原结算。"""
    from . import battle_settle as bs, rogue_card, roast_event
    simulation = mid in range(1101, 1107) or mid in range(1201, 1204) or mid in range(1501, 1504)
    if (_BATTLE.get("daily_spot_id") or mid in minigame_t2.GROUP
            or mid in zlsr_event.MISSIONS or mid in rogue_card.MISSIONS or mid in roast_event.MISSIONS
            or (bs.SIMULATION_MISSION_MIN <= mid <= bs.SIMULATION_MISSION_MAX and not simulation)):
        return {}
    teams = {}
    for row in rows:
        if not isinstance(row, dict) or _mi_int(row, "belong") in (99, 100):
            continue
        sid = _mi_int(row, "spot_id")
        main = [(k, _fi_int(row.get(k))) for k in _BATTLE_PERSON_FIELDS if _fi_int(row.get(k)) > 0]
        if main:
            teams[sid] = main[0] if len(main) == 1 and sid not in teams else None
    return {sid: team for sid, team in teams.items() if team}

def _mission_enemy_defaults(mid, instances):
    """506 EnemyTeamInfo.get_teamAi：专属 AI 优先；否则驻守 999 或采用本关默认。"""
    try:
        mission = _mission_row(mid)
    except OSError:
        return 0, set()
    if not mission:
        return 0, set()
    mode = mission.get("enemy_ai_type")
    # 5089 夜战 -1 的图标为 ai_random，描述隐藏轨迹。仅在真实夜战采用。
    if mode not in (2, 3, 4) and not (mode == -1 and mission.get("special_type") == 1):
        return 0, set()
    # 5035 缺行也会从 _enemy_team_ai 得到 0，必须实查第 5 列驻守位和第 10 列。
    teams = {inst["team"] for inst in instances}
    eligible = {r[0] for r in _stc_objs("5035") if isinstance(r, list) and len(r) > 11
                and r[0] in teams and r[5] == 0 and r[10] == 0}
    return mode, eligible


def _patrol_hop(inst, para, last, adj, forward, blocked, defenders):
    """警戒只偏离路线一格。记住离开时的点及入边，回到该点后继续原方向。"""
    spot = inst["spot"]
    if last.get("to") != spot:
        last = {}
    previous = last.get("patrol_from", last.get("from"))
    home = last.get("patrol_home")
    if home:
        if previous:
            inst["patrol_from"] = previous
        if home in forward.get(spot, ()) and home not in blocked:
            return home
        inst["patrol_home"] = home
        return 0
    nxt = _enemy_route_successor(para, spot, previous, patrol=True)
    if not nxt:
        return 0
    alerts = forward.get(spot, set()) & defenders - blocked
    if alerts and nxt not in alerts:
        # 被吸引后不能沿单行线越过巡逻边界、无法返回。
        nearby = [n for n in alerts if spot in forward.get(n, ())]
        if nearby:
            inst["patrol_home"] = spot
            if previous:
                inst["patrol_from"] = previous
            return min(nearby)
    if nxt in adj.get(spot, ()) and nxt not in blocked:
        return nxt
    if previous and previous != spot:
        inst["patrol_from"] = previous
    return 0


def _locked_npc_hop(para, adj, spot, blocked):
    """5089 锁定只认 5035 指定的在场友军模板，跟随其实时点位。"""
    npc = _fi_int(para.partition(":")[0])
    if npc <= 0:
        return 0
    targets = {_mi_int(a, "spot_id") for a in _BATTLE.get("ally_instances") or []
               if _mi_int(a, "ally_team_id") == npc and _percent(a, "hp_percent") > 0
               and field.npc_side(a) == 1 and _mi_int(a, "spot_id") in adj}
    return _route_next_hop(adj, spot, targets, blocked=blocked - targets)


def _hostile_npcs(mid):
    """5061 initial_type=2 的敌对实例。专用小游戏有独立的换边与碰撞处理。"""
    if not mid or mid in minigame_t2.GROUP:
        return []
    result = []
    for unit in _BATTLE.get("ally_instances") or []:
        iid = _fi_int(unit.get("ally_instance_id"))
        team = _mi_int(unit, "ally_team_id")
        if not iid or not team or _percent(unit, "hp_percent") <= 0:
            continue
        cfg = _ally_team_cfg(team)
        if cfg and _ally_side(unit, cfg) == 2:
            result.append((unit, cfg))
    return result


def _hostile_npc_ids(mid):
    """敌对 NPC 与友军共用 ally_instance_ids，阵营须按原始实例识别。"""
    return {_fi_int(a.get("ally_instance_id")) for a, _ in _hostile_npcs(mid)}


def _hostile_npc_turn(mid):
    """沿用 ally_instance_id 和 ally_move，不将 NPC 写成人形敌队或提前改色。"""
    from .battle_settle import _move_ally_spot_row

    actors = _hostile_npcs(mid)
    if not actors:
        return []
    rows = {_mi_int(r, "spot_id"): r for r in _battle_spot_act()}
    raw = _map_spot_routes(mid)
    valid = set(raw)
    direct = _guard_routes(mid, raw, valid, 5)
    red = {_mi_int(r, "spot_id") for r, _ in actors}
    red.update(s for s, r in rows.items() if r.get("enemy_team_id"))
    targets = {s for s, r in rows.items()
               if _spot_has_friendly_units(r) or r.get("squad_instance_ids")} - red
    allies = {_fi_int(a.get("ally_instance_id")): a for a in _BATTLE.get("mission_ally_spots") or []}
    previous = _BATTLE.get("npc_patrol") or {}
    history = {}
    moves = []
    rng = random.Random("npc:%d:%d:%d" % (mid, _battle_seed(), _mi_int(_BATTLE, "turn")))
    for unit, cfg in sorted(actors, key=lambda pair: pair[0]["spot_id"]):
        iid = _fi_int(unit.get("ally_instance_id"))
        src = _mi_int(unit, "spot_id")
        ids = rows.get(src, {}).get("ally_instance_ids") or []
        if (src not in valid or ids != [iid] or iid not in allies
                or _mi_int(rows[src], "enemy_team_id")
                or any(_mi_int(rows[src], k) for k in _BATTLE_PERSON_FIELDS)
                or _mi_int(allies[iid], "spot_id") != src):
            continue
        ai = _fi_int(cfg["ai"].split(";")[-1])
        para = cfg["ai_content"].split(";")[-1]
        occupied = red - {src}
        dst = 0
        if ai in (101, 104):
            inst = {"spot": src}
            if ai == 104 or not direct[src].intersection(targets):
                path = field.patrol_routes(mid, src, para, previous.get(str(iid), {}), direct, 5)
                dst = _patrol_hop(inst, para, previous.get(str(iid), {}), path, direct,
                                  occupied | targets, set())
                history[str(iid)] = {"from": inst.get("patrol_from", src), "to": dst or src}
            elif str(iid) in previous:
                history[str(iid)] = previous[str(iid)]
        elif ai == 102:
            dst = _guard_next_hop(direct, src, iid, _fi_int(para), targets, occupied)
        elif ai == 103:
            owners = _battle_belong()
            goals = {s for s in valid if owners.get(s) != 2}
            dst = _route_next_hop(direct, src, goals, blocked=occupied | targets, rng=rng)
        elif ai == 106:
            dst = _locked_npc_hop(para, direct, src, occupied | targets)
        elif ai == 203:
            dst = _special_203_hop(unit, direct)
        if not dst or dst in red or dst in targets:
            continue
        _move_ally_spot_row(iid, src, dst, capture=False)
        allies[iid]["spot_id"] = unit["spot_id"] = dst
        red.remove(src)
        red.add(dst)
        if dst not in direct[src]:
            field.record_transfer(src, dst, iid, 5)
            continue
        hf = _spot_hostage_fields(mid, dst)
        moves.append(dict(ally_instance_id=iid, from_spot_id=src, to_spot_id=dst,
                          hp_percent=_percent(unit, "hp_percent"),
                          hostage_id=hf["hostage_id"], hostage_hp=hf["hostage_hp"]))
    _BATTLE["npc_patrol"] = history
    return moves


def _enemy_hq_steps(mid, routes):
    """从我方初始指挥部沿反向边求最短距离。占位只影响本步能否走，不改变进攻方向。"""
    incoming = {s: [] for s in routes}
    for sid, targets in routes.items():
        for target in targets:
            incoming[target].append(sid)
    queue = [s for s, owner, kind, *_ in _map_spots(mid)
             if owner == 1 and kind == 1 and s in routes]
    distance = dict.fromkeys(queue, 0)
    for sid in queue:
        for source in incoming[sid]:
            if source not in distance:
                distance[source] = distance[sid] + 1
                queue.append(source)
    return distance


def _enemy_move_turn(mid, endpoint="Mission/startEnemyTurn", *, persist=True, player=None, retry_spots=None):
    """Mission/startEnemyTurn：每个存活敌方实例至多走一步（返回 enemy_move）。

    口径（规格 A2.2）：
      · 101/201 闭环或往返，按相邻路线移动，可响应一格内的普通梯队并归位；
      · 103 沿开放的有向 route BFS 到最近的非敌占（belong != 2）、
        无其它敌方点位，走第一跳；驻守梯队只可作目标，不能作为中转，
        同距随机，按轮初点位处理并实时更新占位，找不到则原地不动；
      · 102/202 按守点和配置半径筛选目标，追近一步、相邻接战；
        区内没有我方单位时逐步归位。
      · 106 锁定指定 NPC。无专属且非驻守则按本关策略，含夜战与活动。
      · 只改行上敌方字段（旧行清空、目标行写入，保留 iid），不动 belong。
    """
    try:
        mid = int(mid or 0)
    except (TypeError, ValueError):
        return []
    if not mid:
        return []
    pending_contacts = _pending_contacts()
    if pending_contacts:
        # 守军行已被结算/败场清理时，遗留接战记录不能永久卡死敌军移动。
        rows_pending = _BATTLE.get("spot_act_info") or []
        for contact in pending_contacts.values():
            if not isinstance(contact, dict):
                continue
            sid_c = _mi_int(contact, "spot_id")
            field_c = contact.get("field") or "team_id"
            row_c = next((r for r in rows_pending if isinstance(r, dict)
                          and _mi_int(r, "spot_id") == sid_c), None)
            if isinstance(row_c, dict) and _fi_int(row_c.get(field_c)) > 0:
                return []
    runtime = _runtime_enemy_instances(mid)
    if runtime is None:
        return []
    if not runtime:
        _BATTLE["enemy_turn_moves"] = {}
        _BATTLE[_ENEMY_PATROL_GOALS_KEY] = {}
        _BATTLE[_ENEMY_PATROL_PROGRESS_KEY] = {}
        _BATTLE["guard_home"] = {}
        return []
    rows = _BATTLE.get("spot_act_info") or []
    spot_rows = {}
    friendly_spots = set()
    for row in rows:
        if not isinstance(row, dict):
            continue
        try:
            sid = int(row.get("spot_id") or 0)
        except (TypeError, ValueError):
            continue
        if not sid:
            continue
        if sid not in spot_rows:
            spot_rows[sid] = row
        if _spot_has_friendly_units(row) or row.get("squad_instance_ids"):
            friendly_spots.add(sid)
    raw_routes = _map_spot_routes(mid) or {}
    map_ids = set()
    for k in raw_routes.keys():
        try:
            map_ids.add(int(k))
        except (TypeError, ValueError):
            continue
    if not map_ids:
        for r in _map_spots(mid) or []:
            try:
                map_ids.add(int(r[0]))
            except (TypeError, ValueError, IndexError):
                continue
    valid_ids = set(map_ids) | set(spot_rows.keys())
    hostile = {_mi_int(unit, "spot_id") for unit, _ in _hostile_npcs(mid)}
    friendly_spots -= hostile
    defenders = _contact_teams(mid, rows)
    guard_adj = _guard_routes(mid, raw_routes, valid_ids)
    bel = _battle_belong() or {}
    # 5002 点位 meta（类型/静态归属）：3 进攻找 type==1 我方指挥部，103 兜底
    # 归属；缺表/坏行忽略。
    map_bel = {}
    hq_goals = set()
    for rec in _map_spots(mid) or []:
        try:
            sid_m = int(rec[0])
            bel_m = int(rec[1])
            typ_m = int(rec[2])
        except (IndexError, KeyError, TypeError, ValueError):
            continue
        map_bel[sid_m] = bel_m
        if typ_m == 1:
            hq_goals.add(sid_m)
    hq_goals = {
        sid_m for sid_m in hq_goals
        if _spot_row_belong(bel.get(sid_m, map_bel.get(sid_m, 0))) == 1
    }

    def _bel_of(sid_m):
        """点位当前归属归一（运行时表优先，缺则行 belong / 5002 静态列）。"""
        if sid_m in bel:
            return _spot_row_belong(bel.get(sid_m))
        rrow = spot_rows.get(sid_m)
        if isinstance(rrow, dict) and "belong" in rrow:
            return _spot_row_belong(rrow.get("belong"))
        if sid_m in map_bel:
            return _spot_row_belong(map_bel.get(sid_m))
        return 3

    # 移动发生在占领合并之前。同点重复的敌方实例只行动一次，留守单位仍分行。
    unique = {}
    for inst in runtime:
        key = (inst['spot'], inst['iid'], inst['team'])
        first = unique.setdefault(key, inst)
        if first is inst or first['row'] is inst['row']:
            continue
        dst, src = first['row'], inst['row']
        backup = src.get('enemy_hp_percent')
        if not _valid_enemy_hp(dst.get('enemy_hp_percent')) and _valid_enemy_hp(backup):
            dst['enemy_hp_percent'] = backup
            if not _valid_enemy_hp(dst.get('hp_percent')) and not _spot_has_friendly_residents(dst):
                dst['hp_percent'] = backup
        _clear_enemy_fields(src)
    instances = sorted(unique.values(), key=lambda x: (int(x["iid"]), int(x["spot"])))
    # 101/201 待追 waypoint / 路线进度账本：只保留仍存活的敌实例
    # （被击破/旧局残留清掉）。
    patrol_goals = _enemy_patrol_goal_map()
    patrol_progress = _enemy_patrol_progress_map()
    alive_iids = {str(int(inst["iid"])) for inst in instances}
    for raw_iid in list(patrol_goals.keys()):
        if raw_iid not in alive_iids:
            patrol_goals.pop(raw_iid, None)
    for raw_iid in list(patrol_progress.keys()):
        if raw_iid not in alive_iids:
            patrol_progress.pop(raw_iid, None)
    denied = field.closed_spots(mid, 4)
    raw_adj = _enemy_undirected_routes(raw_routes, valid_ids)
    adj = {sid_m: (set(targets) - denied)
           for sid_m, targets in raw_adj.items()}
    steps = _enemy_hq_steps(mid, guard_adj)
    mode, defaults = _mission_enemy_defaults(mid, instances)
    last_moves = _BATTLE.get("enemy_turn_moves") or {}
    rng = (random.Random("%d:%d:%d" % (mid, _battle_seed(), _mi_int(_BATTLE, "turn")))
           if hasattr(random, "Random") else None)

    def _choose(seq):
        if rng is None:
            return random.choice(seq)
        return rng.choice(seq)

    initial_spots = {}
    for inst in instances:
        initial_spots[str(inst["iid"])] = int(inst["spot"])
    # 只沿用仍在战场的守卫，不把移动清源、夜战投影或出兵提示当成生死事件。
    guard_home = {}
    moves = []
    waiting = {}
    # 与 main/PR5 基线一致，按实例 ID 升序结算；同回合先后占用由 blocked 判定。
    ready = list(reversed(instances))
    if retry_spots is not None:
        # 只有 506 明确请求续步才重看争点。首批已走过的实例不再行动。
        counts = _BATTLE.get("move_steps", {}).get(str(_enemy_phase()[2]), {}).get("4", {})
        ready = [r for r in ready if str(r["iid"]) not in counts
                 and guard_adj[r["spot"]] & retry_spots]
        guard_home.update(_BATTLE.get("guard_home") or {})
    moved = set()
    while ready:
        inst = ready.pop()
        iid, spot, row, team = inst["iid"], inst["spot"], inst["row"], inst["team"]
        # 同行混编时敌方实例仍可离点（只携带自身敌方投影离开），不能因
        # 行上残留己方字段被整体跳过。
        if iid in moved:
            continue
        # 有效 AI 三级优先；目标行显示值仍写 5035 原始 ai。
        eai, epara = _effective_enemy_ai(mid, team, row)
        if not _enemy_team_ai(team)[0]:
            # 敌队未配置 AI 时，兼容旧档/合成行显式携带的实例 AI。
            row_ai, row_para = _enemy_row_ai_values(row, team)
            if row_ai:
                eai, epara = _normalize_enemy_ai_code(row_ai), str(row_para or "")
        raw_ai, raw_para = _enemy_ai_for_instance(row, team)
        if not _stc_objs("5035"):
            eai, epara = 0, ""
        elif (eai and _enemy_team_ai(team)[0] == 0
              and _enemy_team_if_stay(team) == 0
              and _mission_enemy_ai_type(mid) == -1 and not mode):
            # 夜战 -1 只在真实夜战关卡生效；非夜战未知值不退化成随机。
            eai, epara = 0, ""
        other_enemy = hostile | {x["spot"] for x in instances if x is not inst}
        hidden = set()
        if eai in (201, 202):
            hidden = field.hidden_spots(spot_rows, epara.partition("|")[2])
        contact_targets = set(defenders) - hidden
        blocked_friendly = friendly_spots - contact_targets
        blocked = other_enemy | blocked_friendly
        target = 0
        transfer = False
        home_target = 0
        last_patrol = last_moves.get(str(iid)) if isinstance(last_moves.get(str(iid)), dict) else {}
        if (eai in (101, 201) and last_patrol.get("to") == spot
                and last_patrol.get("patrol_home")):
            try:
                patrol_home = int(last_patrol.get("patrol_home") or 0)
            except (TypeError, ValueError):
                patrol_home = 0
            if patrol_home:
                if (patrol_home in (adj.get(spot) or set())
                        and patrol_home not in blocked):
                    home_target = patrol_home
                    previous = last_patrol.get("patrol_from", last_patrol.get("from"))
                    if previous:
                        inst["patrol_from"] = previous
                else:
                    inst["patrol_home"] = patrol_home
                    home_target = -1
        if home_target > 0:
            target = home_target
        elif home_target < 0:
            target = 0
        elif eai in (2, 4):
            cands = sorted(
                n for n in (adj.get(spot) or set())
                if n in valid_ids and n != spot and n not in blocked)
            if cands:
                target = int(_choose(cands))
        elif eai == 3:
            goals = {sid_m for sid_m in hq_goals
                     if sid_m in valid_ids and sid_m != spot
                     and sid_m not in blocked}
            if goals:
                hop = _route_next_hop(adj, spot, goals, blocked=blocked)
                if (hop and hop != spot and hop in valid_ids
                        and hop not in blocked):
                    target = int(hop)
            if not target:
                cur_step = steps.get(spot)
                if cur_step is not None:
                    choices = sorted(
                        int(sid_m) for sid_m in guard_adj.get(spot, set())
                        if sid_m in valid_ids and sid_m != spot
                        and sid_m not in blocked
                        and steps.get(sid_m) == cur_step - 1)
                    if choices:
                        target = int(_choose(choices))
        elif eai in (101, 201):
            gkey = str(iid)
            pts, ring, closed = _enemy_patrol_route_layout(epara)
            route_sig = _enemy_patrol_route_signature(pts)
            entry = _enemy_patrol_progress_entry(
                patrol_progress, gkey, pts, ring, spot)
            # 待追 waypoint 清理/到达结算：进度下标按出现序号推进（重复点
            # 按下一次出现前进），不再每回合用当前点首次出现反查。
            goal = int(patrol_goals.get(gkey, 0) or 0)
            if goal and (goal == spot or goal not in valid_ids):
                # 已到达待追 waypoint / 旧状态越界：清目标。到达时把进度
                # 下标推进到目标出现序号，下回合从新下标取路线下一项。
                patrol_goals.pop(gkey, None)
                if goal == spot and entry is not None:
                    gi = entry.pop("goal_index", None)
                    if gi is None:
                        gi = _enemy_patrol_occurrence(
                            ring, goal, after_index=entry.get("index"),
                            closed=closed)
                    if gi is not None:
                        entry["index"] = int(gi)
                elif entry is not None:
                    entry.pop("goal_index", None)
                goal = 0
            if entry is not None and not goal:
                entry.pop("goal_index", None)
            if entry is not None and goal and "goal_index" not in entry:
                # 旧状态/恢复态只有待追 spot：补出现序号（优先进度之后的
                # 下一次出现；重复点在路线上不会退回首次出现）。
                gi = _enemy_patrol_occurrence(
                    ring, goal, after_index=entry.get("index"),
                    closed=closed)
                if gi is not None:
                    entry["goal_index"] = int(gi)
            if entry is None and goal and ring:
                # 当前点不在路线但已有待追 waypoint（旧状态迁移）：按目标
                # 出现序号建立进度锚点，到达后能继续取下一项。
                gi = _enemy_patrol_occurrence(ring, goal, closed=closed)
                if gi is not None:
                    entry = {"route": route_sig, "index": int(gi),
                             "dir": 1, "goal_index": int(gi)}
                    patrol_progress[gkey] = entry
            # 周边 1 格警戒：相邻的可见我方接战目标 → 优先走向它（最小 spot_id）。
            adj_friendly = sorted(
                n for n in (adj.get(spot) or set())
                if n in valid_ids and n != spot and n not in blocked
                and n in contact_targets)
            if adj_friendly:
                target = int(adj_friendly[0])
                if not goal:
                    # 走向路线外/非待追相邻我方点：同时把由当前路线进度
                    # 推导的下一路线 waypoint 写入待追账本（当前点不在
                    # 路线/下一项不可用时退回最近路线点）；碰撞判负（清
                    # 己方字段、保留敌行）后下回合能走回路线继续巡逻。
                    nxt_idx = _enemy_patrol_take_next_step(
                        ring, closed, entry)
                    nxt_spot = (int(ring[nxt_idx])
                                if nxt_idx is not None else 0)
                    if (nxt_spot and nxt_spot != spot
                            and nxt_spot in valid_ids):
                        goal = nxt_spot
                        patrol_goals[gkey] = goal
                        entry["goal_index"] = int(nxt_idx)
                    else:
                        dist = _enemy_bfs_dist(adj, spot,
                                               blocked=blocked)
                        best = None
                        for ridx, rsid in enumerate(ring):
                            rsid = int(rsid)
                            if (rsid == spot or rsid not in valid_ids
                                    or rsid in other_enemy):
                                continue
                            d = dist.get(rsid)
                            if d is None:
                                continue
                            cand = ((d, ridx), ridx, rsid)
                            if best is None or cand[0] < best[0]:
                                best = cand
                        if best is not None:
                            goal = int(best[2])
                            patrol_goals[gkey] = goal
                            if entry is None:
                                entry = {"route": route_sig,
                                         "index": int(best[1]), "dir": 1}
                                patrol_progress[gkey] = entry
                            entry["goal_index"] = int(best[1])
                if not goal or int(target) != int(goal):
                    inst["patrol_home"] = spot
            else:
                if not goal:
                    nxt_idx = _enemy_patrol_take_next_step(
                        ring, closed, entry)
                    nxt_spot = (int(ring[nxt_idx])
                                if nxt_idx is not None else 0)
                    if (nxt_spot and nxt_spot != spot
                            and nxt_spot in valid_ids):
                        # 路线下一项（可能非邻接）：记为待追 waypoint 并写入
                        # _BATTLE 账本；越界/无下一项不记录也不跳过。
                        goal = nxt_spot
                        patrol_goals[gkey] = goal
                        if entry is None:
                            entry = {"route": route_sig,
                                     "index": int(nxt_idx), "dir": 1}
                            patrol_progress[gkey] = entry
                        entry["goal_index"] = int(nxt_idx)
                if goal and goal not in other_enemy:
                    if goal in (adj.get(spot) or set()):
                        # 邻接目标：直接走进去（每回合仍只走一格）。
                        target = goal
                    else:
                        # 非邻接：沿 5002 无向邻接向它走第一跳（不穿
                        # other_enemy；无路/被挡原地等待，保留待追目标）。
                        hop = _route_next_hop(adj, spot, {goal},
                                              blocked=blocked)
                        if (hop and hop != spot and hop in valid_ids
                                and hop not in blocked):
                            target = int(hop)
                # goal 被其它敌实例占有：原地等待（不跳过，保留待追目标）。
            # 走到待追 waypoint = 到达 → 清目标并按出现序号推进进度；
            # 下回合再从新进度取路线下一项。
            if target and goal and int(target) == int(goal):
                patrol_goals.pop(gkey, None)
                if entry is not None:
                    gi = entry.get("goal_index")
                    if gi is None:
                        gi = _enemy_patrol_occurrence(
                            ring, goal, after_index=entry.get("index"),
                            closed=closed)
                    if gi is not None:
                        entry["index"] = int(gi)
                    entry.pop("goal_index", None)
        elif eai in (102, 202):
            home = _guard_home(mid, inst, instances)
            guard_home[str(iid)] = home
            target = _guard_next_hop(adj, spot, home, _enemy_ai_range(epara),
                                     friendly_spots - hidden, other_enemy | hidden)
        elif eai == 103:
            goals = set()
            for sid_m in valid_ids:
                if sid_m == spot or sid_m in blocked:
                    continue
                if _bel_of(int(sid_m)) == 2:
                    continue
                goals.add(int(sid_m))
            if goals:
                hop = _route_next_hop(adj, spot, goals, blocked=blocked)
                if (hop and hop != spot and hop in valid_ids
                        and hop not in blocked):
                    target = int(hop)
        elif eai == 106:
            goals = _enemy_ai_lock_goals(mid, epara, valid_ids)
            ref_npc = _enemy_ai_target_spot(epara)
            if ref_npc > 0:
                for unit in _BATTLE.get("ally_instances") or []:
                    if (_mi_int(unit, "ally_team_id") == ref_npc
                            and _percent(unit, "hp_percent") > 0
                            and field.npc_side(unit) == 1):
                        gsid = _mi_int(unit, "spot_id")
                        if gsid in valid_ids:
                            goals.add(gsid)
            goals = {g for g in goals if g != spot and g not in other_enemy}
            max_dist = _enemy_ai_target_range(epara)
            if goals and max_dist > 0:
                dist = _enemy_bfs_dist(adj, spot,
                                       blocked=other_enemy | (blocked_friendly - goals))
                goals = {g for g in goals
                         if dist.get(g) is not None and dist[g] <= max_dist}
            if goals:
                hop = _route_next_hop(
                    adj, spot, goals,
                    blocked=other_enemy | (blocked_friendly - goals))
                if (hop and hop != spot and hop in valid_ids
                        and hop not in other_enemy
                        and hop not in (blocked_friendly - goals)):
                    target = int(hop)
        elif eai == 203:
            target = _special_203_hop(inst, guard_adj)
        # 其它（0/1/99/999/104/203/未知）：不动（target=0）。
        if (not target or target == spot or target not in valid_ids
                or target in other_enemy):
            if eai in (101, 201):
                for occupied in guard_adj.get(spot, set()) & other_enemy:
                    waiting.setdefault(occupied, []).append(inst)
            continue
        if retry_spots is not None and (target not in retry_spots
                                        or target not in defenders):
            continue
        if (target in friendly_spots
                and (target not in defenders or target in hidden or transfer)):
            continue
        target_row = spot_rows.get(target)
        if target_row is None:
            target_row = _ensure_enemy_spot_row(rows, mid, target)
            if target_row is None:
                continue
            spot_rows[target] = target_row
        if target in defenders:
            kind, tid = defenders[target]
            members = _defense_members(player, kind, tid) if player is not None else {}
            if player is None or members:
                contact = dict(phase=_enemy_phase(), seed=_BATTLE.get("seed"), enemy_instance_id=iid,
                               enemy_team_id=team, from_spot_id=spot, spot_id=target,
                               field=kind, members=members)
                contact[kind] = tid
                _BATTLE.setdefault("enemy_contacts", {})[_contact_key(target, iid)] = contact
            # player 有值时若目标仅是投影行（无实兵成员）则直接落位，不生成接战。
        moved.add(iid)
        ready.extend(reversed(waiting.pop(spot, [])))
        src_copy = dict(row) if isinstance(row, dict) else {}
        _clear_enemy_fields(row)
        ehp = _enemy_row_hp_percent(src_copy)
        target_health = _unit_spot_health(target_row)
        try:
            boss_hp = int(src_copy.get("boss_hp") or 0)
        except (TypeError, ValueError):
            boss_hp = 0
        target_row["enemy_team_id"] = team
        target_row["enemy_instance_id"] = iid
        target_row["boss_hp"] = boss_hp
        target_row["enemy_hp_percent"] = ehp
        # 旧混编行的共享投影无从归属于具体单位；随点留存，敌血独立。
        # 纯梯队已有可确认的独立血量，仍沿用敌血投影的既有口径。
        units = _spot_person_fields(target_row)
        if ("hp_percent" in target_row and "resident_hp_projection" not in target_row
                and (len(units) > 1 or target_row.get("ally_instance_ids") or target_row.get("squad_instance_ids"))):
            target_row["resident_hp_projection"] = target_row["hp_percent"]
        enemy_shared = ehp if "resident_hp_projection" in src_copy else src_copy.get("hp_percent", ehp)
        target_row["hp_percent"] = target_row.get("resident_hp_projection", enemy_shared)
        _project_unit_spot_health(target_row, target_health)
        target_row["enemy_ai"] = int(raw_ai)
        target_row["enemy_ai_para"] = str(raw_para)
        inst["spot"] = target
        if transfer:
            field.record_transfer(spot, target, iid, 4)
            continue
        tf = _spot_hostage_fields(mid, target)
        try:
            hid = int(target_row.get("hostage_id")
                      if "hostage_id" in target_row else tf.get("hostage_id"))
        except (TypeError, ValueError):
            hid = 0
        try:
            hhp = int(target_row.get("hostage_hp")
                      if "hostage_hp" in target_row else tf.get("hostage_hp"))
        except (TypeError, ValueError):
            hhp = 0
        moves.append({
            "enemy_instance_id": iid,
            "enemy_team_id": team,
            "from_spot_id": spot,
            "to_spot_id": target,
            "hp_percent": float(ehp),
            "hostage_id": hid,
            "hostage_hp": hhp,
            "squad_instance_id": 0,
        })
    if retry_spots is not None and not moved:
        return []
    move_map = {}
    for inst in instances:
        iid = str(inst["iid"])
        if retry_spots is not None and inst["iid"] not in moved and iid in last_moves:
            move_map[iid] = last_moves[iid]
            continue
        move_map[iid] = {
            "from": int(initial_spots.get(iid, inst["spot"])),
            "to": int(inst["spot"]),
        }
        if "patrol_from" in inst:
            move_map[iid]["patrol_from"] = inst["patrol_from"]
        if "patrol_home" in inst:
            move_map[iid]["patrol_home"] = inst["patrol_home"]
    _BATTLE["enemy_turn_moves"] = move_map
    _BATTLE["guard_home"] = guard_home
    if moved:
        print("[battle] enemy move mid=%s moves=%s"
              % (mid, [(m["enemy_instance_id"], m["from_spot_id"],
                        m["to_spot_id"]) for m in moves]), flush=True)
        _battle_settle_log("enemy_move", mid, endpoint,
                           [m["to_spot_id"] for m in moves], "move")
        if persist:
            _persist_battle()
    return moves


def _spot_has_enemy_units(row):
    """点位行是否有敌方单位（enemy_team_id 或 enemy_instance_id 非 0）。"""
    if not isinstance(row, dict):
        return False
    for key in ("enemy_team_id", "enemy_instance_id"):
        try:
            if int(row.get(key) or 0):
                return True
        except (TypeError, ValueError):
            continue
    return False


def _enemy_capture_settle(mid, endpoint="Mission/endEnemyTurn"):
    """Mission/endEnemyTurn：敌方占领结算（己方 `_settle_spot_capture` 的镜像）。

    2026-12-21 用户定案：「任何敌人走进非敌占点，并且在敌方回合回合结束后，
    该路径点归属为敌方。这点和己方梯队的行动逻辑是一样的，只是把己方改成了
    敌方」。口径与 `_capture_candidates` 对称：
      · 先 `_merge_spot_rows(rows)`（同点行合并后才判）；
      · 点位有敌方单位（`_spot_has_enemy_units`：enemy_team_id 或
        enemy_instance_id 非 0）、无己方单位（`_spot_has_friendly_units(row)`
        为假）、当前 belong 归一后不是 99/100 → belong=2，同步
        `_battle_belong()`；
      · changed 只记「非 2→2」的点位（sid 升序）；重复调用幂等；
      · 敌我同点（碰撞）不占领：有己方单位的点跳过，归属留给后续战斗结算。
    日志事件 enemy_capture；落盘 `_persist_battle`。
    """
    try:
        mid = int(mid or 0)
    except (TypeError, ValueError):
        return []
    if not mid:
        return []
    if _active_contacts():
        return []
    rows = _BATTLE.get("spot_act_info") or []
    _merge_spot_rows(rows)
    bel = _battle_belong() or {}
    hostile_ids = _hostile_npc_ids(mid)
    candidates = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        try:
            sid = int(row.get("spot_id") or 0)
            eteam = int(row.get("enemy_team_id") or 0)
            einst = int(row.get("enemy_instance_id") or 0)
        except (TypeError, ValueError):
            continue
        if not sid:
            continue
        npc_ids = row.get("ally_instance_ids") or []
        hostile_npc = (npc_ids and set(npc_ids) <= hostile_ids
                       and not any(_mi_int(row, k) for k in _BATTLE_PERSON_FIELDS))
        if not (eteam or einst or hostile_npc):
            continue
        if (eteam or einst) and _spot_has_friendly_units(row):
            continue
        old = _spot_row_belong(bel.get(sid, row.get("belong")))
        if old in (99, 100):
            continue
        candidates.append((sid, old, row))
    candidates.sort(key=lambda x: x[0])
    changed = []
    for sid, old, row in candidates:
        row["belong"] = 2
        bel[sid] = 2
        if old != 2:
            changed.append(sid)
    if changed:
        print("[battle] enemy capture settle mid=%s spots=%s"
              % (mid, changed), flush=True)
    _battle_settle_log("enemy_capture", mid, endpoint, changed, "capture")
    if not _BATTLE.get("enemy_receipt") or "end" in _BATTLE["enemy_receipt"]:
        _persist_battle()
    return changed


def _enemy_spot_rows(mid, *, index=None):
    """敌方单位 → spot_act_info 行（STC 5002 里带 enemy_team_id 的点位）。

    客户端**不从独立键读敌队**（白天路径）：`RequestStartMissionHandle` 末尾
    (0x209c19c) 调 `DeploymentController::CheckStartMissionEnemyData`(0x209e7a4)，
    后者**重读响应里的 spot_act_info**，逐行取 spot_id / enemy_team_id /
    enemy_instance_id(Long) / boss_hp / enemy_hp_percent(Float) / enemy_ai /
    enemy_ai_para / belong / hostage_* / supply_count，然后
    `new EnemyTeam(instanceId, teamId, ...)` 把敌队挂到点位上。
    行内字段落到 `SpotAction::UpdateInfo`(0x337b5e0) 的槽：
    team_id→+0x18 / enemy_team_id→+0x24 / enemy_instance_id→+0x28(Long) /
    belong→set_belong / seed→+0x68。

    `enemy_instance_id` 取**点位 id**（本图唯一、非 0）——`DeploymentSpotController::
    CheckTeam` 的匹配谓词就是 `spot[0x118][0x28] == enemyTeam[0x20]`
    （b__119_0 反汇编：cmp x19,x8 → cset eq）。
    敌队明细（成员/等级/血量）客户端自己查 stcEnemy_teamList/stcEnemy_in_teamList。
    """
    # A2.2：本场战斗激活时以运行时账本为唯一真源（保留移动后的位置与
    # 初始 enemy_instance_id），不能再用静态 5002 枚举覆盖/复活已击破点。
    runtime = _runtime_enemy_instances(mid)
    if runtime is not None:
        out = []
        bel_map = _battle_belong() or {}
        for inst in sorted(runtime, key=lambda x: (int(x["iid"]), int(x["spot"]))):
            row = dict(inst["row"]) if isinstance(inst["row"], dict) else {}
            sid = int(inst["spot"])
            team = int(inst["team"])
            iid = int(inst["iid"])
            eai, epara = _enemy_ai_for_instance(inst["row"], team)
            tf = _spot_hostage_fields(mid, sid)
            row.update({
                "spot_id": sid,
                "team_id": int(row.get("team_id") or 0),
                "sangvis_team_id": int(row.get("sangvis_team_id") or 0),
                "vehicle_with_user_id": int(row.get("vehicle_with_user_id") or 0),
                "enemy_team_id": team,
                "enemy_instance_id": iid,
                "boss_hp": int(row.get("boss_hp") or 0),
                "enemy_hp_percent": _enemy_row_hp_percent(inst["row"]),
                "hp_percent": _enemy_row_hp_percent(inst["row"]),
                "enemy_ai": eai,
                "enemy_ai_para": epara,
                "belong": _spot_row_belong(
                    row.get("belong", bel_map.get(sid, 0))),
            })
            for k, v in tf.items():
                row.setdefault(k, v)
            row.setdefault("supply_count", 0)
            row.setdefault("fix_count", 0)
            row.setdefault("if_random", _spot_if_random(mid, sid))
            row.setdefault("ally_instance_ids", [])
            row.setdefault("squad_instance_ids", [])
            row.setdefault("seed", _battle_seed())
            out.append(row)
        return out
    rows = []
    for sid, bel, _typ, _route, eteam, _pkg in _map_spots(mid):
        eteam = int(eteam or 0)
        if not eteam:
            continue
        if index is None:
            index = _boss_index()
        eai, epara = _enemy_team_ai(eteam)
        rows.append({
            "spot_id": int(sid), "team_id": 0, "sangvis_team_id": 0,
            "vehicle_with_user_id": 0,
            "enemy_team_id": eteam,
            "enemy_instance_id": int(sid),
            **_initial_health(eteam, index), "enemy_ai": eai,
            "enemy_ai_para": epara,
            **_spot_hostage_fields(mid, sid),
            # 夜战/敌队行也走同一套归一（5002 有 belong=0/33，客户端
            # UpdateColor 的 0 分支会画成白格；99/100 保留，inferred）。
            "belong": _spot_row_belong(bel),
            "supply_count": 0, "fix_count": 0,
            # if_random 是 SpotAction::UpdateInfo / MissionAction::LoadSpotaction
            # 的读取键（battle_research §4.3）；真源是 5002.random_get
            # （map_spots_extra.json），随机地格靠它触发。
            "if_random": _spot_if_random(mid, sid),
            "ally_instance_ids": [], "squad_instance_ids": [],
            "seed": _battle_seed(),
        })
    return rows


def _spot_act_rows(mid, teams=None, vehicles=None, *, index=None):
    """白天图（specialType==0）的**全点位** spot_act_info。

    客户端白天路径只用 spot_act_info 建 SpotAction（夜战才用 night_spots）：
    `RequestStartMissionHandle` 的 ==0 分支逐行 `new SpotAction(entry)`，之后
    点选/移动读 `spot[0x118]`；缺行的点位 spotAction 为 null，
    `RequestTeamMove..ctor` 直接 NRE（与 docs/M5.5:302-316 夜战根因同源）。
    旧实现只发「我方一行 + 敌队行」，于是 1-1(4 点) 只有 2 行、12-3(67 点)
    只有 6 行 —— 这是 1-1/12-3 卡死的第一嫌疑（CBT-07）。

    teams/vehicles = [(id, spot_id), ...]：把部署的梯队/机甲覆盖到对应点位行。
    同一点位已有一行时直接复用它（team_id/vehicle_with_user_id 互斥时合并）；
    同点位多队（极端情况）再追加一行，避免丢队伍。

    敌方首发与夜战共用同一血量规则。
    """
    rows = []
    by_spot = {}
    for sid, bel, _typ, _route, eteam, _pkg in _map_spots(mid):
        eteam = int(eteam or 0)
        if eteam and index is None:
            index = _boss_index()
        eai, epara = _enemy_team_ai(eteam) if eteam else (0, "")
        row = {
            "spot_id": int(sid), "team_id": 0, "sangvis_team_id": 0,
            "vehicle_with_user_id": 0,
            "enemy_team_id": eteam,
            "enemy_instance_id": int(sid) if eteam else 0,
            **_initial_health(eteam, index),
            "enemy_ai": eai, "enemy_ai_para": epara,
            **_spot_hostage_fields(mid, sid),
            "belong": _spot_row_belong(bel),
            "supply_count": 0, "fix_count": 0,
            "if_random": _spot_if_random(mid, sid),
            "ally_instance_ids": [], "squad_instance_ids": [],
            "seed": _battle_seed(),
        }
        rows.append(row)
        by_spot[int(sid)] = row
    for tid, sid in teams or []:
        sid = int(sid or 0)
        tid = int(tid or 0)
        if not sid:
            continue
        if not tid:
            # 只有落位点、没有 team_id 的请求行（空编队/友军/机甲位）：
            # 至少保证该点位有 SpotAction，否则客户端点选仍会 NRE。
            if sid not in by_spot:
                row = {"spot_id": sid, "team_id": 0, "sangvis_team_id": 0,
                       "vehicle_with_user_id": 0, "enemy_team_id": 0,
                       "enemy_instance_id": 0, "boss_hp": 0,
                       "enemy_hp_percent": 0.0, "enemy_ai": 0,
                       "enemy_ai_para": "",
                       **_spot_hostage_fields(mid, sid),
                       "belong": 1, "supply_count": 0,
                       "fix_count": 0,
                       "if_random": _spot_if_random(mid, sid),
                       "ally_instance_ids": [],
                       "squad_instance_ids": [], "seed": _battle_seed()}
                rows.append(row)
                by_spot[sid] = row
            continue
        row = by_spot.get(sid)
        if row is None:
            row = {"spot_id": sid, "team_id": 0, "sangvis_team_id": 0,
                   "vehicle_with_user_id": 0, "enemy_team_id": 0,
                   "enemy_instance_id": 0, "boss_hp": 0,
                   "enemy_hp_percent": 0.0, "enemy_ai": 0,
                   "enemy_ai_para": "",
                   **_spot_hostage_fields(mid, sid),
                   "belong": 1, "supply_count": 0,
                   "fix_count": 0,
                   "if_random": _spot_if_random(mid, sid),
                   "ally_instance_ids": [],
                   "squad_instance_ids": [], "seed": _battle_seed()}
            rows.append(row)
            by_spot[sid] = row
        if int(row.get("team_id") or 0):
            row = dict(row)
            row.update({"team_id": 0, "vehicle_with_user_id": 0})
            rows.append(row)
        row["team_id"] = tid
        # 我方梯队所在格必须画成友好色（旧实现也是恒 1）；否则拿 STC 5002 的
        # 初始 belong 会在部署/占领后被画成红/黄。
        row["belong"] = 1
    for vid, sid in vehicles or []:
        sid = int(sid or 0)
        vid = int(vid or 0)
        if not sid or not vid:
            continue
        row = by_spot.get(sid)
        if row is None:
            row = {"spot_id": sid, "team_id": 0, "sangvis_team_id": 0,
                   "vehicle_with_user_id": 0, "enemy_team_id": 0,
                   "enemy_instance_id": 0, "boss_hp": 0,
                   "enemy_hp_percent": 0.0, "enemy_ai": 0,
                   "enemy_ai_para": "",
                   **_spot_hostage_fields(mid, sid),
                   "belong": 1, "supply_count": 0,
                   "fix_count": 0,
                   "if_random": _spot_if_random(mid, sid),
                   "ally_instance_ids": [],
                   "squad_instance_ids": [], "seed": _battle_seed()}
            rows.append(row)
            by_spot[sid] = row
        row["vehicle_with_user_id"] = vid
        row["belong"] = 1
    return rows


def _fill_missing_spot_rows(rows, mid):
    """给 rows 补齐本图其余点位的最小行（夜战路径用）。

    夜战分支原来只发「我方 + 敌队」行（mission 151 = 21 行），计划模式/
    `_battle_spot_act` 仍按行查点位；补齐到全图 24 行不改变 night_spots
    的 SpotAction 来源，也不重复敌队（敌队已由 _enemy_spot_rows 覆盖）。
    """
    seen = {int(r.get("spot_id") or 0) for r in rows}
    for sid, bel, _typ, _route, _enemy, _pkg in _map_spots(mid):
        sid = int(sid)
        if sid in seen:
            continue
        rows.append({
            "spot_id": sid, "team_id": 0, "sangvis_team_id": 0,
            "vehicle_with_user_id": 0, "enemy_team_id": 0,
            "enemy_instance_id": 0, "boss_hp": 0,
            "enemy_hp_percent": 0.0, "enemy_ai": 0,
            "enemy_ai_para": "",
            **_spot_hostage_fields(mid, sid),
            "belong": _spot_row_belong(bel),
            "supply_count": 0,
            "fix_count": 0, "if_random": _spot_if_random(mid, sid),
            "ally_instance_ids": [],
            "squad_instance_ids": [], "seed": _battle_seed(),
        })
        seen.add(sid)
    return rows


def _cleared_enemy_spots(mid):
    """运行时账本里「守军已被清空」的敌点位集合（静态 5002 enemy_team_id 非 0）。

    为什么必须有它：静态 5002 的 enemy_team_id 是**关卡模板**，整场不会变；
    而夜战敌队的来源 `night_enemy` 在**每个敌方回合**都被
    `Mission/startEnemyTurn` 全量重发，客户端
    `DeploymentController::AnalysisNightEnemy(json, true)` 会按它重新
    `CreateTeam`。生成时若只读静态表，已经击破的敌队会在下一个敌回合复活
    并再次交战（2026-11-23 实机：1348 boss 553 在
    `battleFinish if_enemy_die=true` 之后，下一个 startEnemyTurn 又出现一次
    同一 spot 的 battleFinish —— 服务端反复清同一个点、客户端「已消灭」计数
    却涨，1305「歼灭全部」永远不成立）。

    判据与 1305 判胜的 `battle_settle._all_enemy_cleared` 同源：本场
    `_BATTLE["spot_act_info"]` 里该点**存在行**、且这些行的 enemy_team_id
    全为 0 ⇒ 守军已清。账本里没有该点的行（未开战 / 表缺行）⇒ **不算**
    清空，仍按静态下发（fail-open，避免把没建过的敌队当成已消灭而漏发）。

    只按 **spot_id** 判，不按敌队 id：同一敌队模板会同时出现在多个点位上
    （如 551 同时在 1308/1352），按队 id 过滤会连带吞掉另一个点上的活敌。
    """
    if not mid or int(_BATTLE.get("mission_id") or 0) != int(mid):
        # 账本属于另一场战斗（或已清场）：没有本场运行时真值，按静态下发。
        return set()
    ledger = {}
    for row in _BATTLE.get("spot_act_info") or []:
        try:
            sid = int(row.get("spot_id") or 0)
        except (TypeError, ValueError):
            continue
        if not sid:
            continue
        try:
            e = int(row.get("enemy_team_id") or 0)
        except (TypeError, ValueError):
            e = 1          # 脏值按「敌队还在」处理，绝不误判为已清
        ledger.setdefault(sid, []).append(e)
    cleared = set()
    for sid, _bel, _typ, _route, eteam, _pkg in _map_spots(mid):
        sid = int(sid)
        if not int(eteam or 0):
            continue
        rows = ledger.get(sid)
        if rows and not any(rows):
            cleared.add(sid)
    return cleared


def _night_enemy_rows(mid):
    """夜战敌队 → `night_enemy` 数组（specialType==1 时客户端走这条路）。

    `DeploymentController::AnalysisNightEnemy`(0x2091bd0) 遍历 night_enemy，每条读：
    enemy_team_id / from_spot_id / to_spot_id / boss_hp / enemy_hp_percent(Float) /
    enemy_instance_id(Long) / enemy_ai / enemy_ai_para / hp_percent / hostage_id /
    hostage_hp；随后按 from_spot_id 找点位、`spotAction[0x28] = enemyInstanceId`、
    按 `get_Show()` 分「可见/未发现」两支各建一个队（`DeploymentController::CreateTeam`
    0x2089d14）——**这条路的敌队是客户端自己建并摆到点位上**，不依赖
    GameData 的点位字典（白天路径 `CheckStartMissionEnemyData` 需要的那个字典是空的，
    2026-10-04 运行时实证：statics+0x3b8 计数 0 ⇒ 白天路径建不出敌队）。
    """
    rows = []
    index = None
    # A2.2：本场战斗激活时从运行时账本枚举存活实例；from=本回合移动前位置、
    # to=移动后位置（不动者 to=from；未移动回合/新局都 from=to=当前位置）。
    # 已击破/旧点 enemy_team_id=0 不进入运行时实例列表，不会复活。
    runtime = _runtime_enemy_instances(mid)
    if runtime is not None:
        moves = _BATTLE.get("enemy_turn_moves") or {}
        if not isinstance(moves, dict):
            moves = {}
        out = []
        for inst in sorted(runtime, key=lambda x: (int(x["iid"]), int(x["spot"]))):
            row = inst["row"] if isinstance(inst["row"], dict) else {}
            iid = int(inst["iid"])
            team = int(inst["team"])
            spot = int(inst["spot"])
            mv = moves.get(str(iid))
            if not isinstance(mv, dict):
                mv = moves.get(iid) if isinstance(moves, dict) else None
            frm, to = spot, spot
            if isinstance(mv, dict):
                try:
                    frm = int(mv.get("from") or spot)
                except (TypeError, ValueError):
                    frm = spot
                try:
                    to = int(mv.get("to") or spot)
                except (TypeError, ValueError):
                    to = spot
            eai, epara = _enemy_ai_for_instance(row, team)
            ehp = _enemy_row_hp_percent(row)
            tf = _spot_hostage_fields(mid, to)
            try:
                hid = int(row.get("hostage_id")
                          if "hostage_id" in row else tf.get("hostage_id"))
            except (TypeError, ValueError):
                hid = 0
            try:
                hhp = int(row.get("hostage_hp")
                          if "hostage_hp" in row else tf.get("hostage_hp"))
            except (TypeError, ValueError):
                hhp = 0
            out.append({
                "enemy_team_id": team,
                "from_spot_id": int(frm),
                "to_spot_id": int(to),
                "boss_hp": int(row.get("boss_hp") or 0),
                "enemy_hp_percent": float(ehp),
                "enemy_instance_id": iid,
                "enemy_ai": int(eai),
                "enemy_ai_para": str(epara),
                "hp_percent": float(ehp),
                "hostage_id": hid,
                "hostage_hp": hhp,
            })
        return _guard_wire_rows(out)
    # 运行时账本未激活（静态初始化/无战斗态）：保持旧静态 5002 枚举口径。
    # 运行时账本里已击破的点位不再下发：每个敌回合的全量重发是客户端重建
    # 敌队的唯一入口，漏过滤 = 已歼灭的敌队复活（见 _cleared_enemy_spots）。
    cleared = _cleared_enemy_spots(mid)
    if cleared:
        print("[battle] night_enemy skip cleared spots=%s"
              % sorted(cleared), flush=True)
    for sid, _bel, _typ, _route, eteam, _pkg in _map_spots(mid):
        eteam = int(eteam or 0)
        if not eteam:
            continue
        if int(sid) in cleared:
            continue
        if index is None:
            index = _boss_index()
        eai, epara = _enemy_team_ai(eteam)
        rows.append({
            "enemy_team_id": eteam,
            "from_spot_id": int(sid),
            # 不移动的敌人必须写 to=from，不能写 0：
            # `AnalysisNightEnemy`(0x2091bd0) 在 playEnemyMove=true（startEnemyTurn）
            # 时先 `cmp from,to; b.eq 下一条`（0x209257c）——from==to 直接跳过
            # 移动分支；to=0 则会走「移动敌人」分支，用 0 去查点位字典失败，
            # 打 `[Error]未找到点<from>|0` 并抛 NRE（2026-11-24 14:41:23 实机
            # logcat 实证，每个敌队每条一次）。服务端目前没有夜战敌人巡逻
            # 账本，敌人位置不变，正确编码就是 from==to（通用：任何夜战图）。
            "to_spot_id": int(sid),
            **_initial_health(eteam, index),
            "enemy_instance_id": int(sid),
            "enemy_ai": eai,
            "enemy_ai_para": epara,
            "hostage_id": _spot_hostage_fields(mid, sid)["hostage_id"],
            "hostage_hp": _spot_hostage_fields(mid, sid)["hostage_hp"],
        })
    return _guard_wire_rows(rows)


def _enemy_instance_rows(mid):
    """敌队实例行（`enemy_instance_info` / 计划模式）。

    与 `_enemy_spot_rows` 同源（STC 5002 里 enemy_team_id 非 0 的点位），
    但额外给 `id`/`hp_percent` 等别名键——客户端不同版本对
    enemy_instance_info 的键名口径未完全定案，多给键对 LitJson 的 Contains
    读取无害。真正的敌队创建仍以 spot_act_info 行内字段为准
    （CheckStartMissionEnemyData 0x209e7a4）。

    已击破的点位（见 `_cleared_enemy_spots`）不下发行：startEnemyTurn 每个
    敌回合都重发本键，与 night_enemy 必须同源，否则同一个「已消灭」状态在
    两条通道上互相矛盾（一行说敌队在、night_enemy 说没有）。
    """
    # A2.2：本场战斗激活时以运行时账本为准——spot_id=当前位置，
    # enemy_instance_id 保持原实例身份（移动后不按新点重建）。
    runtime = _runtime_enemy_instances(mid)
    if runtime is not None:
        out = []
        bel_map = _battle_belong() or {}
        for inst in sorted(runtime, key=lambda x: (int(x["iid"]), int(x["spot"]))):
            row = inst["row"] if isinstance(inst["row"], dict) else {}
            sid = int(inst["spot"])
            team = int(inst["team"])
            iid = int(inst["iid"])
            eai, epara = _enemy_ai_for_instance(row, team)
            ehp = _enemy_row_hp_percent(row)
            if sid in bel_map:
                b = _spot_row_belong(bel_map.get(sid))
            else:
                b = _spot_row_belong(row.get("belong"))
            out.append({
                "id": iid,
                "enemy_instance_id": iid,
                "spot_id": sid,
                "team_id": 0,
                "enemy_team_id": team,
                "belong": b,
                "boss_hp": int(row.get("boss_hp") or 0),
                "enemy_hp_percent": ehp,
                "hp_percent": ehp,
                "enemy_ai": int(eai),
                "enemy_ai_para": str(epara),
            })
        return _guard_wire_rows(out)
    rows = []
    index = None
    cleared = _cleared_enemy_spots(mid)
    for sid, bel, _typ, _route, eteam, _pkg in _map_spots(mid):
        eteam = int(eteam or 0)
        if not eteam:
            continue
        if int(sid) in cleared:
            continue
        if index is None:
            index = _boss_index()
        eai, epara = _enemy_team_ai(eteam)
        rows.append({
            "id": int(sid),
            "enemy_instance_id": int(sid),
            "spot_id": int(sid),
            "team_id": 0,
            "enemy_team_id": eteam,
            "belong": _spot_row_belong(bel),
            **_initial_health(eteam, index),
            "enemy_ai": eai,
            "enemy_ai_para": epara,
        })
    # 夜战 `night_enemy` 的每个**当前点位**必须有对应实例行
    # （AnalysisNightEnemy → ReadEnemyTeamData）。正常两处同源，这里显式补齐，
    # 避免数据源分叉时缺行导致敌队建不出来（battle_research §4.3）。
    # A2.2：新语义下 from_spot_id 是本回合移动前旧点，补行必须用 to_spot_id
    # （当前位置）且保留 night_enemy 的 enemy_instance_id，避免旧点幽灵行。
    seen = {int(r.get("spot_id") or 0) for r in rows}
    bel_map = _battle_belong() if rows else {}
    for nr in _night_enemy_rows(mid):
        sid = int(nr.get("to_spot_id") or nr.get("from_spot_id") or 0)
        if not sid or sid in seen:
            continue
        seen.add(sid)
        iid = int(nr.get("enemy_instance_id") or sid)
        rows.append({
            "id": iid,
            "enemy_instance_id": iid,
            "spot_id": sid,
            "team_id": 0,
            "enemy_team_id": int(nr.get("enemy_team_id") or 0),
            "belong": _spot_row_belong(bel_map.get(sid, 2)),
            "boss_hp": int(nr.get("boss_hp") or 0),
            "enemy_hp_percent": _enemy_row_hp_percent(nr),
            "hp_percent": _enemy_row_hp_percent(nr),
            "enemy_ai": int(nr.get("enemy_ai") or 0),
            "enemy_ai_para": str(nr.get("enemy_ai_para") or ""),
        })
    return _guard_wire_rows(rows)


def _enemy_instance_map(mid):
    """`enemy_instance_info` 的响应形态：{实例id: 行} 字典（不是数组）。

    2026-10-19 实机 crashlog：`MissionAction.ReadEnemyTeamData` 里对入参调
    `JsonData.Keys` → `EnsureDictionary`，服务端此前回 [] 直接抛
    `InvalidOperationException: Instance of JsonData is not a dictionary`
    （DeploymentController.RequestStartMissionHandle，mission 122 复现）。
    因此这里按实例 id 建字典；行内容与 `_enemy_instance_rows` 完全一致。
    """
    out = {}
    for row in _enemy_instance_rows(mid):
        iid = int(row.get("enemy_instance_id") or row.get("id") or 0)
        if iid:
            out[str(iid)] = row
    return out


# ---------------------------------------------------------------- 友军（mission_ally_spots）
# 5061 StcAlly_team 列序（_table_meta.json 5061.columns）：
#   0 id / 4 guns / 6 enemy_team_id / 8 ai / 9 ai_content / 39 vehicle
# ai 形如 "103;20110:10,10,60,180;103"（friend;other;enemy 三段是假设，
# 未在客户端逐字段确认——见 unresolved）。ai_content 形如 "0;0;0"。
_ALLY_CFG_AI_COL = 8
_ALLY_CFG_AI_CONTENT_COL = 9


def _ally_team_cfg(team_id):
    """ally_team_id → 5061 行（dict）；查不到回 None。"""
    for r in _stc_objs("5061"):
        try:
            if str(r[0]) == str(int(team_id or 0)):
                return {
                    "id": int(r[0]),
                    "guns": str(r[4] or ""),
                    "enemy_team_id": int(r[6] or 0),
                    # 5061.initial_type：AllyTeam::SetHp(0x32f2004) 在
                    # 0x32f20e8 get_Int 后写入 AllyTeam+0x48 的 ally_type。
                    "initial_type": int(r[7] or 0) if len(r) > 7 else 0,
                    # 5061.duration（col 23）：SetHp 在 0x32f2138 写入
                    # AllyTeam+0x38 的 duration_end_turn（0x32f2134 get_Int）。
                    "duration": int(r[23] or 0) if len(r) > 23 else 0,
                    "ai": str(r[_ALLY_CFG_AI_COL] or ""),
                    "ai_content": str(r[_ALLY_CFG_AI_CONTENT_COL] or ""),
                    "vehicle": int(r[38] or 0) if len(r) > 38 else 0,
                }
        except (IndexError, TypeError, ValueError):
            continue
    return None


def _static_ally_spots(mid, requested=()):
    """5002.ally_team_id：官方表里写死在该点位的友军，请求没带时补上。

    2026-10-27/10-29 实机：活动图 520526 的 spot 3205358、11925 的 spot
    88600 在 5002 里有 ally_team_id（7207 / 760900）。客户端部署时会按
    本地 5002 在这些点位建 AllyTeam；服务端只信请求里的 ally_spots，请求
    不带时 spot_act_info 没有 ally_instance_ids、ally_instance_info 也没有
    对应实例 → 客户端 `创建TeamSpotId...teamId0TypeallyTeam` /
    `关卡动态数据未找到AllyTeam` → DeploymentController.CreateTeam NRE
    （crashlog 2026-10-29 22:39:13，mission 520526）。
    这里从 5002 额外列（server/data/map_spots_extra.json 的 ally_team_id）
    补齐请求里没有的静态友军；客户端已显式上报的 spot 不重复补。
    """
    try:
        rows = _map_spot_extras(mid)
    except Exception:  # noqa: BLE001 —— 缺表不能让出击挂掉
        return []
    have = set()
    for a in requested or []:
        if isinstance(a, dict):
            try:
                have.add(int(a.get("spot_id") or 0))
            except (TypeError, ValueError):
                continue
    out = []
    for sid, row in (rows or {}).items():
        try:
            atid = int((row or {}).get("ally_team_id") or 0)
            sid_i = int(sid)
        except (TypeError, ValueError):
            continue
        if not atid or not sid_i or sid_i in have:
            continue
        out.append({"spot_id": sid_i, "ally_team_id": atid})
    return out


# support_available 的 1/2/3 语义（数量上限）来自数据分布推断，客户端
# FrashFriendTeamLabel 的对象身份/比较代码尚未反编译确认（契约 §8.2
# 明确写 1/2/3 = 数量上限是 unconfirmed；已确认的只有 0 = 置灰）。
# 默认**只执行 0 = 禁用**，>0 不硬截断，避免误拒 support_available=1
# 的 1351 关的第 2/3 支支援队。设 GF_SUPPORT_LIMIT_STRICT=1 可开启
# 「1/2/3 当硬上限」的对照模式，便于实机验证。
SUPPORT_LIMIT_STRICT = os.environ.get("GF_SUPPORT_LIMIT_STRICT", "0") == "1"


def _mission_support_available(mid):
    """5016.support_available（列名见 data/stc/_table_meta.json）。

    数据调查结论（docs/_round17_support_missions.md）：取值域 {0,1,2,3}；
    0 = 该关不开放支援梯队（客户端置灰，间接证据）；1/2/3 的“可派支援队
    数量上限”语义未证实（契约 §8.2）。查不到任务行时按 0（不开放）处理，
    避免给未知地图凭空放支援。
    """
    row = _mission_row(mid) or {}
    try:
        return int(row.get("support_available") or 0)
    except (TypeError, ValueError):
        return 0


def _static_ally_team_ids(mid):
    """本图 5002 静态友军的 ally_team_id 集合（map_spots_extra.json）。

    mission 0 的 92007/92011-92014 等静态友军 id 不在 5061 里；旧实现只按
    “能否在 5061 查到”二分，会把它们误判成好友支援队，在
    support_available=0 的图上丢掉落位并回 support_disabled（随后又被
    _static_ally_spots 补回，形成“有友军但响应报失败”）。
    """
    ids = set()
    try:
        rows = _map_spot_extras(mid)
    except Exception:  # noqa: BLE001 —— 缺表不能把友军判成支援队
        return ids
    for row in (rows or {}).values():
        atid = _fi_int((row or {}).get("ally_team_id"), 0)
        if atid:
            ids.add(atid)
    return ids


def _is_support_ally_id(atid, mid=0):
    """ally_team_id 是否应归入“好友支援队”通道。

    判定顺序（评审修复）：
      1. **先认 friends.json 的好友 uid** —— 好友支援队优先；
      2. 本图 5002 静态友军（map_spots_extra.ally_team_id）→ 预设友军，
         即使该 id 不在 5061 里（mission 0 的 92007 段）；
      3. 5061 预设友军 → 预设友军；
      4. 其余 id → 支援队（真实好友支援 id 形态尚未抓包，保留宽松兜底）。

    mid 缺省 0：mission 0 本身就有 92007/92011-92014 等不在 5061 的静态
    友军，按本图静态表判定；生产调用方（_split_support_spots /
    _apply_ally_set）都会显式传当前图 id。
    """
    atid = _fi_int(atid, 0)
    if not atid:
        return False
    if _friend_by_uid(atid) is not None:
        return True
    if atid in _static_ally_team_ids(mid):
        return False
    return _ally_team_cfg(atid) is None


def _split_support_spots(mid, spots, limit):
    """把请求里的支援队落位和预设友军分开，并按 support_available 限流。

    判定口径见 `_is_support_ally_id(atid, mid)`：好友 uid / 非本图静态、
    非 5061 的 id = 支援队；本图 5002 静态友军与 5061 预设友军不受限。
    支援上限 <=0 时整段忽略支援落位；>0 时按**不同 ally_team_id** 计数。
    SUPPORT_LIMIT_STRICT=1 时最多放 limit 支；默认（0）只拦 0、不截断
    （1/2/3 的数量语义未证实，见上方常量注释）。
    返回 (保留行, 丢弃行, 实际保留的支援 team id 集合)。
    """
    kept, dropped, support_ids = [], [], set()
    effective = limit if SUPPORT_LIMIT_STRICT else (
        0 if limit <= 0 else 10 ** 6)
    for a in spots or []:
        if not isinstance(a, dict):
            continue
        atid = _fi_int(a.get("ally_team_id"), 0)
        sid = _fi_int(a.get("spot_id"), 0)
        if not atid or not sid:
            continue
        if not _is_support_ally_id(atid, mid):
            kept.append(a)                     # 本图静态 / 5061 预设友军
            continue
        if limit <= 0:
            dropped.append(a)
            continue
        if atid not in support_ids and len(support_ids) >= effective:
            dropped.append(a)
            continue
        support_ids.add(atid)
        kept.append(a)
    if dropped:
        print("[friend] startMission mid=%s support_available=%s 忽略 %d 条"
              "超限支援落位" % (mid, limit, len(dropped)), flush=True)
    return kept, dropped, support_ids


def _build_ally_state(raw_spots, *, index=None):
    """请求里的 mission_ally_spots / ally_spots → (持久化行, ally_instance_info 行)。

    ally_instance_id 取 spot_id（本图唯一、非 0，与 enemy_instance_id 同口径）。
    两键合并后按 (spot_id, ally_team_id) 去重（同一友军可能两处都上报）。
    """
    allies, instances = [], []
    seen = set()
    for a in raw_spots or []:
        if not isinstance(a, dict):
            continue
        sid = int(a.get("spot_id") or 0)
        atid = int(a.get("ally_team_id") or 0)
        if not sid or not atid or (sid, atid) in seen:
            continue
        seen.add((sid, atid))
        iid = sid
        health = _initial_ally_health(atid, index)
        allies.append({
            "ally_instance_id": iid,
            "ally_team_id": atid,
            "spot_id": sid,
            "hp_percent": 1.0, **health,
            "mission_myside_data": a.get("mission_myside_data") or {},
        })
        instances.append({
            "ally_instance_id": iid,
            "ally_team_id": atid,
            "spot_id": sid,
            "hp_percent": 1.0, **health,
        })
    return allies, instances


def _ally_instance_rows():
    """`ally_instance_info` 的响应形态：{实例id: 行} 字典（不是数组）。

    `MissionAction::ReadAllyTeamData`(0x2962370) 先对 `ally_instance_info`
    调 `JsonData.get_Keys`（0x29624e4 → 0x5c2c288）再逐 key 解析：
    与 `enemy_instance_info` 同一个死法 —— 给数组会抛
    `InvalidOperationException: Instance of JsonData is not a dictionary`
    （`ReadEnemyTeamData` 已由 `_enemy_instance_map` 修过，2026-10-19 实机
    12-2 startMission 崩溃实证）。key 必须能 `Int64.Parse`（0x2962560），
    所以用实例 id 的十进制字符串。

    每个 value 交给 `AllyTeam::.ctor(JsonData)`(0x32f1ba8) 和
    `AllyTeam::SetHp`(0x32f2004)。这两处**无 Contains 保护**的键：
      · ally_team_id / ally_instance_id / battleskill_switch（ctor）
      · target_type / ally_type / duration_end_turn / ai / ai_para /
        ally_enemy（SetHp 及其子函数）
    类型：前三项之外，ally_team_id/target_type/ally_type/duration_end_turn/
    ally_enemy 走 get_Int，ai/ai_para 走 get_String，battleskill_switch 走
    get_Bool，ally_instance_id 走 get_Int64。
    `ally_boss_hp` / `ally_enemy_hp_percent` 有 Contains 守卫，但仍按
    get_Int / get_Float(0x5c2bba8) 下发合法值。
    """
    out = {}
    for x in _BATTLE.get("ally_instances") or []:
        iid = int(x.get("ally_instance_id") or x.get("spot_id") or 0)
        if not iid:
            continue
        atid = int(x.get("ally_team_id") or 0)
        cfg = _ally_team_cfg(atid) or {}
        out[str(iid)] = {
            "ally_instance_id": iid,
            "ally_team_id": atid,
            "spot_id": int(x.get("spot_id") or 0),
            "hp_percent": _percent(x, "hp_percent"),
            "target_type": 0,
            "ally_type": _ally_side(x, cfg),
            "duration_end_turn": int(cfg.get("duration") or 0),
            "ai": str(cfg.get("ai") or ""),
            "ai_para": str(cfg.get("ai_content") or ""),
            "ally_enemy": _fi_int(x.get("ally_enemy")) or _fi_int(cfg.get("enemy_team_id")),
            "ally_boss_hp": _fi_int(x.get("ally_boss_hp")),
            "ally_enemy_hp_percent": _percent(x, "ally_enemy_hp_percent"),
            "battleskill_switch": False,
        }
    return minigame_t2.ally_info(out)


def _attach_ally_spot_rows(rows, mid=None):
    """把 ally_instance_ids 写进对应点位行；缺行时补一行最小 SpotAction。

    docs:530-538 的 InitTeamSpots 依赖 ally_instance_ids / get_allyTeams 列表；
    缺行会让友军没有 SpotAction 可挂。
    mid 必须由调用方显式给：mission_start 里本函数跑在
    `_BATTLE["mission_id"] = mid` 之前，缺省取 _BATTLE 会拿到上一场的地图 id
    （表外点位的 if_random 就会按错图算）。
    """
    if not rows:
        return rows
    if mid is None:
        mid = _BATTLE.get("mission_id")
    hostile = _hostile_npc_ids(mid)
    by_spot = {int(r.get("spot_id") or 0): r for r in rows}
    for a in _BATTLE.get("mission_ally_spots") or []:
        sid = int(a.get("spot_id") or 0)
        iid = int(a.get("ally_instance_id") or sid)
        if not sid:
            continue
        row = by_spot.get(sid)
        if row is None:
            owner = 1
            if iid in hostile:
                owner = next((_spot_row_belong(b) for s, b, *_ in _map_spots(mid)
                              if int(s) == sid), 3)
            row = {"spot_id": sid, "team_id": 0, "sangvis_team_id": 0,
                   "vehicle_with_user_id": 0, "enemy_team_id": 0,
                   "enemy_instance_id": 0, "boss_hp": 0,
                   "enemy_hp_percent": 0.0, "enemy_ai": 0,
                   "enemy_ai_para": "",
                   **_spot_hostage_fields(mid, sid),
                   "belong": owner, "supply_count": 0,
                   "fix_count": 0,
                   "if_random": _spot_if_random(mid, sid),
                   "ally_instance_ids": [],
                   "squad_instance_ids": [], "seed": _battle_seed()}
            rows.append(row)
            by_spot[sid] = row
        ids = list(row.get("ally_instance_ids") or [])
        if iid not in ids:
            ids.append(iid)
        row["ally_instance_ids"] = ids
        # 敌方只在敌回合末占点，部署与后续补位均保留当前归属。
        if iid not in hostile:
            row["belong"] = 1
    return rows


def _attach_squad_sangvis_rows(rows, sangvis_spots, squad_spots, mid=None):
    """把 sangvis_spots / squad_spots 落成点位行（2026-10-23 补）。

    mission_start 以前只解析 spots / vehicle_spots，请求里的
    `sangvis_spots`、`squad_spots` 被整段丢掉 ⇒ 铁血队/机甲小队在
    spot_act_info 里没有行，`_spot_has_friendly_units` 看不到己方单位，
    计划模式点该队也没有 SpotAction 可挂。两类行的字段沿用
    SpotAction::UpdateInfo 的名字：sangvis_team_id / squad_instance_ids。
    """
    if not rows:
        return rows
    if mid is None:
        mid = _BATTLE.get("mission_id")
    by_spot = {int(r.get("spot_id") or 0): r for r in rows}

    def row_for(sid):
        row = by_spot.get(sid)
        if row is None:
            row = {"spot_id": sid, "team_id": 0, "sangvis_team_id": 0,
                   "vehicle_with_user_id": 0, "enemy_team_id": 0,
                   "enemy_instance_id": 0, "boss_hp": 0,
                   "enemy_hp_percent": 0.0, "enemy_ai": 0,
                   "enemy_ai_para": "",
                   **_spot_hostage_fields(mid, sid),
                   "belong": 1, "supply_count": 0,
                   "fix_count": 0, "if_random": _spot_if_random(mid, sid),
                   "ally_instance_ids": [], "squad_instance_ids": [],
                   "seed": _battle_seed()}
            rows.append(row)
            by_spot[sid] = row
        return row

    for sp in sangvis_spots or []:
        if not isinstance(sp, dict):
            continue
        sid = int(sp.get("spot_id") or 0)
        stid = int(sp.get("sangvis_team_id") or sp.get("team_id") or 0)
        if not sid:
            continue
        row = row_for(sid)
        if stid:
            row["sangvis_team_id"] = stid
        row["belong"] = 1
    for sp in squad_spots or []:
        if not isinstance(sp, dict):
            continue
        sid = int(sp.get("spot_id") or 0)
        iid = int(sp.get("squad_instance_id") or sp.get("squad_team_id")
                  or sp.get("id") or 0)
        if not sid:
            continue
        row = row_for(sid)
        ids = list(row.get("squad_instance_ids") or [])
        if iid and iid not in ids:
            ids.append(iid)
        row["squad_instance_ids"] = ids
        row["belong"] = 1
    return rows


# ---------------------------------------------------------------- 机场刷敌（summon_enemy1）
# 数据口径（均为推断，见 unresolved）：
#   5030 StcSpot_buff_config: col5=no_airborne / col6=grow_enemy_pool
#   5031 StcSpecial_spot_config: col33=spot_buff_config_id（值域 0..8 与 5030 对齐）
# 5002 没有显式列引用 5031；这里把 spot_effect 的逗号列表与 special_eft 都当
# 候选 id 去查 5031，只有 buff 命中 5030.grow_enemy_pool>0 才算出兵点。
# 默认 GF_SUMMON_ENEMY=0：151/117/131 等实测无出兵点配置，不应产生刷敌。
_SUMMON_ENABLED = os.environ.get("GF_SUMMON_ENEMY", "0") == "1"
_SPECIAL_SPOT_CACHE = None


def _special_spot_configs():
    global _SPECIAL_SPOT_CACHE
    if _SPECIAL_SPOT_CACHE is None:
        out = {}
        for r in _stc_objs("5031"):
            try:
                out[int(r[0])] = int(r[33] or 0)
            except (IndexError, TypeError, ValueError):
                continue
        _SPECIAL_SPOT_CACHE = out
    return _SPECIAL_SPOT_CACHE


def _spot_buff_configs():
    """5030 行 → {id: {vision_buff, no_airborne, grow_enemy_pool, no_entry}}。"""
    out = {}
    for r in _stc_objs("5030"):
        try:
            out[int(r[0])] = {
                "vision_buff": str(r[4] or ""),
                "no_airborne": int(r[5] or 0),
                "grow_enemy_pool": int(r[6] or 0),
                "no_entry": int(r[7] or 0),
            }
        except (IndexError, TypeError, ValueError):
            continue
    return out


def _grow_spots(mid):
    """本图的出兵点（5030.grow_enemy_pool>0 且 5002 点位引用到对应 5031 行）。"""
    specials = _special_spot_configs()
    buffs = _spot_buff_configs()
    grow_buffs = {bid for bid, b in buffs.items() if b["grow_enemy_pool"] > 0}
    if not grow_buffs:
        return []
    extras = _map_spot_extras(mid)
    out = []
    for sid, _bel, _typ, _route, eteam, _pkg in _map_spots(mid):
        eteam = int(eteam or 0)
        if not eteam:
            continue
        extra = extras.get(str(sid)) or {}
        cands = _route_ids(extra.get("spot_effect"))
        try:
            se = int(extra.get("special_eft") or 0)
            if se:
                cands.append(se)
        except (TypeError, ValueError):
            pass
        for cid in cands:
            bid = specials.get(int(cid))
            if bid in grow_buffs:
                out.append({"spot_id": int(sid), "enemy_team_id": eteam,
                            "spot_buff_config_id": bid})
                break
    return out


def _summon_enemy_rows(mid):
    """`summon_enemy1`：出兵点 → 刷敌行。默认关闭（GF_SUMMON_ENEMY=1 开）。

    条目形状由客户端解析器定案：
    `MissionAction::AnalysicsMissionGrowEnemy`(0x297a124) → `0x297aabc`
    把 summon_enemy1 当**扁平数组**，逐项直接 get_Item：
    spot_id / enemy_team_id / boss_hp / enemy_hp_percent / enemy_ai /
    enemy_ai_para / enemy_instance_id。**没有** grow_enemy 子数组。
    """
    if not _SUMMON_ENABLED:
        return []
    rows = []
    for g in _grow_spots(mid):
        eteam = int(g.get("enemy_team_id") or 0)
        sid = int(g.get("spot_id") or 0)
        if not eteam or not sid:
            continue
        eai, epara = _enemy_team_ai(eteam)
        rows.append({
            "spot_id": sid,
            "enemy_team_id": eteam,
            **_initial_health(eteam),
            "enemy_ai": eai,
            "enemy_ai_para": epara,
            "enemy_instance_id": sid,
        })
    return _guard_wire_rows(rows)


def _night_spots(mid, spot_id=0):
    """night_spots 全图条目（夜战客户端建 SpotAction 的唯一来源）。

    RequestStartMissionHandle(0x209b32c)：specialType==1 走 night_spots 分支，
    逐条 new SpotAction(entry) 并回填 spot[0x118]/spotAction[0xd0]；==0 才走
    spot_act_info。2026-10-20 逐键复核（dis_one/keyscan + 运行时页 dump）：
      · `AnalysisNightSpots`(0x20c85c0) 只读两个键：
        - `spot_id` → `JsonData.get_Int`(0x20c885c)（必须是数字）
        - `belong`  → `JsonData.op_Explicit(string)`(0x20c88a0)
          → `Convert.ToInt32`。**必须是字符串**；给 int 抛
          `InvalidCastException: Instance of JsonData doesn't hold a string`
          （2026-10-19 19:44:30 实机 crashlog 11766-11792 实证）。
      · startMission 的 night_spots 分支（0x209ba34-0x209bbd0）只读
        `spot_id`(0x209baa4 get_Int) / `seed`(0x209bb74 get_Int) /
        `belong`(0x209bbc8 ToEnum→get_Int，字符串可读)。
      · `seed` / `special_eft` / `spot_effect` / `map_code` / `code` 在上述
        两个方法里**都没有读取点**，因此不参与本次 InvalidCast；保留 5002
        原值只为 nightView / listSpecialAction 等 Lua 侧使用。
    缺哪个点位，那个点位的 spot[0x118] 就是 null → RequestTeamMove..ctor NRE。
    白天图客户端忽略这个键；缺表时退回「只给队伍那一个点位」。
    """
    night = []
    if not (spot_id or _mission_special_type(mid) == 1):
        return night
    spots = _map_spots(mid)
    if not spots:
        if spot_id:
            # belong 同样必须是字符串（AnalysisNightSpots 走
            # op_Explicit(string) → Convert::ToInt32；给 int 会抛
            # InvalidCastException，2026-10-19 19:44:30 实机 crashlog）。
            night.append({"spot_id": int(spot_id), "seed": _battle_seed(),
                          "belong": "1"})
        return night
    extras = _map_spot_extras(mid)
    # 归属取**运行时真值**（`_battle_belong()`）：占领（`_settle_spot_capture`）
    # 与合围（`_settle_surround`）都只写这张表；5002 静态列只作本场初值。
    # 旧实现直接下发静态列 ⇒ 任何「全量 night_spots 下发」的端点
    # （startMission 续战 / startEnemyTurn / startOtherSideTurn）都会把已经
    # 占领的点回弹成静态归属，客户端表现为「占领变蓝后又变回中立/红」
    # （2026-11-22 实机：1310 静态 3、endTurn 后变 1，下一次全量下发若读静态
    # 就变回 3）。夜战图客户端**只**有 AnalysisNightSpots 会重画，这条通道
    # 必须与运行时账本同源，否则「服务端数据与客户端显示一致」不成立。
    bel_runtime = _battle_belong()
    if not isinstance(bel_runtime, dict):
        bel_runtime = {}
    for sid, bel, _typ, _route, _enemy, _pkg in spots:
        # 与 spot_act_info 同口径：5002 的 0/33 归一为 3（中性），
        # 99/100 是客户端显式分支、保留（inferred）。夜战图同样会有
        # belong=0 的点位（10068/10143/10645 实测），不归一会画白格。
        # belong 必须是**字符串**：`DeploymentController::AnalysisNightSpots`
        # (0x20c85c0) 对 night_spots 逐条 `elem['belong'].ToString` 走
        # `JsonData.op_Explicit(string)` → `Convert::ToInt32`，给 int 会抛
        # `InvalidCastException: Instance of JsonData doesn't hold a string`
        # （2026-10-19 19:44:30 startEnemyTurn 实机 crashlog 实证）。
        # startMission 的 night_spots 分支用 `elem['belong'].ToEnum<Belong>()`
        # → `JsonData.get_Int()`；get_Int 的 String 分支会
        # `op_Explicit(string)` + `Convert.ToInt32`，字符串同样可读
        # （0x5c2b4e4 跳转表 type=3 实证），因此两处共用字符串形态。
        cur_bel = bel_runtime.get(int(sid), bel)
        row = {"spot_id": int(sid), "seed": _battle_seed(),
               "belong": str(_spot_row_belong(cur_bel)),
               **_spot_hostage_fields(mid, sid)}
        # 5002 的 special_eft / spot_effect 是客户端
        # SpotAction.listSpecialAction / nightView 的数据来源
        # （MissionSkillData.lua 的 get_nightView）。多余键客户端忽略。
        extra = extras.get(str(sid)) or {}
        for k in ("special_eft", "spot_effect", "active_cycle",
                  "forbid_specialspot", "map_code", "code"):
            v = extra.get(k)
            if v not in (None, ""):
                row[k] = v
        night.append(row)
    return night


def _save_battle_state(*, strict=False):
    """同目录暂存后原子替换；增援必须知道是否已经提交。"""
    with state._lock:
        pending = _BATTLE_STATE_PATH.with_suffix(_BATTLE_STATE_PATH.suffix + ".tmp")
        try:
            pending.write_text(json.dumps(_BATTLE, ensure_ascii=False, separators=(",", ":")),
                               encoding="utf-8")
            pending.replace(_BATTLE_STATE_PATH)
        except (OSError, ValueError, TypeError) as exc:
            try:
                pending.unlink(missing_ok=True)
            except OSError as cleanup:
                print("[battle] save state temp cleanup failed: %s" % cleanup, flush=True)
            if strict:
                raise
            print("[battle] save state failed: %s" % exc, flush=True)


def _restore_legacy_belong(mid, rows, saved):
    """旧档缺归属表：地图为基底，旧蓝行只有占领账可证明曾实际转占。"""
    belong = {int(sid): _spot_row_belong(value) for sid, value, *_ in _map_spots(mid)}
    captured = set()
    for key in ("captured_spots", "ally_captured_spots", "pending_spot_change"):
        spots = saved.get(key)
        if isinstance(spots, list):
            for spot in spots:
                if type(spot) is int or (isinstance(spot, str) and spot.isascii() and spot.isdecimal()):
                    try:
                        captured.add(int(spot))
                    except ValueError:
                        continue
    observed = {}
    priority = {1: 0, 3: 1, 2: 2, 99: 3, 100: 3}
    for row in rows if isinstance(rows, list) else ():
        if not isinstance(row, dict):
            continue
        try:
            sid = int(row.get("spot_id") or 0)
            value = int(row.get("belong"))
        except (TypeError, ValueError, OverflowError):
            continue
        # 同点可能有一条驻军预涂的蓝行；不要覆盖同点明确的非蓝/特殊归属。
        if not sid or value not in priority:
            continue
        # 地图明确隐藏/忽略的格子不接受部署行误涂的常规归属。
        static = belong.get(sid)
        if static in (99, 100):
            continue
        # 部署会把驻军所在行预涂为蓝；只有静态己属或已有占领证据时，
        # 才把旧行的蓝色视作权威。明确的非蓝行仍可覆盖地图初值。
        if value == 1 and static != 1 and sid not in captured:
            continue
        if priority[value] > priority.get(observed.get(sid), -1):
            observed[sid] = value
    belong.update(observed)
    return belong


def _reset_account_battle():
    # handlers 和结算模块共享这个字典的引用，不能重新绑定。
    _BATTLE.clear()
    _BATTLE.update(deepcopy(_EMPTY_BATTLE))
    _load_battle_state(strict=True)


def _same_account_stage(path, data, saved):
    """老准备文件仅在尚未换过档的旧代次有效。异号、异代的回执保留供复核。"""
    player = saved.get("user_info", {}).get("id")
    origin = (data.get("contact_tx") or {}).get("origin") or {}
    if (player is not None and str(player).strip() and str(data.get("uid")) == str(player)
            and str(origin.get("uid", player)) == str(player)
            and data.get("_account_generation", "") == state.account_generation()):
        return True
    path.replace(path.with_name(path.name + ".isolated-" + uuid4().hex))
    return False


def _write_contact_state(path):
    """接战需要完整可回放的战局，禁止把半写文件当作已提交。"""
    temp = path.with_suffix(".contact.tmp")
    data = _BATTLE
    if path.suffix in (".contact", ".reinforce"):
        data = dict(data, _account_generation=state.account_generation())
    temp.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")),
                    encoding="utf-8")
    temp.replace(path)


def _commit_contact(draft=None, *, result_key=None, kind="stage", origin=None):
    """标明跨文件事务种类，结算按本场的 L1 入账键恢复。"""
    _BATTLE["contact_tx"] = ({"kind": "result", "key": result_key}
                             if result_key else {"kind": kind})
    if draft is None and RESUME_ENABLED and _BATTLE.get("mission_id"):
        draft = state.load()
        _persist_battle(draft=draft)
    if draft is None:
        return _write_contact_state(_BATTLE_STATE_PATH)
    if kind in ("field", "combat"):
        _BATTLE["contact_tx"]["digest"] = field.digest(draft)
    if origin is not None:
        # 最后一队败退会清空局号和种子，恢复时仍须核对提交前的战局身份。
        _BATTLE["contact_tx"]["origin"] = {k: origin.get(k) for k in ("uid", "mission_id", "battle_started_ns", "seed")}
    staged = _BATTLE_STATE_PATH.with_suffix(".contact")
    _write_contact_state(staged)
    state.save(draft, "battle: enemy contact")
    staged.replace(_BATTLE_STATE_PATH)


def _recover_contact(*, reinforce=False):
    # 弹粮、经验与本场经验流水同次写 L1。只在这笔已提交时补完战局替换。
    staged = _BATTLE_STATE_PATH.with_suffix(".reinforce" if reinforce else ".contact")
    if not staged.exists():
        return
    data = json.loads(staged.read_text(encoding="utf-8"))
    saved = state.load()
    if not _same_account_stage(staged, data, saved):
        return
    # 管理器切档、重开同图后禁止旧准备文件覆盖新局。
    if _BATTLE_STATE_PATH.exists():
        old = json.loads(_BATTLE_STATE_PATH.read_text(encoding="utf-8"))
        identity = data.get("contact_tx", {}).get("origin", data)
        if (any(old.get(k) != identity.get(k) for k in ("uid", "mission_id", "battle_started_ns", "seed"))
                or (reinforce and old.get("turn") != data.get("turn"))):
            staged.unlink()
            return
    receipt = data.get("enemy_receipt") or {}
    if reinforce:
        # 增援只在续战投影或首次两队生涯进度需要联写时才留准备文件。
        rec = saved.get("mission_act_info") or {}
        if rec or RESUME_ENABLED:
            done = (all(str(data[k]) == rec.get(k) for k in ("mission_id", "seed", "turn", "ap"))
                    and rec.get("spot_act_info") == _guard_wire_rows(
                        data["spot_act_info"], homes=data.get("guard_home", {})))
        else:
            done = bool(saved.get("_career_quests", {}).get("events", {}).get("reinforce_team2"))
        done = done and str(state.ui(saved).get("id")) == data.get("uid")
    elif data.get("contact_tx", {}).get("kind") == "result":
        # 同批的另一处接战仍可待结。用这笔经验账的键判断 L1 是否已提交。
        done = data["contact_tx"]["key"] in (saved.get("battle_exp_log") or {})
    elif data.get("contact_tx", {}).get("kind") in ("field", "combat"):
        done = field.digest(saved) == data["contact_tx"]["digest"]
    elif data.get("contact_tx") or data.get("enemy_contact") or "end" in receipt:
        rec = saved.get("mission_act_info") or {}
        rows = _guard_wire_rows(data["spot_act_info"], homes=data.get("guard_home", {}))
        done = (str(data.get("seed")) == rec.get("seed") and str(data.get("turn")) == rec.get("turn")
                and rec.get("spot_act_info") == rows)
    else:
        done = receipt["key"] in (saved.get("battle_exp_log") or {})
    if done:
        staged.replace(_BATTLE_STATE_PATH)
        _BATTLE.clear()
        _BATTLE.update(data)
    else:
        staged.unlink()


def _commit_reinforcement(draft, career_changed):
    """仅战局变化就直接原子替换。需要联写时以玩家档提交为准。"""
    if not RESUME_ENABLED and not career_changed:
        return _write_contact_state(_BATTLE_STATE_PATH)
    if RESUME_ENABLED:
        _persist_battle(draft=draft)
    staged = _BATTLE_STATE_PATH.with_suffix(".reinforce")
    _write_contact_state(staged)
    state.save(draft, "Mission/reinforceTeam")
    staged.replace(_BATTLE_STATE_PATH)


def _reset_epoch(d, mid, active=False):
    """关卡最近一次受回溯影响的轮次。弱回溯上游的局、部署和回执仍有效。"""
    if mid in zlsr_event.MISSIONS:
        return (d.get("gf_zlsr") or {}).get("epoch", 0)
    for cycle in (d.get("gf_ct") or {}).values():
        if isinstance(cycle, dict) and str(mid) in (cycle.get("resets") or {}):
            # 旧版只有开局写入过章轮次，未标记的上游部署与结果仍需兼容。
            return cycle["resets"][str(mid)] or (cycle.get("base_epoch", 0) if active else 0)
    return 0


def _prune_reset(data, stale):
    """分别判断归属。combinationInfo 能在旧局未清时独立开启另一张图的部署。"""
    active = _mi_int(data, "mission_id")
    deploy = _mi_int(data, "deploy_mission_id")
    last = data.get("last_result") or {}
    run = data.get("zlsr" if active in zlsr_event.MISSIONS else "gf_route") or {}
    if stale(active, run.get("epoch", 0), True):
        # 活动局已撤销，不保留旧防守、友军、回合缓存。支援跟随最后一次部署。
        keep = ("uid", "last_result", "enemy_seen", "enemy_receipt", "deploy_mission_id", "deploy_epoch",
                "support_limit", "support_team_ids", "support_result")
        data = {key: data[key] for key in keep if key in data}
        data.update(mission_id=0, spot_id=0, spot_act_info=[], belong=None, turn=1,
                    ap=BATTLE_AP_PER_TURN, seed=0, battle_started_ns=0, started=False,
                    pending_spot_change=[], turn_ended=0, reset_empty=True)
        if not deploy:
            data.update(support_limit=-1, support_team_ids=[], support_result={})
    if stale(deploy, data.get("deploy_epoch", 0)):
        data.pop("deploy_epoch", None)
        data.update(deploy_mission_id=0, support_limit=-1, support_team_ids=[], support_result={})
        if not active:
            data["reset_empty"] = True
    if stale(_mi_int(last, "mission_id"), last.get("reset_epoch", 0)):
        data["last_result"] = None
        if not active:
            data["reset_empty"] = True
    receipt = data.get("enemy_receipt") or {}
    if receipt.get("phase") and stale(receipt["phase"][0], 0):
        data.pop("enemy_receipt")
        data.pop("enemy_receipts", None)
        if not active:
            data["reset_empty"] = True
    return data


def _recover_reset():
    """L1 原子替换为提交点。准备文件只允许撤回本次替换的战场。"""
    path = _BATTLE_STATE_PATH
    undo = path.with_suffix(".reset")
    if not undo.exists():
        return
    record = json.loads(undo.read_bytes())
    saved = state.load()
    if not _same_account_stage(undo, record, saved):
        return
    if (str(state.ui(saved).get("id")) == record["uid"]
            and _reset_epoch(saved, record["mid"]) < record["epoch"]
            and path.exists() and hashlib.sha256(path.read_bytes()).hexdigest() == record["board"]):
        if record["old"] is None:
            path.unlink()
        else:
            temp = path.with_suffix(".reset.tmp")
            temp.write_bytes(record["old"].encode())
            temp.replace(path)
    undo.unlink()


def _commit_reset(d, ids, root, cache, note, *, expired_prefix=False):
    """调用方持有玩家锁与活动锁。合并清理 L1 投影，只提交一次玩家档。"""
    _recover_reset()
    info = d.get("mission_act_info")
    if isinstance(info, dict) and _mi_int(info, "mission_id") in ids:
        d["mission_act_info"] = None
    # 已经失效的前缀局独立撤销，不能扩大本次回溯的关卡、部署或回执范围。
    after = _prune_reset(dict(_BATTLE), lambda mid, epoch, active=False: mid in ids or (active and expired_prefix))
    # 506 的 battleFinish 可不带关卡号。即使在活动面板空场重置，也不能按 0 号局扣弹。
    if not after.get("mission_id"):
        after.setdefault("reset_empty", True)
    path = _BATTLE_STATE_PATH
    epoch = _reset_epoch(d, root)
    prepared = after != _BATTLE
    temp = path.with_suffix(".reset.tmp")
    if prepared:
        old = path.read_bytes().decode() if path.exists() else None
        raw = json.dumps(after, ensure_ascii=False, separators=(",", ":")).encode()
        record = dict(uid=str(state.ui(d)["id"]), mid=root, epoch=epoch, old=old,
                      _account_generation=state.account_generation(),
                      board=hashlib.sha256(raw).hexdigest())
    try:
        if prepared:
            temp.write_bytes(json.dumps(record, ensure_ascii=False).encode())
            temp.replace(path.with_suffix(".reset"))
            temp.write_bytes(raw)
            temp.replace(path)
        state.save(d, note)
    finally:
        # save 写日志时 L1 已替换。即使这时抛错，也必须发布新局并允许重取回执。
        committed = _reset_epoch(state.load(), root) == epoch
        if committed:
            if prepared:
                _BATTLE.clear()
                _BATTLE.update(after)
            if _mi_int(cache, "mission_id") in ids:
                cache.clear()
        if prepared:
            _recover_reset()
            temp.unlink(missing_ok=True)
    if not committed:
        raise OSError("活动重置未写入玩家档")


def _load_battle_state(*, strict=False, defer_l1=True):
    """恢复战斗；L1 暂缺时保留两盘并推迟核对败退/终局；strict=True 由换档复位调用。"""
    was_deferred = getattr(_load_battle_state, 'l1_deferred', None)
    _recover_reset()
    _recover_contact()
    _recover_contact(reinforce=True)
    try:
        data = json.loads(_BATTLE_STATE_PATH.read_text(encoding="utf-8"))
    except FileNotFoundError:
        if was_deferred:
            raise
        _load_battle_state.move_log_source = None
        return
    except Exception as exc:  # noqa: BLE001
        if was_deferred or strict:
            raise
        _load_battle_state.move_log_source = None
        print("[battle] load state failed: %s" % exc, flush=True)
        return
    if not isinstance(data, dict):
        if was_deferred:
            raise ValueError('invalid deferred battle state')
        _load_battle_state.move_log_source = None
        return
    battle_identity = tuple(data.get(k) for k in ('uid', 'mission_id', 'seed', 'battle_started_ns'))
    if was_deferred and battle_identity != was_deferred:
        raise ValueError('deferred battle identity changed')
    if state.L1_FILE.is_file():
        try:
            saved = state.load()
        except OSError as exc:
            # L1 暂不可读时不能带着未核对的战斗盘继续启动清理/补给或挂载原局。
            _load_battle_state.l1_deferred = battle_identity
            if strict or not defer_l1:
                raise
            print("[battle] restore deferred until L1 is readable: %s" % exc, flush=True)
            return
        previous = data
        data = _prune_reset(data, lambda mid, epoch, active=False: mid and epoch < _reset_epoch(saved, mid, active))
        if previous.get("gf_route") and previous.get("mission_id") and not data.get("mission_id"):
            # 重启不写 L1。只留辨别同一份旧续战记录所需的信息，不恢复战场。
            data["reset_empty"] = dict(uid=previous.get("uid"), mission_id=previous["mission_id"],
                                       seed=previous.get("seed"), gf_route={"epoch": previous["gf_route"].get("epoch")})
    if data.get("mission_id"):
        try:
            d = state.load()
        except OSError as exc:
            _load_battle_state.l1_deferred = battle_identity
            if not defer_l1:
                raise
            print("[battle] restore deferred until L1 is readable: %s" % exc, flush=True)
            return
        if was_deferred and data.get('uid') and str(data['uid']) != str(state.ui(d).get('id') or ''):
            raise ValueError('deferred battle does not belong to the active account')
        paid = d.get('_battle_terminal_loss')
        terminal = paid.get('terminal_defeat') if isinstance(paid, dict) else None
        # 败场已提交但战斗盘仍是清场前的同局快照：恢复已结算态，不能复活该局。
        if (isinstance(terminal, dict) and paid.get('kind') == 'lose'
                and paid.get('uid') == data.get('uid') == str(state.ui(d).get('id') or '')
                and paid.get('mission_id') == data.get('mission_id')
                and terminal.get('seed') == (data.get('seed') or 1)
                and terminal.get('started_ns') == (data.get('battle_started_ns') or 0)
                and data.get('terminal_defeat') == terminal):
            data = {'last_result': paid, 'uid': paid['uid']}
        else:
            # 弹粮与完整退场快照同一次换盘。只恢复同局同回合，不覆盖后续局面。
            saved = d.get('battle_defeat_pending')
            if (isinstance(saved, dict) and saved.get('defeat_pending') and
                    all(saved.get(k) == data.get(k) for k in ('uid', 'mission_id', 'seed', 'battle_started_ns', 'turn'))):
                data = saved
    if data.get("mission_id"):
        if not isinstance(data.get("belong"), dict):
            data["belong"] = _restore_legacy_belong(data["mission_id"], data.get("spot_act_info"), data)
        _load_battle_state.move_log_source = None
        _BATTLE.update(data)
        if 'move_log' in data:
            # 保留盘载轨迹的来源快照；增援只能隔离来源可核实的坏行。
            from copy import deepcopy

            moves = data['move_log']
            _load_battle_state.move_log_source = (
                tuple(data.get(k) for k in ('uid', 'mission_id', 'seed', 'battle_started_ns')),
                moves, deepcopy(moves))
        _load_battle_state.l1_deferred = None
        print("[battle] restored state: mission=%s turn=%s ap=%s spots=%d"
              % (data.get("mission_id"), data.get("turn"), data.get("ap"),
                 len(data.get("spot_act_info") or [])), flush=True)
        return
    _load_battle_state.move_log_source = None
    _load_battle_state.l1_deferred = None
    # 没有进行中的战斗：不恢复 deploy_mission_id（评审修复）。否则
    # Friend/teamGuns 会拿上一局的部署图取预设友军。
    # 常规清场不恢复上一局的部署图。回溯独立保留的异章部署仍属当前操作。
    _BATTLE.pop("deploy_mission_id", None)
    if data.get("reset_empty"):
        _BATTLE["reset_empty"] = data["reset_empty"]
        if data.get("deploy_mission_id"):
            for k in ("deploy_mission_id", "deploy_epoch", "support_limit", "support_team_ids", "support_result"):
                if k in data:
                    _BATTLE[k] = data[k]
    # 没有进行中的战斗，但可能留着刚结算的 last_result（实机序列
    # battleFinish → abortMission 之间服务端重启）。必须恢复它，否则
    # abortMission 的空请求体会落到 mid=0 的 lose 分支（胜利判负 /
    # 结算丢失）。last_result 里的 payload 由 abortMission/accountMission
    # 回放前再做一次类型归一（_normalize_mission_payload）。
    last = data.get("last_result")
    if isinstance(last, dict) and last.get("mission_id"):
        _BATTLE["mission_id"] = 0
        if data.get("combat_receipts"):
            _BATTLE["combat_receipts"] = data["combat_receipts"]
        if data.get("enemy_receipt"):
            _BATTLE["enemy_receipt"] = data["enemy_receipt"]
            _BATTLE["enemy_receipts"] = data.get("enemy_receipts", {})
        if data.get("enemy_seen"):
            _BATTLE["enemy_seen"] = data["enemy_seen"]
        _BATTLE["last_result"] = last
        _BATTLE["uid"] = data.get("uid") or ""
        print("[battle] restored last_result: mission=%s kind=%s"
              % (last.get("mission_id"), last.get("kind")), flush=True)


_load_battle_state()


# 续战（重登恢复作战）开关：**默认关闭**。
#
# 2026-10-04 定案（见 docs/M5.5_spotaction_breakthrough.md 续八）：
#   客户端续战落位 = 本地记录回放（PlayerPrefs 键 DeploymentPerform(22971) /
#   PerformEffect(22972) / PlayingPerformMoudle(22974) → DeploymentController::
#   LoadAllAction → PlayMoveRecord → CreateTeam）。写入侧唯一调用链是
#   `DeploymentBackgroundController::OnApplicationQuit`（BL 扫描：全库唯一调用者），
#   而 MonoBehaviour 消息只派发给**退出瞬间仍存活的场景对象**——离开地图时
#   `DeploymentController:OnDestroy()` 已经把组件销毁（实机日志实证），从主界面
#   退出/最近任务清理/强杀都不会落盘（本环境全部实测无写入）。
#   若仍下发 mission_act_info，客户端会显示「作战中」并允许「继续作战」进图，
#   但地图上没有任何梯队（LoadSpotaction/LoadAllAction/CreateTeam 在续战进图时
#   均未执行——方法执行指纹 flagprobe 实证），形成"空图死局"，体验比正常重新
#   部署更差。因此默认不下发：登录即"没有进行中的作战"，玩家重新部署。
#   GF_RESUME=1 打开旧行为（研究用；将来若能触发写侧落盘再启用）。
RESUME_ENABLED = os.environ.get("GF_RESUME", "0") == "1"


def _battle_mirror_id(row, key):
    value = row.get(key)
    if value is None or value == "":
        return 0
    if type(value) is int and value >= 0:
        return value
    if isinstance(value, str) and value.isascii() and value.isdecimal() and len(value) <= 19:
        return int(value)
    raise ValueError("invalid mirror %s" % key)


def _battle_mirror_rows(rows):
    """Separate malformed rows without changing the battle or attributing them to a team."""
    if not isinstance(rows, list):
        raise ValueError("invalid mirror spot_act_info container")
    valid, invalid = [], []
    for index, row in enumerate(rows):
        if isinstance(row, dict):
            try:
                if _battle_mirror_id(row, "spot_id") > 0:
                    _battle_mirror_id(row, "team_id")
                    valid.append(row)
                    continue
            except ValueError:
                pass
        invalid.append({"index": index, "row": row})
    return valid, invalid


def _battle_mirror_moves(moves):
    """Partition move rows without mutating the history or discarding damaged data."""
    if not isinstance(moves, list):
        return [], [{'container': moves}]
    valid, invalid = [], []
    for index, row in enumerate(moves):
        if isinstance(row, dict):
            try:
                if all(_battle_mirror_id(row, key) > 0 for key in ('team_id', 'to_spot_id', 'move_type')):
                    valid.append(row)
                    continue
            except ValueError:
                pass
        invalid.append({'index': index, 'row': row})
    return valid, invalid


def _battle_l1_record(*, spot_rows=None, move_rows=None, diagnose=True):
    """生成 L1 的 `mission_act_info`，不写文件。

    把战斗态落 L1 `mission_act_info`（**扁平记录**，不是 id->记录 的嵌套字典）。

    真形态（2026-10-03 客户端日志实证，见 docs/M5.5_spotactions 续五）：
    登录时 `LoginController.<CheckAndRequestUpdate>b__82_0(JsonData)` 直接
    `new MissionAction(data['mission_act_info'])` —— **传进去的就是这个键的值本身**，
    ctor 再从它里面读 `mission_id`/`spot_act_info` 等子键。所以：
      - 值必须是 object（写 list 会 `Instance of JsonData is not a dictionary`）；
      - **不能再套一层 mission_id**：套了就变成 `mission_id` 缺失 → ctor 读 0 →
        日志 `missionInfoId0数据未找到！` → NRE → 登录弹「账号数据异常,解析失败」。
      - 数值按 L1 全量口径给字符串（M4 state.py）；`spot_act_info` 这类嵌套结构
        给**真数组/真对象**，不要 json.dumps 成字符串。
    没有进行中的作战时该键为 `null`（真服务端实抓 samples.json 的 Index/index 实证）。

    GF_RESUME=0（默认）时本函数只把记录打到服务端日志、`mission_act_info` 恒 null，
    原因见上方 RESUME_ENABLED 注释。
    """
    mid = _BATTLE.get("mission_id")
    if not mid:
        return
    rows = _battle_spot_act() if spot_rows is None else spot_rows
    rec = {
        "mission_id": str(mid),
        "spot_id": str(_BATTLE.get("spot_id") or 0),
        "seed": str(_BATTLE.get("seed") or 0),
        "turn": str(_BATTLE.get("turn") or 1),
        "ap": str(_BATTLE.get("ap") or 0),
        "spot_act_info": _guard_wire_rows(rows),
    }
    # team_instance_info：**装 JSON 的字符串**（与 mission_combination_info 同款）。
    # `ReadTeamGunHp`(0x295f8d0) 对它走 ToString() → Replace("\\","") →
    # JsonMapper.ToObject，而 LitJson 的 JsonData.ToString() 对容器返回
    # "JsonData" ⇒ 直接给对象/数组会抛
    # `Invalid character 'J' in input string`（2026-10-04 实机实证，登录虽被
    # 上层 catch 不弹窗，但 mission_act_info 的解析到此中断）。
    # 解出的结构（运行时 dump 反汇编实证）：{ "<team_id>": { "guns_life":
    # { "<key>": {"id": <枪实例id>, "life": <血量>} } } }——**只回填枪血量**
    # （GF.Battle.Gun::set_life，查不到枪打日志「未找到gun」），不负责队伍落位。
    # guns_life 给空字典 = 默认满血（血量真值本来就在 L1 的 gun 数据里）。
    teams = {}
    positions = []
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("invalid mirror spot row")
        tid = _battle_mirror_id(row, "team_id")
        sid = _battle_mirror_id(row, "spot_id")
        if tid:
            teams[str(tid)] = {"guns_life": {}}
            if sid:
                positions.append((str(tid), sid))
    rec["team_instance_info"] = json.dumps(teams, separators=(",", ":"))
    # ally1_add：`ReadAllyDeployData`(0x2960508) 读取（ctor 0x295d544 **无条件**调用，
    # 传的是整个 mission_act_info）——**续战队伍落位的数据源**。值同样是
    # 「装 JSON 的字符串」（bool 参数=1 时 get_String→Replace→ToObject）：
    #   {"<team_id>": <spot_id>}   键 int.Parse、值 get_Int → 存 MissionAction[0x270]
    # 配套的 `target_moved_step`（LoadMoveStepData 0x295ee70，ctor 0x295d3fc 同样
    # 无条件调用）是移动轨迹回放，键同 int、值待解——先不发，落位先靠 ally1_add。
    if positions:
        rec["ally1_add"] = json.dumps(dict(positions), separators=(",", ":"))

    # target_moved_step：LoadMoveStepData(0x295ee70) 在 ctor 0x295d3fc 里
    # **bool=1（get_String）** 读取 ⇒ 值必须是「装 JSON 的字符串」。
    # confirmed 形状（运行时 _seg_5 反汇编，skillmap §7.1）：
    #   {"<to_spot_id>": {"<move_type>": {"<id>": 1}}}
    #   外层键 = 目标 spot_id；type 只保存 2/3/4/5/6/9/302/304，
    #   1/7/8 及其它全部跳过；最内层 id → hasMoveStep(1)。
    # 最内层 id 用 move_log.team_id（inferred：MoveStepData.id 未逐字段证实）。
    # RESUME_ENABLED 仍默认 0（续战落位闸门不可达，见上）。
    _RESUME_MOVE_TYPES = (2, 3, 4, 5, 6, 9, 302, 304)
    moves = {}
    if move_rows is None:
        move_rows, _ = _battle_mirror_moves(_BATTLE.get('move_log', []))
    for m in move_rows:
        typ = _battle_mirror_id(m, 'move_type')
        if typ in _RESUME_MOVE_TYPES:
            tid = str(_battle_mirror_id(m, 'team_id'))
            to = str(_battle_mirror_id(m, 'to_spot_id'))
            moves.setdefault(to, {}).setdefault(str(typ), {})[tid] = 1
    if moves:
        rec["target_moved_step"] = json.dumps(moves,
                                              separators=(",", ":"))

    if not RESUME_ENABLED:
        # 只留档到服务端日志，不下发（原因见 RESUME_ENABLED 注释）。
        if diagnose:
            print("[resume] suppressed mission_act_info: mission=%s turn=%s ap=%s spots=%d rec=%s"
                  % (mid, rec["turn"], rec["ap"], len(rows),
                     json.dumps(rec, ensure_ascii=False, separators=(",", ":"))),
                  flush=True)
        rec = None

    return rec

def _persist_battle(*, draft=None, l1_mirror=True):
    mid = _BATTLE.get("mission_id")
    if not mid:
        return
    if not l1_mirror:
        _save_battle_state(strict=True)
        return
    phase = (_BATTLE.get("enemy_turn_cache") or {}).get("phase")
    if draft is None and (_pending_contacts() or (phase and phase == _enemy_phase())):
        return _commit_contact()
    if draft is not None and not RESUME_ENABLED:
        return
    rec = _battle_l1_record()
    if rec is not None:
        field.save_record(mid, rec)

    def apply(target):
        target["mission_act_info"] = rec

    if draft is not None:
        return apply(draft)
    state.mutate(apply, "battle: mission %s turn %s ap %s -> %s"
                 % (mid, _BATTLE.get("turn"), _BATTLE.get("ap"),
                    "record" if rec else "null (GF_RESUME=0)"))
    _save_battle_state()


def _clear_battle_l1(mid):
    def apply(l1):
        l1["mission_act_info"] = None

    state.mutate(apply, "battle: abort mission %s -> null" % mid)


def _clear_stale_resume_on_startup():
    """GF_RESUME=0 时清掉 L1 里残留的 mission_act_info。

    服务端重启后 `_BATTLE` 可能没有进行中的作战（battle_state.json 丢失或
    上一场已结束），但 L1 可能仍留着上一次的 mission_act_info。旧实现只在
    发生战斗事件/battleFinish 时才写 null，于是登录会显示「作战中」却点不进
    （续战关闭时这是空图死局）。启动时若没有恢复中的战斗，直接清成 null。
    """
    if (RESUME_ENABLED or int(_BATTLE.get("mission_id") or 0)
            or getattr(_load_battle_state, 'l1_deferred', False)):
        return  # 战斗盘已存在但仍待核对；即使 L1 此时恢复可读也不可清镜像。
    try:
        if state.load().get("mission_act_info") is not None:
            _clear_battle_l1(0)
            print("[resume] startup cleared stale mission_act_info "
                  "(GF_RESUME=0)", flush=True)
    except Exception as exc:  # noqa: BLE001 —— 启动清理失败不该阻塞服务
        print("[resume] startup clear failed: %s" % exc, flush=True)


_clear_stale_resume_on_startup()


# ---------------------------------------------------------------- 妖精/其它战场技能
# 路由：Mission/fairySkillPerform（实抓 mission_bodies.log:15637 /
# requests.log:158618-158620），以及客户端常量表里同族的
# sangvis/vehicle/myforce/arbitrary/building SkillPerform。
#
# 请求体（实抓）：{"fairy_team_id":1,"mission_skill_config_id":1510,
#                  "fairy_spot":97255,"spot_id":[97255]}
# 反汇编 RequestFairySkillStart::SuccessJsonHandleData(0x2b1be08)：
#   **不做业务结算**，而是把响应当 MissionAction 增量交给通用 loader；
#   只有 spot_trans_buiding(0x2b1c048) 与 ap(0x2b1c2b0) 是直接 Contains 读取，
#   其余 loader（teleport/spotTrans/nightEnemy/skill/dieEnemy/allyChange）都是
#   可选键。因此最小合法响应 = {"ap": ...} / {}。
# 技能表 = STC 5046（StcMission_skill），不是 5001：
#   1510 = [illumine, group_id=15, level=10, itemCose=3, startRange=600]。
#   同组 id = group*100 + level（shield 501-510 / reinforce 801-810 /
#   airborne 901-910 / illumine 1501-1510 / heal 2401-2410）。
# 客户端自己扣 FairySupportCommand 与 missionSkill.consumption；服务端**不重复扣**，
# 只做可用性校验与战斗态同步（扣两次会少道具）。
_MISSION_SKILL_CACHE = None
_MISSION_SKILL_SRC = None


def _mission_skill_index():
    """5046 行 → {id: 行}（mtime 变化时重建）。"""
    global _MISSION_SKILL_CACHE, _MISSION_SKILL_SRC
    try:
        src = stc("5046")
    except (OSError, TypeError, ValueError):
        return {}
    if _MISSION_SKILL_CACHE is None or _MISSION_SKILL_SRC is not src:
        out = {}
        for r in (src.get("rows") if isinstance(src, dict) else src) or []:
            try:
                out[int(r[0])] = r
            except (IndexError, TypeError, ValueError):
                continue
        _MISSION_SKILL_CACHE = out
        _MISSION_SKILL_SRC = src
    return _MISSION_SKILL_CACHE or {}


def _mission_skill_row(cfg_id):
    row = _mission_skill_index().get(int(cfg_id or 0))
    if not row:
        return None
    return {
        "id": int(row[0]),
        "code": str(row[2] or ""),
        "group_id": int(row[5] or 0) if len(row) > 5 else 0,
        "level": int(row[6] or 0) if len(row) > 6 else 0,
        "item_cose": int(row[7] or 0) if len(row) > 7 else 0,
        "start_range": int(row[8] or 0) if len(row) > 8 else 0,
    }


def _fairy_skill_cfg_id(ftid, requested):
    """生效的 mission_skill_config_id：请求优先，0 时按 L1 反算。

    5046 对 group_id<100 的 240 行全部满足 id = group_id*100 + level
    （skillmap §10.1，confirmed）。5115.skill_id 的 `*N` 形态里 N 是主技能
    group（如 illumine 妖精 `*15` + skill_lv 10 → 1510，与实抓请求一致）；
    固定数字形态（9001xx）不是 5046 地图技能路径，反算失败就返回 0。
    """
    try:
        cfg = int(requested or 0)
    except (TypeError, ValueError):
        cfg = 0
    if cfg:
        return cfg
    fairy = _fairy_for_team(ftid)
    if not fairy:
        return 0
    info = _fairy_table_row(fairy.get("fairy_id"))
    if not info:
        return 0
    skill = str(info[1] or "").strip()
    if not skill.startswith("*"):
        return 0
    try:
        group = int(skill[1:])
        lv = int(fairy.get("skill_lv") or 1)
    except (TypeError, ValueError):
        return 0
    return group * 100 + max(1, min(10, lv))


def _item_count(item_id):
    for it in state.load().get("item_with_user_info") or []:
        if str(it.get("item_id")) == str(item_id):
            try:
                return int(it.get("number") or 0)
            except (TypeError, ValueError):
                return 0
    return 0


def _fairy_for_team(team_id):
    """L1 fairy_with_user_info 里 team_id 对应的妖精行（没有回 None）。"""
    for row in (state.load().get("fairy_with_user_info") or {}).values():
        if isinstance(row, dict) and str(row.get("team_id")) == str(team_id):
            return row
    return None


FAIRY_COMMAND_ITEM = 509


def _fairy_skill_response(perform=None):
    """最小合法响应：ap + 当前 spot_act_info + 各 loader 空数组。

    `RequestFairySkillStart::SuccessJsonHandleData`(0x2b1be08) 直接
    Contains 的只有 `ap` / `building_info`；其余 loader
    （`MissionAction::LoadSkillData` 0x296d94c）都有 Contains 守卫，
    空数组 = `IsJsonArrayNull` 直接 return，安全（skillmap §10.2）。

    **删除**：`airborne_2` 与顶层 `next_skill_cd_turn` —— 两者都不被任何
    loader 读取（臆造键）。将来若有官方 CD 样本，`next_skill_cd_turn`
    应放进 `fairy_skill_perform` 条目；条目 4 键的字段顺序/类型仍是
    inferred，未抓到样本，所以默认给空数组，不伪造条目。

    `building_info` 是 SuccessJsonHandleData 直接 Contains 的键：补当前任务
    的合法建筑实例（与 Mission/startMission 同源），不再回缺失键。
    """
    mid = int(_BATTLE.get("mission_id") or _BATTLE.get("deploy_mission_id") or 0)
    buildings = _mission_buildings(mid) if mid else {}
    return {
        "ap": _BATTLE.get("ap") or 0,
        "building_info": buildings,
        # 与 Mission/startMission 同口径：spot_trans_buiding 走
        # ReadBuildingAction(..., bool=1) 的 JsonMapper.ToObject(value.ToString())，
        # 必须是 JSON 字符串；传对象会得到 "JsonData" → Invalid character 'J'。
        "spot_trans_buiding": json.dumps(buildings, ensure_ascii=False),
        "spot_act_info": _guard_wire_rows(_battle_spot_act()),
        "fairy_skill_perform": list(perform or []),
        "fairy_skill_on_spot": field.wire(mid).get("fairy_skill_on_spot", {}),
        "fairy_skill_on_team": [],
        "fairy_skill_on_enemy": [],
        "fairy_skill_on_squad": [],
        "fairy_skill_on_ally": [],
        "fairy_skill_on_sangvis": [],
        "fairy_skill_on_vehicle": [],
        "fairy_skill_on_friend_team": [],
        "fairy_skill_on_friend_sangvis": [],
    }


def _ensure_spot_row(rows, by_spot, spot_id):
    """取/补一个最小 SpotAction 行（空降落点用；if_random 取 5002 真值）。"""
    spot_id = int(spot_id)
    row = by_spot.get(spot_id)
    if row is None:
        row = {"spot_id": spot_id, "team_id": 0, "sangvis_team_id": 0,
               "vehicle_with_user_id": 0, "enemy_team_id": 0,
               "enemy_instance_id": 0, "boss_hp": 0,
               "enemy_hp_percent": 0.0, "enemy_ai": 0,
               "enemy_ai_para": "",
               **_spot_hostage_fields(_BATTLE.get("mission_id") or 0,
                                     spot_id),
               "belong": 1, "supply_count": 0,
               "fix_count": 0,
               "if_random": _spot_if_random(_BATTLE.get("mission_id"),
                                            spot_id),
               "ally_instance_ids": [],
               "squad_instance_ids": [], "seed": _battle_seed()}
        rows.append(row)
        by_spot[spot_id] = row
    return row


def _fairy_airborne(fairy_spot, target_spots, ftid=0):
    """空降：把 fairy_spot 上该妖精梯队的全部 person 行搬到目标点。

    校验（skillmap §8.2–8.4）：
      · `_fairy_for_team(ftid)` 必须存在（妖精已编入该梯队）；
      · 源点行必须是 ftid 的 person（team_id/sangvis_team_id/
        vehicle_with_user_id 任一等于 ftid），避免搬错队；
      · 目标点必须在本图 5002 点位表内，且与 fairy_spot 沿 route 可达
        （BFS）。`spot_belong_condition` 位语义未解码，不据此硬拒。
    搬：team_id / sangvis_team_id / vehicle_with_user_id +
    ally_instance_ids / squad_instance_ids；同步 team_spots / spot_id。
    占领延后到 Mission/endTurn 结算（用户口径 2026-11-22：驻守≠占领），
    落点行 belong 保持原值（敌方 2 / 中立 3）。
    """
    mid = int(_BATTLE.get("mission_id") or 0)
    try:
        ftid = int(ftid or 0)
        fairy_spot = int(fairy_spot or 0)
    except (TypeError, ValueError):
        return False
    if not ftid or _fairy_for_team(ftid) is None:
        print("[fairy] airborne rejected: fairy_team_id=%s not in L1" % ftid,
              flush=True)
        return False
    valid = {int(s[0]) for s in _map_spots(mid)}
    routes = _map_spot_routes(mid)
    target = 0
    for sid in target_spots or []:
        try:
            sid = int(sid)
        except (TypeError, ValueError):
            continue
        if not sid or sid == fairy_spot:
            continue
        if valid and sid not in valid:
            print("[fairy] airborne target %s not in map" % sid, flush=True)
            continue
        if sid in field.closed_spots(mid, 1, transfer=True):
            continue
        if routes and not _route_reachable(routes, fairy_spot, sid):
            print("[fairy] airborne target %s unreachable from %s"
                  % (sid, fairy_spot), flush=True)
            continue
        target = sid
        break
    if not target:
        return False
    rows = _BATTLE.get("spot_act_info") or []
    by_spot = {int(r.get("spot_id") or 0): r for r in rows}
    src = by_spot.get(fairy_spot)
    if src is None:
        print("[fairy] airborne rejected: no spot row at %s" % fairy_spot,
              flush=True)
        return False
    person_fields = ("team_id", "sangvis_team_id", "vehicle_with_user_id")
    if not any(int(src.get(f) or 0) == ftid for f in person_fields):
        print("[fairy] airborne rejected: fairy team %s not at spot %s"
              % (ftid, fairy_spot), flush=True)
        return False
    # 先存目标点原归属（用户口径 2026-11-22：驻守≠占领，空降不占领）：
    # 优先取已有行的 belong；目标点没有行时退回运行时归属表（5002 belong
    # 列初值，缺省由 _spot_row_belong 归一为 3 中立）。必须先存再落人：
    # _ensure_spot_row 新建行的 belong=1 初值若不恢复，后续 _settle_spot_
    # capture 的 _merge_spot_rows 合并同点两行时会走「任一行是我方就取 1」
    # 规则（_merge_spot_row_into），把真敌行/中立行拉成 1，绕过「占领统一
    # 到 Mission/endTurn 结算」。
    old_row = by_spot.get(target)
    old_belong = _spot_row_belong(old_row.get("belong")) if old_row is not None \
        else _spot_row_belong((_battle_belong() or {}).get(target, 0))
    dst = _ensure_spot_row(rows, by_spot, target)
    moved = False
    for f in person_fields:
        val = int(src.get(f) or 0)
        if not val:
            continue
        if int(dst.get(f) or 0) and int(dst.get(f) or 0) != val:
            # 落点已有别的队伍：不覆盖，保留原队并用新行承接（同一 spot
            # 多行的口径与 _spot_act_rows 一致）。
            dst = dict(dst)
            rows.append(dst)
            by_spot[target] = dst
        dst[f] = val
        src[f] = 0
        if f == "team_id":
            _BATTLE.setdefault("team_spots", {})[str(val)] = target
        moved = True
    for key in ("ally_instance_ids", "squad_instance_ids"):
        ids = [int(x) for x in (src.get(key) or [])]
        if not ids:
            continue
        cur = [int(x) for x in (dst.get(key) or [])]
        for x in ids:
            if x not in cur:
                cur.append(x)
        dst[key] = cur
        src[key] = []
        moved = True
    if not moved:
        return False
    # 空降同样延后到 Mission/endTurn 结算占领（底层逻辑统一：驻守≠占领；
    # 特殊关卡例外以后单独处理）。恢复原归属：新建行 belong=1 的初值不能
    # 留下，否则同点合并时会把目标点拉成己方（见上方 old_belong 注释）。
    dst["belong"] = old_belong
    _BATTLE["spot_id"] = target
    print("[fairy] airborne team=%s %s -> %s" % (ftid, fairy_spot, target),
          flush=True)
    return True


def _fairy_hit_enemy(target_spots, ratio):
    """对目标点敌队做服务端血量记账（客户端本地战斗另算）。"""
    hit = False
    for sid in target_spots or []:
        try:
            sid = int(sid)
        except (TypeError, ValueError):
            continue
        for row in _BATTLE.get("spot_act_info") or []:
            if int(row.get("spot_id") or 0) != sid:
                continue
            if not int(row.get("enemy_team_id") or 0):
                continue
            hp = round(_enemy_row_hp_percent(row) * ratio, 4)
            row["enemy_hp_percent"] = hp
            if "hp_percent" in row and "resident_hp_projection" not in row:
                row["hp_percent"] = hp
            hit = True
    return hit


def _fairy_reinforce():
    """增援：5016 有 reinforce_ally_team/reinforce_ally_spot 时补一个友军实例。

    当前数据里这两个列在 11482/10820 均为空（实测），所以实际不会触发；
    没有瞎猜 ally_team_id。
    """
    mid = int(_BATTLE.get("mission_id") or 0)
    row = _mission_row(mid) or {}
    atid = _mi_int(row, "reinforce_ally_team")
    spot = _mi_int(row, "reinforce_ally_spot")
    if not atid or not spot:
        return False
    allies = _BATTLE.get("mission_ally_spots") or []
    if any(int(a.get("ally_team_id") or 0) == atid
           and int(a.get("spot_id") or 0) == spot for a in allies):
        return False
    new_rows, instances = _build_ally_state([dict(spot_id=spot, ally_team_id=atid)])
    _BATTLE.setdefault("mission_ally_spots", []).extend(new_rows)
    _BATTLE.setdefault("ally_instances", []).extend(instances)
    _attach_ally_spot_rows(_BATTLE.get("spot_act_info") or [])
    print("[fairy] reinforce ally_team=%s spot=%s" % (atid, spot), flush=True)
    return True


@handler("Mission/fairySkillPerform")
@zlsr_event.action
def mission_fairy_skill_perform(uid, req):
    """战场妖精技能（照明/空降/炮击/增援/治疗…）。

    请求键：fairy_team_id / mission_skill_config_id / fairy_spot / spot_id[]。
    校验：5046 行必须存在；item 509（妖精指令）不足时只记日志、不改账本
    （客户端自己扣，服务端重复扣会少道具——见上方注释）。
    未知 code 返回最小合法结构，**不落未注册兜底**。
    """
    try:
        ftid = int(req.get("fairy_team_id") or 0)
        fairy_spot = int(req.get("fairy_spot") or 0)
    except (TypeError, ValueError):
        ftid, fairy_spot = 0, 0
    # 请求里的 mission_skill_config_id 优先；为 0 时按 5115.skill_id `*N`
    # + L1 skill_lv 反算（skillmap §10.1）。
    cfg_id = _fairy_skill_cfg_id(ftid, req.get("mission_skill_config_id"))
    target_spots = []
    raw_spots = req.get("spot_id")
    if not isinstance(raw_spots, (list, tuple)):
        raw_spots = [raw_spots] if raw_spots not in (None, "") else []
    for x in raw_spots:
        try:
            target_spots.append(int(x))
        except (TypeError, ValueError):
            continue
    cfg = _mission_skill_row(cfg_id)
    if not cfg:
        print("[fairy] unknown mission_skill_config_id=%s (fairy_team=%s)"
              % (cfg_id, ftid), flush=True)
        return _fairy_skill_response()
    have = _item_count(FAIRY_COMMAND_ITEM)
    if cfg["item_cose"] and have < cfg["item_cose"]:
        # 客户端本地已校验/扣减；服务端只提示，不再扣第二次。
        print("[fairy] item %s low: have=%s need=%s skill=%s"
              % (FAIRY_COMMAND_ITEM, have, cfg["item_cose"], cfg["code"]),
              flush=True)
        return _fairy_skill_response()
    fairy = _fairy_for_team(ftid)
    if fairy is None:
        print("[fairy] fairy_team_id=%s not found in L1" % ftid, flush=True)
    code = (cfg["code"] or "").strip()
    if code == "illumine":
        # 夜视点位记录：供后续响应/调试查询；客户端本地做视野渲染。
        seen = _BATTLE.setdefault("night_vision_spots", [])
        for sid in target_spots:
            if sid and sid not in seen:
                seen.append(sid)
    elif code == "airborne":
        _fairy_airborne(fairy_spot, target_spots, ftid)
    elif code in ("Landmines", "position"):
        _fairy_hit_enemy(target_spots, 0.7)
    elif code == "reinforce":
        _fairy_reinforce()
    # air_attack / bombard / trap 在 5046 没有行（skillmap §10.3，
    # 0 行命中），原分支是死代码，已删除；若请求带这些 code，
    # 5046 查不到会先走上面的 unknown 分支。
    # heal/fighting/crit/armor/shield/defense/target/command/rescue/combo 等
    # 由客户端本地结算；服务端无血量/护盾字段可写，保持空效果。
    _BATTLE.setdefault("fairy_cd", {})[str(ftid)] = \
        int(_BATTLE.get("turn") or 1) + 1
    print("[fairy] perform team=%s cfg=%s code=%s spots=%s"
          % (ftid, cfg_id, code, target_spots), flush=True)
    resp = _fairy_skill_response()
    if os.environ.get("GF_FAIRY_LOG_STATE", "0") == "1":
        _persist_battle()
    return resp


@handler("Mission/sangvisSkillPerform")
@handler("Mission/vehicleSkillPerform")
@handler("Mission/myforceSkillPerform")
@handler("Mission/arbitrarySkillPerform")
def mission_other_skill_perform(uid, req):
    """同族战场技能最小合法响应（客户端常量表里存在这些路由）。

    没有对应的静态表/请求样本前不回未注册兜底：返回 ap + 当前
    spot_act_info，客户端通用 loader 按 Contains 读取，不会 NRE。
    """
    return {"ap": _BATTLE.get("ap") or 0,
            "spot_act_info": _guard_wire_rows(_battle_spot_act()),
            "fairy_effect": []}


@handler("Mission/endEnemyTurn")
@zlsr_event.action
@_contact_stage("end")
def mission_end_enemy_turn(uid, req):
    """敌方回合结束（实抓）。RequestEndEnemyTurnHandle(0x20d2e64) 是
    CheckEndlessScore 的消费端之一，积分关在此刷分。

    规格 A2.3：敌方路径点占领的唯一结算点。把所有带敌方守军
    （enemy_team_id != 0）点位 belong 置 2，同步 `_battle_belong()`；只收集
    本次非 2→2 的变化点位。白天图下发 `change_belong`（{点位str: 2}），
    夜战图下发全量 `night_spots`（belong 字符串，同 startTurn/endTurn 口径）。
    不结算合围、不判胜/判负、不挂 mission_win_result。
    """
    mid = int(_BATTLE.get("mission_id") or 0)
    changed = _enemy_capture_settle(mid, "Mission/endEnemyTurn")
    resp = {"spot_act_info": _guard_wire_rows(_battle_spot_act()),
            "type5_score": _refresh_type5_score(mid)}
    if _mission_special_type(mid) == 1:
        resp["night_spots"] = _night_spots_state(mid)
    else:
        resp["change_belong"] = {str(int(sid)): 2 for sid in changed}
    # ===== 第 4 轮 T4：endEnemyTurn 不判胜、不挂整关结果（R2/R3）=====
    # 包围结算与判胜统一在 Mission/startTurn；本端点只回回合态与归属。
    return resp
