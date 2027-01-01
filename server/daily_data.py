"""灰域探查（Daily）数据层：静态表读取 + 纯函数规则 + L1 状态读写。

契约来源：docs/DAILY_CONTRACT.md（Phase 0 反汇编/读表结论）。
静态表：tools/gen_daily_tables.py 生成 server/data/stc/daily_*.json；
        tools/build_stc_5209.py 生成 server/data/stc/daily_pass.json（5209）。

分层：
  1. 表读取（mtime 热加载，只读）
  2. 纯函数（不碰 L1）：地图选择 / spot 生成 / 任务选择 / 路线校验 /
     积分轮次 / 3 周换期 / 掉落 —— tools/verify_daily.py 直接单测这些
  3. L1 状态（**所有写入都走 state.mutate**）：
       daily_status_with_user_info       官方 16 键 + 扩展
                                          (state_type/cycle/completed_spots/
                                           plan_progress/point_item_id/
                                           perfect_prize/finish_prize)
       daily_map_with_user_info          当前布局 spot 数组（客户端 6 键 + 扩展）
       daily_map_route_with_user_info    map_id -> {map_id,is_check,route,route2}
       daily_point_claimed               cycle -> round -> [已领绝对阈值]
                                          （另有 "finish"/"perfect" 两个键）
       daily_first_clear                 "<map_id>:<spot_id>" -> cycle_id
       daily_cycle                       cycle_id/rotate_start_time/
                                          rotate_end_time/difficulty/map_id/
                                          item_id/pass_row_id/round/battles
       daily_exmission_log               [{mission_id,cycle,clear_time,...}]
       daily_event_state                 当前 spot/option/fight_environment_skill

开关：GF_DAILY=1 才读写状态；未设置时 index_payload() 返回**键完整但为空**
的壳（客户端 get_Count 不抛），所有 mutator 直接返回 disabled 结果。

本模块只被 handlers.py / tools 调用；不注册路由（接口层在 handlers.py）。
"""
import calendar
import hashlib
import json
import os
import threading
import time

import state

BASE = os.path.dirname(os.path.abspath(__file__))
STC_DIR = os.path.join(BASE, "data", "stc")

# 表号 → (文件名, 列名)。列名口径同 DAILY_CONTRACT.md §11。
TABLES = {
    5195: ("daily_map",
           ["id", "coordinate", "type", "random", "start", "prize_tag",
            "neighbor", "map_label", "boss"]),
    5200: ("daily_map_light",
           ["id", "season_code", "light_color", "light_pos", "light_dir",
            "light_angle", "light_brightness", "shadow_angle",
            "bright_contrast_ratio", "dark_contrast_ratio",
            "light_tex_brightness", "dir_light_shadow_colorLock",
            "model_tex_color", "state_code", "model_name",
            "dir_light_shadow_colorUnLock"]),
    5201: ("daily_map_model",
           ["id", "type", "difficulty_group", "height_region", "code",
            "icon_deviation"]),
    5203: ("daily_mission_group",
           ["id", "type", "difficulty", "difficulty_group", "state_type",
            "mission_group", "daily_pt"]),
    5206: ("daily_note", ["id", "name", "title", "code"]),
    5207: ("daily_gunequip_obtain",
           ["id", "type", "equip_or_gun_id", "get_type", "is_limit",
            "drop_difficulty"]),
    5208: ("daily_map_spot",
           ["id", "map_id", "spot_id", "spot_type", "sub_type",
            "difficulty_group", "model_code", "model_height"]),
    5209: ("daily_pass",
           ["id", "type", "pt", "gift", "gift2", "start_time", "end_time",
            "gift_background", "item"]),
    5210: ("daily_event", ["id", "name", "hint", "script", "options",
                           "notes"]),
    5211: ("daily_event_option",
           ["id", "fight_environment_skill_id", "description", "balance_out",
            "round_duration", "battle_duration", "delay"]),
    5212: ("daily_mission_difficulty_group",
           ["id", "name", "recommend_gun_level", "recommend_fairy_level",
            "recommend_fairy_tip", "recommend_fairies", "recommend_squad_level",
            "recommend_squad_tip", "recommend_squads", "recommended_vehicles",
            "recommended_vehicle_tip", "recommended_vehicles_effect",
            "default_effects", "event_effects", "default_bg", "event_bg"]),
    5230: ("daily_map_route", ["map_id", "route", "create_date",
                               "map_label"]),
    5231: ("daily_exmission_group",
           ["id", "mission_id", "state_type", "vehicle_id", "effect",
            "mission_floor"]),
}

STATE_KEYS = ("daily_status_with_user_info", "daily_map_with_user_info",
              "daily_map_route_with_user_info", "daily_point_claimed",
              "daily_first_clear", "daily_cycle", "daily_exmission_log",
              "daily_event_state")

_LOCK = threading.RLock()
_CACHE = {}
_ALT_ROUTES = {}


# ================================================================= 开关
# 启用标记的持久化配置文件（2026-11-27 第 18 轮新增）。
# 背景：GF_DAILY 只认环境变量，而 APK 端服务端进程（ServerService/MainActivity）
# **没有任何注入点**（宿主 start_server.bat:33 有 set GF_DAILY=1，APK 侧没有），
# 于是设备端 Daily/index 恒回 177B 空壳，客户端「灰域探查」入口
# DailyExploreUIController.InitDifficultyUI 拿不到难度数据 → prefab null →
# Instantiate 抛 ArgumentException → 整条 C5b/C6 取证通道被堵死
# （第 17 轮验收员实测：requests.log `-> 200 gw Daily/index resp=177B`）。
# 修复：环境变量优先，**其次读持久化配置文件** —— 不依赖任何进程启动方式，
# 只要文件存在就启用。文件格式 `{"enabled": true}`，路径
# <server>/data/daily_enabled.json（与其它运行时数据同目录，可随时删）。
_DAILY_FLAG_PATH = os.path.join(BASE, "data", "daily_enabled.json")


def _flag_file_enabled():
    """读持久化启用标记；文件缺失/损坏一律回 False（不影响环境变量路径）。"""
    try:
        with open(_DAILY_FLAG_PATH, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return False
    if not isinstance(data, dict):
        return False
    return bool(data.get("enabled"))


def enabled():
    """灰域数据层是否启用。

    判定顺序（任一命中即启用）：
      1) 环境变量 GF_DAILY 为真值（宿主 start_server.bat 用这条）；
      2) 持久化标记文件 <server>/data/daily_enabled.json 的 enabled=true
         （APK 端没有环境变量注入点，用这条兜底）。
    GF_DAILY=0/false/off 时**显式关闭**（连标记文件也不看），保留运维开关。
    """
    v = (os.environ.get("GF_DAILY") or "").strip().lower()
    if v in ("0", "false", "no", "off"):
        return False
    if v:
        return True
    return _flag_file_enabled()


def _disabled(reason="GF_DAILY 未开启"):
    return {"ok": False, "reason": reason, "disabled": True}


# ================================================================= 确定性随机
# 灰域所有"随机"都必须可复现（重登/重放同结果），因此不用 random 模块：
# 用 SHA-256 把 (cycle,map,spot...) 哈希成稳定序号。这里不是加密用途，
# 只是确定性取样/排序。
def _digest(*parts):
    raw = "|".join(str(p) for p in parts).encode("utf-8")
    return hashlib.sha256(raw).digest()


def _rand_int(n, *parts):
    """[0,n) 的稳定序号；n<=0 回 0。"""
    n = int(n)
    if n <= 0:
        return 0
    return int.from_bytes(_digest(*parts), "big") % n


def _order(items, *parts):
    """按 (parts, item) 的哈希稳定排序（替代 shuffle/sample）。"""
    return sorted(items, key=lambda x: _digest(*(tuple(parts) + (x,))))


# ================================================================= 表读取
def _path(name):
    return os.path.join(STC_DIR, name + ".json")


def _mtime(path):
    try:
        return os.path.getmtime(path)
    except OSError:
        return None


def _raw(name):
    """读 data/stc/<name>.json（mtime 缓存）；缺文件回 None。"""
    path = _path(name)
    mt = _mtime(path)
    if mt is None:
        return None
    with _LOCK:
        rec = _CACHE.get("raw:" + name)
        if rec and rec[0] == mt:
            return rec[1]
    with open(path, encoding="utf-8") as f:
        raw = json.load(f)
    with _LOCK:
        _CACHE["raw:" + name] = (mt, raw)
    return raw


def table(tid):
    """表号 → [dict]（列名按契约）。缺表/坏表回 []，不抛。"""
    name, cols = TABLES[tid]
    path = _path(name)
    mt = _mtime(path)
    if mt is None:
        return []
    key = "tbl:%d" % tid
    with _LOCK:
        rec = _CACHE.get(key)
        if rec and rec[0] == mt:
            return rec[1]
    try:
        raw = _raw(name)
        rows = [dict(zip(cols, r)) for r in (raw or {}).get("rows") or []]
    except (ValueError, TypeError):
        rows = []
    with _LOCK:
        _CACHE[key] = (mt, rows)
    return rows


def config_rows():
    return _raw("game_config_info") or []


def config_value(name, default=None):
    for row in config_rows():
        if isinstance(row, dict) and row.get("parameter_name") == name:
            return row.get("parameter_value")
    return default


def config_int(name, default=0):
    try:
        return int(str(config_value(name, default)).strip())
    except (TypeError, ValueError):
        return int(default)


def config_map(name):
    """'1:30,2:45' → {1:30,2:45}；坏值回 {}。"""
    out = {}
    for part in str(config_value(name, "") or "").split(","):
        part = part.strip()
        if ":" not in part:
            continue
        k, v = part.split(":", 1)
        try:
            out[int(k)] = int(v)
        except ValueError:
            continue
    return out


def progress_config():
    """game_config daily_progress（官方 "6:8317"）→ (boss 层数, 5079 prize)。"""
    raw = str(config_value("daily_progress", "") or "").strip()
    head, _, tail = raw.partition(":")
    try:
        return int(head), int(tail)
    except ValueError:
        return 0, 0


# ================================================================= 索引
def _spot_index():
    """daily_map_spot → ({map_id: [row...]}, {map_id: layout_label})。"""
    path = _path("daily_map_spot")
    mt = _mtime(path)
    if mt is None:
        return {}, {}
    with _LOCK:
        rec = _CACHE.get("spot_index")
        if rec and rec[0] == mt:
            return rec[1]
    by_map = {}
    for row in table(5208):
        by_map.setdefault(int(row["map_id"]), []).append(row)
    labels = {}
    for mid, rows in by_map.items():
        ids = [int(r["spot_id"]) for r in rows]
        # 5195 布局：label1 = spot_id 1..70，label2 = 71..141
        labels[mid] = 1 if (ids and max(ids) <= 70) else 2
    val = (by_map, labels)
    with _LOCK:
        _CACHE["spot_index"] = (mt, val)
    return val


def map_spots(map_id):
    by_map, _ = _spot_index()
    return list(by_map.get(int(map_id)) or [])


def map_ids():
    by_map, _ = _spot_index()
    return sorted(by_map)


def layout_label(map_id):
    _, labels = _spot_index()
    return int(labels.get(int(map_id)) or 0)


def _layout():
    """5195 → {label: {spot_id: row}}。"""
    path = _path("daily_map")
    mt = _mtime(path)
    if mt is None:
        return {}
    with _LOCK:
        rec = _CACHE.get("layout")
        if rec and rec[0] == mt:
            return rec[1]
    out = {}
    for row in table(5195):
        label = int(row.get("map_label") or 0)
        out.setdefault(label, {})[int(row["id"])] = row
    with _LOCK:
        _CACHE["layout"] = (mt, out)
    return out


def _cells(label):
    return _layout().get(int(label)) or {}


def neighbors(label, spot_id):
    row = _cells(label).get(int(spot_id))
    if not row:
        return []
    return [int(x) for x in str(row.get("neighbor") or "").split("|")
            if x.strip()]


def is_adjacent(label, a, b):
    return int(b) in neighbors(label, a)


def reachable(label, src, dst, passable=None):
    """5195 邻接图上 src→dst 是否连通（BFS）。

    客户端「自动计划」下发的是**目标点串**，相邻两个目标之间由 AI 自行
    寻路，不要求 5195 直接相邻（2026-10-29 实机 round1_i8.2：全选 34 个
    点，如 99→85 需经 92，客户端照常执行）。服务端只校验连通性。
    passable(spot_id) 可选：过滤不可通行点（默认全通行）。
    """
    src, dst = int(src), int(dst)
    if src == dst:
        return True
    seen = {src}
    queue = [src]
    head = 0
    while head < len(queue):
        cur = queue[head]
        head += 1
        for nxt in neighbors(label, cur):
            if nxt in seen:
                continue
            if passable is not None and not passable(nxt):
                continue
            if nxt == dst:
                return True
            seen.add(nxt)
            queue.append(nxt)
    return False


def _mission_group_index():
    path = _path("daily_mission_group")
    mt = _mtime(path)
    if mt is None:
        return {}
    with _LOCK:
        rec = _CACHE.get("mission_group")
        if rec and rec[0] == mt:
            return rec[1]
    out = {}
    for row in table(5203):
        key = (int(row["type"]), int(row["difficulty"]),
               int(row["difficulty_group"]), int(row["state_type"]))
        out[key] = row
    with _LOCK:
        _CACHE["mission_group"] = (mt, out)
    return out


def find_mission_group(spot_type, difficulty, difficulty_group, state_type):
    """按 (type,difficulty,difficulty_group,state_type) 找 5203 行。

    5203 没有 type=6/difficulty<4 的行（type6 只在难度 4），也没有
    difficulty_group=0 的行（不是战斗点）。回退顺序：
      原键 → 同 type/dg 的 state_type=1 → type=1 同难度 → type=1 同难度/dg6
    """
    idx = _mission_group_index()
    ty, diff, dg, st = (int(spot_type), int(difficulty),
                        int(difficulty_group or 0), int(state_type))
    for key in ((ty, diff, dg, st), (ty, diff, dg, 1),
                (1, diff, dg, st), (1, diff, dg, 1),
                (1, diff, 6, st), (1, 1, 1, st)):
        if key in idx:
            return idx[key]
    return None


def _split_ints(s):
    out = []
    for part in str(s or "").split(","):
        part = part.strip().rstrip("|")
        if not part:
            continue
        try:
            out.append(int(part))
        except ValueError:
            continue
    return out


# ================================================================= 任务/点数
def _mission_meta():
    """5016 精简索引：mission_id → (mission_item, daily_demand, name,
    recommend_gun_level)。

    5016 列序见 server/data/stc/_table_meta.json：94=mission_item、
    89=daily_demand、9=name、11=recommend_gun_level。只保留灰域用得到的字段。
    """
    path = _path("5016")
    mt = _mtime(path)
    if mt is None:
        return {}
    with _LOCK:
        rec = _CACHE.get("mission_meta")
        if rec and rec[0] == mt:
            return rec[1]
    out = {}
    with open(path, encoding="utf-8") as f:
        raw = json.load(f)
    for r in raw.get("rows") or []:
        try:
            out[int(r[0])] = (str(r[94] or ""), str(r[89] or ""),
                              str(r[9] or ""), int(r[11] or 0))
        except (IndexError, TypeError, ValueError):
            continue
    with _LOCK:
        _CACHE["mission_meta"] = (mt, out)
    return out


def mission_meta(mission_id):
    if not mission_id:
        return None
    return _mission_meta().get(int(mission_id))


def mission_pt(mission_id, fallback=0):
    """返回 (点数, 积分道具 id)。

    优先 5016.mission_item（形如 "10736:30"），回退 5203.daily_pt
    （此时道具 id 为 0，由调用方用 5209.item 补）。
    """
    meta = mission_meta(mission_id)
    if meta:
        item = meta[0].strip()
        if ":" in item:
            iid, num = item.split(":", 1)
            try:
                return int(num), int(iid)
            except ValueError:
                pass
    return int(fallback or 0), 0


def pick_mission(spot_type, difficulty, difficulty_group, state_type,
                 seed_parts):
    """确定性取一个 mission id：(任务 id, 点数, 积分道具 id)。"""
    row = find_mission_group(spot_type, difficulty, difficulty_group,
                             state_type)
    if not row:
        return 0, 0, 0
    pool = _split_ints(row.get("mission_group"))
    if not pool:
        return 0, 0, 0
    mid = pool[_rand_int(len(pool),
                         *(tuple(seed_parts) + (int(state_type),)))]
    pt, item = mission_pt(mid, int(row.get("daily_pt") or 0))
    return mid, pt, item


# ================================================================= 地图/spot
def difficulty_label(difficulty):
    """难度 1-3 → 5195 label1（地图 1-100）；难度 4 → label2（101-150）。"""
    return 2 if int(difficulty) >= 4 else 1


def map_pool(label):
    return [mid for mid in map_ids() if layout_label(mid) == int(label)]


def select_map_id(difficulty, cycle_id, avoid=0):
    """按 (cycle_id, difficulty) 确定性选图（重登/重放不换图）。

    avoid=上一周期的 map_id：换期时跳过它，保证「3 周重置换图」
    （池内至少 2 张图时一定不同）。
    """
    pool = map_pool(difficulty_label(difficulty))
    if not pool:
        return 0
    idx = _rand_int(len(pool), "map", int(cycle_id), int(difficulty))
    if avoid and len(pool) > 1 and int(pool[idx]) == int(avoid):
        idx = (idx + 1) % len(pool)
    return int(pool[idx])


def generate_spots(map_id, difficulty, cycle_id=1):
    """生成一张图的 spot 数组（daily_map_with_user_info 的行）。

    行里含客户端消费的 6 键（spot_id/spot_num/spot_type/mission/event/
    event_options）+ 服务端扩展键（子类型、昼夜任务 id、点数、装甲突击）。
    """
    rows = map_spots(map_id)
    if not rows:
        return []
    events = table(5210)
    option_num = max(1, config_int("daily_event_option_num", 3))
    exrows = table(5231)
    out = []
    for i, sp in enumerate(rows):
        sid = int(sp["spot_id"])
        ty = int(sp["spot_type"])
        dg = int(sp["difficulty_group"] or 0)
        sub = int(sp["sub_type"] or 0)
        seed = ("spot", int(cycle_id), int(map_id), sid)
        row = {
            "id": int(sp["id"]),
            "map_id": int(map_id),
            "spot_id": sid,
            # 起始点（sub_type=1）就是玩家当前所在点，必须一发下来就是
            # haveFinish=1（客户端 DailyMapHexData..ctor 用 spot_num>0 置
            # haveFinish）。2026-10-28 实机：起点 spot_num=0 时**所有点位**
            # 点「确认出击」只弹「不可探索的区域」、按钮暗金色；把起点
            # spot_num 改成 1 后按钮变亮黄且可正常出战（round_i8.2_1 与
            # _r82_33_panel.png 对比）。完成计数/首通判据走
            # completed_spots，不受这里影响。
            "spot_num": 1 if sub == 1 else 0,
            "spot_type": ty,
            "sub_type": sub,
            "difficulty_group": dg,
            "model_code": sp.get("model_code") or "",
            "model_height": sp.get("model_height") or "",
            "mission": "",
            "day_mission_id": 0,
            "night_mission_id": 0,
            "mission_pt_day": 0,
            "mission_pt_night": 0,
            "event": 0,
            "event_options": "",
            "state_type": 1,
            "daily_pt": 0,
            "pt_item_id": 0,
            "ex_mission_id": 0,
            "vehicle_id": 0,
            "effect": 0,
            "mission_floor": 0,
            "spot_index": i + 1,
        }
        if ty in (1, 2, 3, 6):
            day, pt_day, item_day = pick_mission(
                ty, difficulty, dg, 1, seed)
            night, pt_night, item_night = pick_mission(
                ty, difficulty, dg, 2, seed)
            if day or night:
                row["mission"] = "1:%d,2:%d" % (day, night)
                row["day_mission_id"] = day
                row["night_mission_id"] = night
                row["mission_pt_day"] = pt_day
                row["mission_pt_night"] = pt_night
                row["daily_pt"] = pt_day or pt_night
                row["pt_item_id"] = item_day or item_night
        elif ty == 4:
            if events:
                ev = events[_rand_int(len(events), *(seed + ("event",)))]
                opts = _split_ints(ev.get("options"))
                if opts:
                    picked = _order(opts, *(seed + ("opt",)))
                    picked = sorted(picked[:min(option_num, len(opts))])
                    row["event"] = int(ev["id"])
                    row["event_options"] = ",".join(str(x) for x in picked)
        elif ty == 7 and exrows:
            ex = exrows[_rand_int(len(exrows), *(seed + ("exmission",)))]
            row["ex_mission_id"] = int(ex["mission_id"])
            row["vehicle_id"] = int(ex["vehicle_id"])
            row["effect"] = int(ex["effect"])
            row["mission_floor"] = int(ex["mission_floor"])
        out.append(row)
    return out


def start_spot(spots):
    for s in spots or []:
        if int(s.get("sub_type") or 0) == 1:
            return int(s["spot_id"])
    for s in spots or []:
        if int(s.get("spot_type") or 0) != 5:
            return int(s["spot_id"])
    return 0


def boss_spots(spots):
    return [s for s in spots or [] if int(s.get("sub_type") or 0) == 2]


def required_spots(spots):
    """必打点：非障碍、非装甲突击（事件点算必打）。"""
    return [s for s in spots or []
            if int(s.get("spot_type") or 0) not in (5, 7)]


def build_status(map_id, difficulty, cycle_id, spots, cycle=None,
                 state_type=1, ex_ticket=None):
    """生成 daily_status_with_user_info（官方 16 键 + 扩展键）。"""
    req = required_spots(spots)
    item_id = 0
    if cycle:
        item_id = int(cycle.get("item_id") or 0)
    if not item_id:
        for s in spots or []:
            if int(s.get("pt_item_id") or 0):
                item_id = int(s["pt_item_id"])
                break
    if ex_ticket is None:
        ex_ticket = config_int("daily_ex_ticket", 3)
    # total_boss_num 是**本图 boss 点总数**（官方样本 41，且 total_complete_num=0
    # 时仍非 0），不是已击杀数。客户端 RefreshStatus 只在它非 0 时把
    # DailyGameAutoPlanController.Status 置 1；OnClickPlanMode 也只接受
    # Status==1/2（0 直接 return，实机 2026-10-28 17:2x 复现：按 btnAutoPlan
    # 无任何反应）。写成 0 会把代理计划永久锁死，所以这里按 5208.sub_type=2
    # 统计整张图的 boss 点（含未打）。
    boss_num = sum(1 for s in spots or []
                   if int(s.get("sub_type") or 0) == 2)
    return {
        "id": 0,
        "user_id": 0,
        "map_id": int(map_id),
        "difficulty": int(difficulty),
        "spot_id": int(start_spot(spots)),
        "prev_spot_id": 0,
        "skill_incr_id": 0,
        "fight_environment_skill": "",
        "ex_ticket": int(ex_ticket),
        "rotate_start_time": int((cycle or {}).get("rotate_start_time") or 0),
        "total_spot_num": len(req),
        "total_boss_num": int(boss_num),
        "total_complete_num": 0,
        "plan": "",
        "mission_drop": "",
        "total_ex_num": 0,
        # --- 服务端扩展（客户端不读，接口层/验收用）
        "state_type": int(state_type),
        "cycle": int(cycle_id),
        "completed_spots": [],
        "plan_progress": {"done": 0, "total": 0},
        "point_item_id": int(item_id),
        "perfect_prize": 0,
        "finish_prize": 0,
    }


# ================================================================= 5209/换期
def parse_dt(s):
    """北京时间串 "YYYY-mm-dd HH:MM:SS" → epoch 秒（坏值回 0）。"""
    try:
        return calendar.timegm(time.strptime(str(s)[:19],
                                             "%Y-%m-%d %H:%M:%S")) - 8 * 3600
    except (ValueError, TypeError):
        return 0


def pass_rows():
    return table(5209)


def pass_window(now=None, rows=None):
    """当前时间命中的 5209 行；没有精确命中时取最后一行 start<=now，
    再退到第一行；空表回 None。"""
    now = int(now if now is not None else state.now())
    rows = pass_rows() if rows is None else rows
    if not rows:
        return None
    for r in rows:
        if parse_dt(r.get("start_time")) <= now < parse_dt(r.get("end_time")):
            return r
    fallback = None
    for r in rows:
        if parse_dt(r.get("start_time")) <= now:
            fallback = r
    return fallback or rows[0]


def pass_end_ts(row):
    return parse_dt((row or {}).get("end_time"))


def pass_item(row):
    try:
        return int((row or {}).get("item") or 0)
    except (TypeError, ValueError):
        return 0


def pass_prize_lists(row):
    """5209 行 → (pt, gift, gift2)；三者数量不一致时按最短截断。"""
    if not row:
        return [], [], []
    pt = _split_ints(row.get("pt"))
    gift = _split_ints(row.get("gift"))
    gift2 = _split_ints(row.get("gift2"))
    n = min(len(pt), len(gift), len(gift2))
    return pt[:n], gift[:n], gift2[:n]


def max_point(pt_list):
    return max(pt_list) if pt_list else 0


def item_count(l1, item_id):
    """L1 item_with_user_info 里某道具的持有数（绝对值）。"""
    iid = str(item_id)
    for it in (l1 or {}).get("item_with_user_info") or []:
        if str(it.get("item_id")) == iid:
            try:
                return int(it.get("number") or 0)
            except (TypeError, ValueError):
                return 0
    return 0


def point_round(points, mp):
    """积分轮次：points<=MaxPoint → 1，否则 ceil(points/MaxPoint)。"""
    mp = int(mp)
    if mp <= 0:
        return 1
    points = int(points)
    return max(1, -(-points // mp))


def abs_threshold(round_no, threshold, mp):
    """第 round 轮第 i 档的绝对阈值 = (round-1)*MaxPoint + pt[i]。"""
    return (int(round_no) - 1) * int(mp) + int(threshold)


def point_prizes(before, after, pt_list, gift, gift2):
    """积分从 before 涨到 after 时新跨过的档位。

    首轮（round==1）发 gift，之后发 gift2（与客户端 HasCompleteFirstRound
    唯一判据一致：points > MaxPoint）。返回值按 round→档位顺序排列。
    """
    out = []
    mp = max_point(pt_list)
    if mp <= 0 or after <= before:
        return out
    for rnd in range(point_round(before, mp), point_round(after, mp) + 1):
        for i, th in enumerate(pt_list):
            a = abs_threshold(rnd, th, mp)
            if int(before) < a <= int(after):
                if rnd == 1:
                    prize = gift[i] if i < len(gift) else 0
                else:
                    prize = gift2[i] if i < len(gift2) else 0
                out.append({"round": rnd, "index": i, "threshold": th,
                            "abs": a, "prize_id": prize})
    return out


def cycle_expired(cycle, now=None):
    if not cycle:
        return True
    now = int(now if now is not None else state.now())
    end = int(cycle.get("rotate_end_time") or 0)
    return bool(end and now >= end)


def cycle_stale(cycle, row):
    """5209 当前行变了（换期）也算过期。"""
    if not cycle or not row:
        return False
    return int(cycle.get("pass_row_id") or 0) not in (0, int(row["id"]))


def build_cycle(difficulty, cycle_id, row, now, avoid_map=0):
    end = pass_end_ts(row)
    # 5209 行已过期（或时钟早于所有窗口）时不能把 cycle 建成立即过期，
    # 否则每次 ensure_state 都会换期；退回到 now+21 天。
    if end <= int(now):
        end = int(now) + 21 * 86400
    return {
        "cycle_id": int(cycle_id),
        "difficulty": int(difficulty),
        "map_id": int(select_map_id(difficulty, cycle_id, avoid_map)),
        "item_id": pass_item(row),
        "pass_row_id": int((row or {}).get("id") or 0),
        "rotate_start_time": int(now),
        "rotate_end_time": int(end),
        "round": 1,
        "battles": {},
        "plan_ids": [],
        "plan_score": 0,
        # startPlan 已整单扣费的 spot 列表（逐场 startMission 不再扣）。
        "plan_paid_spots": [],
        "onlyuseticket": False,
    }


# ================================================================= 路线
def official_route(map_id):
    for r in table(5230):
        if int(r["map_id"]) == int(map_id):
            return _split_ints(r.get("route"))
    return []


def _route_join(ids):
    return ",".join(str(x) for x in ids)


def route_is_valid(map_id, ids, max_len=None, require_start=True,
                   require_boss=False):
    """路线合法性：点都在图内、非障碍、相邻、长度/起终点约束。"""
    ids = [int(x) for x in ids or []]
    if not ids:
        return False, "空路线"
    if len(set(ids)) != len(ids):
        return False, "路线有重复点"
    if max_len and len(ids) > int(max_len):
        return False, "路线长度 %d > %d" % (len(ids), int(max_len))
    by_id = {int(s["spot_id"]): s for s in map_spots(map_id)}
    label = layout_label(map_id)
    for sid in ids:
        s = by_id.get(sid)
        if not s:
            return False, "spot %d 不在 map %d" % (sid, map_id)
        if int(s["spot_type"]) == 5:
            return False, "spot %d 是障碍" % sid
    if require_start and not any(int(s["sub_type"] or 0) == 1
                                 for s in [by_id[ids[0]]]):
        return False, "首点 %d 不是起点" % ids[0]
    for a, b in zip(ids, ids[1:]):
        if not is_adjacent(label, a, b):
            return False, "%d 与 %d 不相邻" % (a, b)
    if require_boss:
        if int(by_id[ids[-1]]["sub_type"] or 0) != 2:
            return False, "末点 %d 不是 boss" % ids[-1]
    return True, ""


def _bfs_path(label, src, dst, allowed):
    """在 allowed 点集内 BFS 最短路径（src/dst 必须在集内）。"""
    if src == dst:
        return [src]
    prev = {src: None}
    queue = [src]
    head = 0
    while head < len(queue):
        cur = queue[head]
        head += 1
        for nb in neighbors(label, cur):
            if nb not in allowed or nb in prev:
                continue
            prev[nb] = cur
            if nb == dst:
                path = [nb]
                while prev[path[-1]] is not None:
                    path.append(prev[path[-1]])
                return list(reversed(path))
            queue.append(nb)
    return []


def _greedy_walk(label, src, allowed, max_len, salt):
    """确定性贪心行走：从 src 起在 allowed 内不重复走，最多 max_len 点。"""
    path = [src]
    seen = {src}
    while len(path) < max_len:
        nbs = [n for n in neighbors(label, path[-1])
               if n in allowed and n not in seen]
        if not nbs:
            break
        nxt = _order(nbs, "walk", label, src, salt, len(path),
                     path[-1])[0]
        path.append(nxt)
        seen.add(nxt)
    return path


def build_alt_route(map_id, avoid=None, max_len=None):
    """生成第二条合法路线（route2）。

    官方 5230 的 route 是「从起点沿邻接链走 daily_spot_range 步」的建议
    路线（**不保证走到 boss**：多数图起点→boss 最短距离就是 11，而
    daily_spot_range=10）。因此 route2 也按同一口径生成：
      1. 起点→boss 的 BFS 最短路（必要时截到 max_len）；
      2. 若与官方路线相同/无路，用确定性贪心行走换一条；
    结果按 map_id 缓存（静态表不变）。
    """
    map_id = int(map_id)
    if map_id in _ALT_ROUTES:
        return list(_ALT_ROUTES[map_id])
    max_len = int(max_len or config_int("daily_spot_range", 10))
    spots = map_spots(map_id)
    by_id = {int(s["spot_id"]): s for s in spots}
    label = layout_label(map_id)
    allowed = {sid for sid, s in by_id.items() if int(s["spot_type"]) != 5}
    starts = [sid for sid, s in by_id.items()
              if int(s["sub_type"] or 0) == 1 and sid in allowed]
    bosses = [sid for sid, s in by_id.items()
              if int(s["sub_type"] or 0) == 2 and sid in allowed]
    avoid = [int(x) for x in (avoid or [])]
    cands = []
    for src in sorted(starts):
        for dst in sorted(bosses):
            path = _bfs_path(label, src, dst, allowed)
            if not path:
                continue
            for cand in (path, path[:max_len]):
                if 2 <= len(cand) <= max_len:
                    cands.append(cand)
    cands.sort(key=lambda p: (len(p), p))
    for path in cands:
        if path != avoid:
            _ALT_ROUTES[map_id] = list(path)
            return list(path)
    best = []
    for salt in range(64):
        for src in sorted(starts):
            path = _greedy_walk(label, src, allowed, max_len, salt)
            if len(path) < 2 or path == avoid:
                continue
            if len(path) > len(best):
                best = path
            if len(path) == max_len:
                _ALT_ROUTES[map_id] = list(path)
                return list(path)
    if best:
        _ALT_ROUTES[map_id] = list(best)
        return list(best)
    return []


def route_list_payload(state_view=None):
    """test/dailyMapRouteList 响应：{map_route_list:{map_id:{...}}}。"""
    if not enabled():
        return {"map_route_list": {}}
    st = state_view or read_state()
    saved = st.get("daily_map_route_with_user_info") or {}
    out = {}
    for row in table(5230):
        mid = int(row["map_id"])
        ent = saved.get(str(mid)) or {}
        off = official_route(mid)
        route = str(ent.get("route") or _route_join(off))
        alt = str(ent.get("route2") or _route_join(build_alt_route(mid, off)))
        out[str(mid)] = {"map_id": mid,
                         "is_check": int(ent.get("is_check") or 0),
                         "route": route, "route2": alt}
    return {"map_route_list": out}


# ================================================================= 计划串
def parse_plan(plan):
    """'score,flag|id,id,...' → dict；格式非法回 None（契约 §4.1）。"""
    s = str(plan or "").strip()
    if "|" not in s:
        return None
    head, id_part = s.split("|", 1)
    parts = head.split(",")
    if len(parts) != 2:
        return None
    score, flag = parts[0].strip(), parts[1].strip()
    if not score or not flag or flag not in ("0", "1"):
        return None
    try:
        score_i = int(score)
    except ValueError:
        return None
    ids = []
    if id_part.strip():
        for tok in id_part.split(","):
            tok = tok.strip()
            if not tok:
                return None
            try:
                ids.append(int(tok))
            except ValueError:
                return None
    return {"score": score_i, "onlyuseticket": flag == "1",
            "ids": ids, "raw": s}


def validate_plan(map_id, plan, spots=None, current_spot=0, max_range=None):
    """校验 plan 串：范围/障碍/重复/已完成/连通性/首点。

    返回 {"ok":bool,"reason":str,"plan":parse_plan(...),"ids":[...]}

    2026-10-29 修正（实机 round1_i8.2 全选）：
      · 客户端「全选」一次下发 34 个目标点；旧实现按 daily_spot_range=10
        整单拒绝（startPlan resp 125B），但客户端仍继续执行客户端侧计划 →
        status.plan_ids 与真实执行脱节、Daily/finishPlan 汇总为空。
        daily_spot_range 是 5230 官方推荐路线的步数（build_alt_route 同
        口径），**不是计划总点数上限**；只保留「不能超过地图点数」的
        防溢出检查。
      · 相邻两个目标点之间由客户端 AI 寻路，不要求 5195 直接相邻
        （99→85 实际经 92）。改为 5195 连通性校验（障碍点不可通行）。
    """
    p = parse_plan(plan)
    if p is None:
        return {"ok": False, "reason": "plan 格式非法（应为 score,flag|ids）"}
    ids = p["ids"]
    if not ids:
        return {"ok": False, "reason": "plan 没有目标点"}
    if len(set(ids)) != len(ids):
        return {"ok": False, "reason": "plan 有重复点"}
    mr = int(max_range or config_int("daily_spot_range", 10))
    by_id = {int(s["spot_id"]): s for s in (spots if spots is not None
                                            else map_spots(map_id))}
    if len(ids) > len(by_id):
        return {"ok": False,
                "reason": "plan 点数 %d > 地图点数 %d" % (len(ids), len(by_id))}
    label = layout_label(map_id)

    def passable(sid):
        s = by_id.get(sid)
        return True if s is None else int(s.get("spot_type") or 0) != 5

    for i, sid in enumerate(ids):
        s = by_id.get(sid)
        if not s:
            return {"ok": False, "reason": "spot %d 不在当前地图" % sid}
        if int(s["spot_type"]) == 5:
            return {"ok": False, "reason": "spot %d 是障碍点" % sid}
        try:
            done = int(s.get("spot_num") or 0) > 0
        except (TypeError, ValueError):
            done = False
        if done:
            return {"ok": False, "reason": "spot %d 已完成" % sid}
        if i == 0:
            cur = int(current_spot or 0)
            if cur and sid != cur and not reachable(label, cur, sid,
                                                   passable):
                return {"ok": False,
                        "reason": "首点 %d 与当前点 %d 不连通" % (sid, cur)}
        elif not reachable(label, ids[i - 1], sid, passable):
            return {"ok": False,
                    "reason": "spot %d 与 %d 不连通" % (ids[i - 1], sid)}
    return {"ok": True, "reason": "", "plan": p, "ids": ids,
            "max_range": mr, "map_id": int(map_id)}


# ================================================================= 开战/计划付费
def ticket_cost(spot):
    """单点探查许可证消耗：game_config daily_ticket 按 difficulty_group。"""
    dg = int((spot or {}).get("difficulty_group") or 0)
    return int(config_map("daily_ticket").get(dg, 0) or 0)


def resource_cost(difficulty):
    """单点四资源消耗：game_config daily_ticket_cost 按难度。

    配置形如 "1:60,60,60,60|2:90,90,90,90|…" → {"mp":60,"ammo":60,…}。
    """
    raw = str(config_value("daily_ticket_cost", "") or "")
    for part in raw.split("|"):
        head, _, tail = part.partition(":")
        if head.strip().isdigit() and int(head) == int(difficulty):
            vals = _split_ints(tail)
            if len(vals) >= 4:
                return {"mp": vals[0], "ammo": vals[1], "mre": vals[2],
                        "part": vals[3]}
    return {"mp": 0, "ammo": 0, "mre": 0, "part": 0}


def wallet(l1):
    """四资源余额（explore_info 是客户端顶栏锚，缺失回 user_info）。"""
    ex = (l1 or {}).get("explore_info") or {}
    u = (l1 or {}).get("user_info") or {}
    out = {}
    for key in ("mp", "ammo", "mre", "part"):
        v = ex.get(key)
        if v is None:
            v = u.get(key)
        try:
            out[key] = int(v or 0)
        except (TypeError, ValueError):
            out[key] = 0
    return out


def plan_costs(spots, difficulty):
    """计划总成本：只对战斗点收费（事件/装甲突击点不计入）。

    许可证按每点 difficulty_group，四资源按难度×战斗点数。
    """
    spots = [s for s in (spots or [])
             if int(s.get("spot_type") or 0) in (1, 2, 3, 6)]
    unit = resource_cost(difficulty)
    return {"permits": sum(ticket_cost(s) for s in spots),
            "resources": {k: unit[k] * len(spots) for k in unit}}


def team_level(l1):
    """L1 队伍等级（gun_with_user_info 最高 gun_level）——模拟战斗用。"""
    best = 0
    for row in (l1 or {}).get("gun_with_user_info") or []:
        try:
            best = max(best, int(row.get("gun_level") or 0))
        except (TypeError, ValueError):
            continue
    return best


def recommend_level(difficulty):
    for row in table(5212):
        if int(row.get("id") or 0) == int(difficulty):
            return int(row.get("recommend_gun_level") or 0)
    return 0


def mission_recommend(mission_id):
    meta = mission_meta(mission_id)
    return int(meta[3] or 0) if meta else 0


def simulate_win(l1, difficulty, mission_id):
    """计划模式跳过逐场时的胜负判定（PLAN_9 §3.5）。

    取 5212 难度推荐等级与 5016 任务推荐等级的最大值作门槛；
    队伍最高等级 >= 门槛即胜。数值口径固定、可复现（非随机）。
    """
    need = max(recommend_level(difficulty), mission_recommend(mission_id))
    if need <= 0:
        return True
    return team_level(l1) >= need


def spot_mission(spot, state_type):
    """当前昼夜状态下该灰域点要打的 mission id（装甲突击取 560xxx）。"""
    if int((spot or {}).get("spot_type") or 0) == 7:
        return int((spot or {}).get("ex_mission_id") or 0)
    key = "day_mission_id" if int(state_type) == 1 else "night_mission_id"
    return int((spot or {}).get(key) or 0)


def plan_battles(cycle, plan_ids):
    """plan 内已结算的战斗记录：spot_id → [battle_rec, ...]。"""
    ids = set(int(x) for x in (plan_ids or []))
    out = {}
    for key, rec in ((cycle or {}).get("battles") or {}).items():
        parts = str(key).split(":")
        if len(parts) < 3:
            continue
        try:
            sid = int(parts[2])
        except ValueError:
            continue
        if sid in ids:
            out.setdefault(sid, []).append(rec)
    return out


def merge_drops(drops):
    """把多份 mission_drop 合并（4 键计数相加）。"""
    total = empty_drop()
    for drop in drops:
        if not isinstance(drop, dict):
            continue
        for key in total:
            for gid, num in (drop.get(key) or {}).items():
                try:
                    total[key][str(gid)] = total[key].get(str(gid), 0) \
                        + int(num)
                except (TypeError, ValueError):
                    continue
    return total


def plan_drop_summary(cycle, plan_ids):
    """本 plan 已结算战斗的掉落汇总（mission_drop 4 键）。"""
    battles = plan_battles(cycle, plan_ids)
    return merge_drops([rec.get("drop") for recs in battles.values()
                        for rec in recs if isinstance(rec, dict)])


def _ticket_info(mode, permits, resources):
    zeros = {"mp": 0, "ammo": 0, "mre": 0, "part": 0}
    if mode == "ticket":
        return {"item_list": ({"10702": str(-int(permits))}
                              if permits else {}),
                "rs": zeros}
    rs = dict(zeros)
    for k, v in (resources or {}).items():
        rs[k] = -int(v)
    return {"item_list": {}, "rs": rs}


def start_battle(spot_id, mission_id, ticket_type=0, vehicle_count=0,
                 now=None):
    """Mission/startMission 灰域分支的校验 + 付费。

    返回：
      ok=True  → {mode,ticket_info,spot_id,mission_id,state_type,cycle,
                  replay,fight_environment_skill,cost}
      ok=False → {ok:False,reason}
    幂等键 (cycle,spot,mission)：同一场重放不再扣费（重登/重试不重复扣）。
    """
    if not enabled():
        return _disabled()
    now = int(now if now is not None else state.now())

    def fn(l1):
        st = read_state(l1)
        status = st["daily_status_with_user_info"]
        cyc = st["daily_cycle"]
        if not status or not cyc:
            return {"ok": False, "reason": "daily 状态未建档"}
        by_id = {int(s["spot_id"]): s
                 for s in st["daily_map_with_user_info"]}
        spot = by_id.get(int(spot_id))
        if not spot:
            return {"ok": False, "reason": "spot 不在当前地图"}
        mtype = int(spot.get("spot_type") or 0)
        day = int(spot.get("day_mission_id") or 0)
        night = int(spot.get("night_mission_id") or 0)
        ex = int(spot.get("ex_mission_id") or 0)
        mid = int(mission_id or 0)
        if mtype == 7:
            if mid != ex:
                return {"ok": False, "reason": "mission 不是该装甲突击点"}
            stype = 1
        elif mid == day:
            stype = 1
        elif mid == night:
            stype = 2
        else:
            return {"ok": False, "reason": "mission 不属于该 spot/state"}
        if mtype == 7 and int(vehicle_count or 0) > 1:
            return {"ok": False, "reason": "装甲突击最多 1 辆载具"}
        tickets = cyc.setdefault("tickets", {})
        key = "%d:%d:%d" % (int(cyc.get("cycle_id") or 0), int(spot_id), mid)
        skill = status.get("fight_environment_skill") or ""
        if key in tickets:
            rec = dict(tickets[key])
            # 重放响应里的 ticket_info 必须归零（round1 实机 group6b
            # requests.log:201787：同点再战 replay 仍回显 10702:-9）。
            # 依据 DAILY_CONTRACT §3.2（verified）：客户端
            # DailyExploreData::SetDailyExploreRes 对 item_list/rs 是
            # **加上增量**（GameData.SetItem(现值+value) / UserInfo.get_xxx
            # + value），首次 startMission 响应已让客户端本地扣过一次；
            # 重放再回放原负增量 → 客户端二次本地扣减（L1 只扣一次，两边
            # 漂移）。重放 = 本次请求没有发生扣费，故发零增量（形状同
            # _ticket_info：item_list={}、rs 四键全 0）。
            # 注意：plan 预付点的首次 startMission **不归零** —— 客户端
            # Daily/startPlan 的成功回调不解析任何键（§4.2 第 5 条
            # verified），逐场的 ticket_info 是本地同步扣费的唯一通道。
            rec["ticket_info"] = _ticket_info("ticket", 0, {})
            rec.update({"ok": True, "replay": True, "spot_type": mtype,
                        "cycle": int(cyc.get("cycle_id") or 0),
                        "fight_environment_skill": skill})
            return rec
        # 一个 spot 只结算一次：昼夜是两条 mission，但点位完成后再打另一条
        # 会重复拿点数/掉落（评审 8.3.2）。同一 mission 的重放已被上面的
        # tickets[key] 接住；这里只拦「已完成点位的另一条 mission」。
        done = set(int(x) for x in status.get("completed_spots") or [])
        if int(spot_id) in done:
            return {"ok": False, "reason": "spot 已完成，不能重复出击",
                    "replay": False}
        status["state_type"] = stype
        if mtype == 7:
            # 装甲突击消耗 ex_ticket（Mission/simu 扣、上限 daily_ex_ticket），
            # 出击本身不扣许可证/四资源。
            permits = 0
            unit = {"mp": 0, "ammo": 0, "mre": 0, "part": 0}
            mode = "ticket"
            prepaid = False
        else:
            permits = ticket_cost(spot)
            unit = resource_cost(status.get("difficulty")
                                 or cyc.get("difficulty"))
            paid_spots = set()
            for x in cyc.get("plan_paid_spots") or []:
                try:
                    paid_spots.add(int(x))
                except (TypeError, ValueError):
                    continue
            plan_charge = cyc.get("plan_charge") or {}
            # startPlan 已按整条 plan 扣过费；逐场 startMission 对同一批
            # 点位不再扣，避免「整单 + 逐场」重复扣（评审 8.3.4）。
            prepaid = bool(plan_charge) and int(spot_id) in paid_spots
            if prepaid:
                mode = str(plan_charge.get("mode") or "ticket")
            else:
                have_permits = item_count(l1, 10702)
                have_res = wallet(l1)
                can_permits = have_permits >= permits
                can_res = all(have_res[k] >= unit[k] for k in unit)
                tt = int(ticket_type or 0)
                mode = None
                if tt == 1:
                    mode = "ticket" if can_permits else (
                        "resource" if can_res else None)
                elif tt == 2:
                    mode = "resource" if can_res else (
                        "ticket" if can_permits else None)
                else:
                    mode = "ticket" if can_permits else (
                        "resource" if can_res else None)
                if mode is None:
                    return {"ok": False, "reason": "探查许可证/四资源不足",
                            "ticket_info": _ticket_info("ticket", 0, {})}
        if not prepaid:
            if mode == "ticket":
                if permits:
                    state.add_item(l1, 10702, -permits)
            else:
                for k, v in unit.items():
                    if v:
                        state.add_wallet(l1, **{k: -v})
        info = _ticket_info(mode, permits, unit)
        rec = {"mode": mode, "ticket_info": info,
               "spot_id": int(spot_id), "mission_id": mid,
               "state_type": stype, "cycle": int(cyc.get("cycle_id") or 0),
               "time": now, "prepaid": bool(prepaid),
               "cost": {"permits": permits, "resources": dict(unit)}}
        tickets[key] = rec
        l1["daily_cycle"] = cyc
        l1["daily_status_with_user_info"] = status
        out = dict(rec)
        out.update({"ok": True, "replay": False, "spot_type": mtype,
                    "fight_environment_skill": skill})
        return out

    return state.mutate(fn, note="daily: startMission spot=%s mission=%s"
                        % (spot_id, mission_id))


def start_plan(plan, now=None):
    """Daily/startPlan：校验路线 + 按 onlyuseticket 整单扣费 + 保存 plan。

    付费方式二选一（许可证或四资源），不足整单拒绝（不混扣、不部分扣）。
    幂等键 (cycle, plan 串哈希)：同一 plan 重放不重复扣。
    """
    if not enabled():
        return _disabled()
    if not str(plan or "").strip():
        return {"ok": False, "reason": "plan 为空"}

    def fn(l1):
        st = read_state(l1)
        status = st["daily_status_with_user_info"]
        cyc = st["daily_cycle"]
        if not status or not cyc:
            return {"ok": False, "reason": "daily 状态未建档"}
        # 先按 plan 串哈希判重放：同一 plan 即使点位已打完也不再扣费/再校验
        p0 = parse_plan(plan)
        if p0 is None:
            return {"ok": False, "reason": "plan 格式非法（应为 score,flag|ids）"}
        h = hashlib.sha256(("%d|%s" % (
            int(cyc.get("cycle_id") or 0), p0["raw"])).encode("utf-8")
        ).hexdigest()[:16]
        prev = cyc.get("plan_charge") or {}
        if prev.get("plan_hash") == h:
            out = {k: v for k, v in prev.items() if k != "plan_hash"}
            out.update({"ok": True, "replay": True, "plan": p0["raw"],
                        "ids": list(cyc.get("plan_ids") or p0["ids"]),
                        "status": status})
            return out
        res = validate_plan(cyc.get("map_id") or status.get("map_id"), plan,
                            spots=st["daily_map_with_user_info"],
                            current_spot=status.get("spot_id") or 0)
        if not res["ok"]:
            return res
        p = res["plan"]
        by_id = {int(s["spot_id"]): s
                 for s in st["daily_map_with_user_info"]}
        spots = [by_id[sid] for sid in res["ids"] if sid in by_id]
        costs = plan_costs(spots, status.get("difficulty")
                           or cyc.get("difficulty") or 1)
        mode = "ticket" if p["onlyuseticket"] else "resource"
        if mode == "ticket":
            have = item_count(l1, 10702)
            if have < costs["permits"]:
                return {"ok": False, "reason": "探查许可证不足",
                        "need": costs["permits"], "have": have}
            if costs["permits"]:
                state.add_item(l1, 10702, -costs["permits"])
            info = _ticket_info("ticket", costs["permits"], {})
        else:
            have = wallet(l1)
            short = [k for k in costs["resources"]
                     if have[k] < costs["resources"][k]]
            if short:
                return {"ok": False, "reason": "四资源不足",
                        "short": short, "need": costs["resources"],
                        "have": have}
            for k, v in costs["resources"].items():
                if v:
                    state.add_wallet(l1, **{k: -v})
            info = _ticket_info("resource", 0, costs["resources"])
        status["plan"] = p["raw"]
        status["plan_progress"] = {
            "done": 0, "total": len(res["ids"]), "ids": res["ids"],
            "score": p["score"], "onlyuseticket": p["onlyuseticket"]}
        cyc["plan_ids"] = res["ids"]
        cyc["plan_score"] = p["score"]
        cyc["onlyuseticket"] = p["onlyuseticket"]
        cyc["plan_hash"] = h
        # 累计已整单付费的 spot：同一周期内换 plan/回头打旧点也不再逐场扣。
        paid = set()
        for x in cyc.get("plan_paid_spots") or []:
            try:
                paid.add(int(x))
            except (TypeError, ValueError):
                continue
        for x in res["ids"]:
            try:
                paid.add(int(x))
            except (TypeError, ValueError):
                continue
        cyc["plan_paid_spots"] = sorted(paid)
        cyc["plan_charge"] = {"plan_hash": h, "mode": mode,
                              "ticket_info": info,
                              "cost": costs, "time": int(now or 0)}
        l1["daily_status_with_user_info"] = status
        l1["daily_cycle"] = cyc
        return {"ok": True, "replay": False, "plan": p["raw"],
                "ids": res["ids"], "mode": mode, "ticket_info": info,
                "status": status}

    return state.mutate(fn, note="daily: startPlan %r" % str(plan)[:80])


# ================================================================= 掉落
def empty_drop():
    return {"gun": {}, "equip": {}, "component": {}, "v_component": {}}


def drop_candidates(difficulty):
    """5207 → (人形 id 列表, 装甲组件 id 列表)，按 drop_difficulty 过滤。"""
    guns, comps = [], []
    for row in table(5207):
        diffs = _split_ints(str(row.get("drop_difficulty") or "")
                            .replace("|", ","))
        if int(difficulty) not in diffs:
            continue
        try:
            gid = int(row["equip_or_gun_id"])
            ty = int(row["type"])
        except (TypeError, ValueError):
            continue
        if ty == 1:
            guns.append(gid)
        elif ty == 3:
            comps.append(gid)
    return sorted(set(guns)), sorted(set(comps))


def pick_drops(difficulty, seed_parts, owned_guns=(), owned_components=(),
               first_clear=True, prefer_component=False):
    """确定性掉落。

    规则（PLAN_9 §3.4）：
      - 装甲突击（prefer_component）难度 4 → 掉 1 个装甲组件；
      - 首通且 5207 type1 还有未拥有人形 → 掉 1 个人形（gun）；
      - 否则难度 4 → 掉 1 个装甲组件（v_component）；
      - 其它情况不掉落，重复奖励转资源（detail.converted=True，由接口层结算）。
    返回 (mission_drop, detail)；mission_drop 恒含契约的 4 个键。
    """
    guns, comps = drop_candidates(difficulty)
    owned_g = set(int(x) for x in owned_guns or ())
    fresh = [g for g in guns if g not in owned_g]
    drop = empty_drop()
    detail = {"first_clear": bool(first_clear), "gun_id": 0,
              "component_id": 0, "converted": False, "upgraded": False}
    seed = ("drop",) + tuple(seed_parts)

    def _component():
        owned_c = set(int(x) for x in owned_components or ())
        pool = [c for c in comps if c not in owned_c] or comps
        cid = pool[_rand_int(len(pool), *(seed + ("component",)))]
        drop["v_component"][str(cid)] = 1
        detail["component_id"] = cid
        detail["upgraded"] = bool(fresh)
        return drop, detail

    if prefer_component and comps:
        return _component()
    if first_clear and fresh:
        gid = fresh[_rand_int(len(fresh), *seed)]
        drop["gun"][str(gid)] = 1
        detail["gun_id"] = gid
        return drop, detail
    if int(difficulty) >= 4 and comps:
        return _component()
    detail["converted"] = True
    return drop, detail


# ================================================================= 技能串
def parse_fight_environment_skill(s):
    """'id,skill,round,battle,delay;...' → [(5 ints), ...]（坏段跳过）。"""
    out = []
    for entry in str(s or "").split(";"):
        entry = entry.strip()
        if not entry:
            continue
        parts = entry.split(",")
        if len(parts) < 5:
            continue
        try:
            out.append(tuple(int(x) for x in parts[:5]))
        except ValueError:
            continue
    return out


def join_fight_environment_skill(entries):
    return ";".join(",".join(str(int(x)) for x in e) for e in entries)


def option_row(option_id):
    for row in table(5211):
        if int(row["id"]) == int(option_id):
            return row
    return None


def skill_entry_for_option(option_id):
    row = option_row(option_id)
    if not row:
        return None
    return (int(row["id"]), int(row["fight_environment_skill_id"] or 0),
            int(row["round_duration"] if row["round_duration"] is not None
                else -1),
            int(row["battle_duration"] if row["battle_duration"] is not None
                else -1),
            int(row["delay"] if row["delay"] is not None else 0))


def pc_pass9_row(pc_row):
    """PC 5209 10 列 → Android 9 列（契约 §10.2）；非法行抛 ValueError。"""
    if len(pc_row) != 10:
        raise ValueError("PC 5209 行应有 10 列，实际 %d" % len(pc_row))
    return [pc_row[0], pc_row[1], pc_row[3], pc_row[4], pc_row[5],
            pc_row[6], pc_row[7], pc_row[8], pc_row[2]]


# ================================================================= L1 状态
def default_state():
    return {
        "daily_status_with_user_info": {},
        "daily_map_with_user_info": [],
        "daily_map_route_with_user_info": {},
        "daily_point_claimed": {},
        "daily_first_clear": {},
        "daily_cycle": {},
        "daily_exmission_log": [],
        "daily_event_state": {},
    }


_KINDS = {
    "daily_status_with_user_info": dict,
    "daily_map_with_user_info": list,
    "daily_map_route_with_user_info": dict,
    "daily_point_claimed": dict,
    "daily_first_clear": dict,
    "daily_cycle": dict,
    "daily_exmission_log": list,
    "daily_event_state": dict,
}


def read_state(l1=None):
    """从 L1 取灰域状态（类型不对的键回默认值，不改 L1）。"""
    d = l1 if l1 is not None else state.load()
    out = default_state()
    for key, kind in _KINDS.items():
        v = d.get(key)
        if isinstance(v, kind):
            out[key] = v
    return out


def _ensure_keys(l1):
    for key, kind in _KINDS.items():
        if not isinstance(l1.get(key), kind):
            l1[key] = default_state()[key]


def _identity(l1, status):
    u = l1.get("user_info") or {}
    status["id"] = str(status.get("id") or u.get("id") or 0)
    status["user_id"] = str(status.get("user_id") or u.get("id") or 0)
    return status


def _reset_point_item(l1, item_id):
    """换期把上一周期的积分道具清零（PLAN_9 §3.4：重置点数到 0）。"""
    if not item_id:
        return 0
    n = item_count(l1, item_id)
    if n:
        state.add_item(l1, int(item_id), -n)
    return n


def index_payload(l1=None, ok=False):
    """Daily/index、Daily/resetMap、eventOption 共用的响应体。

    ok=True 时附加客户端不读的 "ok"（写路径用它区分成功/失败）；
    GF_DAILY 关闭时直接回降级壳（保证新入口有关闭开关）。
    """
    if not enabled():
        return index_shell()
    d = l1 if l1 is not None else state.load()
    st = read_state(d)
    status = st["daily_status_with_user_info"] or {}
    cyc = st["daily_cycle"] or {}
    item_id = int(status.get("point_item_id") or cyc.get("item_id") or 0)
    out = {
        "daily_status_with_user_info": status,
        "daily_map_with_user_info": st["daily_map_with_user_info"],
        "daily_pt_item": ({str(item_id): item_count(d, item_id)}
                          if item_id else {}),
        "daily_perfect_prize": int(status.get("perfect_prize") or 0),
        "daily_mail_list": [],
    }
    if ok:
        out["ok"] = True
    return out


def index_shell():
    """GF_DAILY 关闭/未建档时的降级壳（键齐、类型对、客户端不抛）。"""
    return {
        "daily_status_with_user_info": {},
        "daily_map_with_user_info": [],
        "daily_pt_item": {},
        "daily_perfect_prize": 0,
        "daily_mail_list": [],
    }


def _needs_init(st, now):
    if not st["daily_cycle"] or not st["daily_status_with_user_info"] \
            or not st["daily_map_with_user_info"]:
        return True
    row = pass_window(now)
    return (cycle_expired(st["daily_cycle"], now)
            or cycle_stale(st["daily_cycle"], row))


def _install_run(l1, cycle, difficulty, status=None):
    """按 cycle 生成 spot 数组 + status（保留身份/ex_ticket/点数）。"""
    spots = generate_spots(cycle["map_id"], difficulty, cycle["cycle_id"])
    old = status or {}
    new = build_status(cycle["map_id"], difficulty, cycle["cycle_id"],
                       spots, cycle=cycle,
                       state_type=int(old.get("state_type") or 1),
                       ex_ticket=old.get("ex_ticket"))
    new["id"] = old.get("id") or 0
    new["user_id"] = old.get("user_id") or 0
    new["point_item_id"] = int(cycle.get("item_id")
                               or new.get("point_item_id") or 0)
    _identity(l1, new)
    l1["daily_map_with_user_info"] = spots
    l1["daily_status_with_user_info"] = new
    l1["daily_cycle"] = cycle
    return new


def _start_spot_needs_finish(st):
    """现有 run 的起始点是否还没标成已探索（旧数据迁移用，只读）。

    2026-10-28 之前生成的 run 把起始点也写成 spot_num=0，客户端因此把
    整张图的「确认出击」都判成「不可探索的区域」。这里只读判断，写盘在
    ensure_state 的 mutate 里做一次。
    """
    spots = st.get("daily_map_with_user_info") or []
    sid = start_spot(spots)
    if not sid:
        return False
    for s in spots:
        if int(s.get("spot_id") or 0) == int(sid):
            try:
                return int(s.get("spot_num") or 0) <= 0
            except (TypeError, ValueError):
                return True
    return False


def ensure_state(now=None):
    """确保灰域状态存在/未过期；需要时才 mutate（读路径不写盘）。"""
    if not enabled():
        return index_shell()
    now = int(now if now is not None else state.now())
    st = read_state()
    if not _needs_init(st, now):
        if _start_spot_needs_finish(st):
            # 旧 run 迁移：把起始点标成已探索（spot_num>0 → haveFinish=1）。
            # 只改 spot_num；completed_spots/total_complete_num 不动，
            # 首通/掉落/结算判据仍只看 completed_spots。
            def mark_start(l1):
                spots = l1.get("daily_map_with_user_info") or []
                sid = start_spot(spots)
                for s in spots:
                    if int(s.get("spot_id") or 0) == int(sid):
                        try:
                            if int(s.get("spot_num") or 0) <= 0:
                                s["spot_num"] = 1
                        except (TypeError, ValueError):
                            s["spot_num"] = 1
                        break
                return index_payload(l1, ok=True)

            res = state.mutate(mark_start, note="daily: 起始点标记已探索")
            if res is not None:
                return res
        return index_payload(ok=True)
    row = pass_window(now)
    if row is None:
        # 5209 还没重建（daily_pass.json 缺失/空表）：只回降级壳，
        # 不建 item_id=0 的坏 cycle（契约 §13.6）。
        return index_shell()

    def fn(l1):
        _ensure_keys(l1)
        st = read_state(l1)
        cyc = st["daily_cycle"]
        had_cycle = bool(cyc)
        difficulty = int(cyc.get("difficulty") or 1)
        rotate = (not cyc) or cycle_expired(cyc, now) \
            or cycle_stale(cyc, row)
        if rotate:
            cyc = build_cycle(difficulty,
                              int(cyc.get("cycle_id") or 0) + 1, row, now,
                              avoid_map=cyc.get("map_id"))
            l1["daily_event_state"] = {}
        # 换期必须重建 spot/status（地图/任务/进度都换新），不能只改 cycle。
        if rotate or not st["daily_map_with_user_info"] \
                or not st["daily_status_with_user_info"]:
            _install_run(l1, cyc, difficulty)
            if rotate and had_cycle:
                _reset_point_item(l1, cyc.get("item_id"))
        else:
            l1["daily_cycle"] = cyc
        return index_payload(l1, ok=True)

    return state.mutate(fn, note="daily: ensure state")


def reset_map(difficulty=None, now=None):
    """Daily/resetMap：重建本难度 run（保留 cycle 与已用 ex_ticket）。"""
    if not enabled():
        return _disabled()
    now = int(now if now is not None else state.now())
    if pass_window(now) is None:
        return index_shell()

    def fn(l1):
        _ensure_keys(l1)
        st = read_state(l1)
        old_status = st["daily_status_with_user_info"] or {}
        old_cycle = st["daily_cycle"] or {}
        had_cycle = bool(old_cycle)
        row = pass_window(now)
        diff = int(difficulty or old_cycle.get("difficulty") or 1)
        rotated = False
        if (not old_cycle) or cycle_expired(old_cycle, now) \
                or cycle_stale(old_cycle, row):
            cyc = build_cycle(diff, int(old_cycle.get("cycle_id") or 0) + 1,
                              row, now, avoid_map=old_cycle.get("map_id"))
            rotated = True
        else:
            cyc = dict(old_cycle)
            cyc["difficulty"] = diff
            cyc["map_id"] = select_map_id(diff, cyc["cycle_id"])
            if row:
                cyc["item_id"] = pass_item(row)
                cyc["pass_row_id"] = int(row["id"])
                cyc["rotate_end_time"] = pass_end_ts(row)
            cyc["battles"] = {}
            cyc["tickets"] = {}
            cyc.pop("plan_hash", None)
            cyc.pop("plan_charge", None)
            cyc["plan_ids"] = []
            cyc["plan_score"] = 0
            cyc["plan_paid_spots"] = []
        cyc["difficulty"] = diff
        # resetMap = 新的一局：昼夜状态回到**昼**（state_type=1），但保留本周期
        # 已用的 ex_ticket（装甲突击次数不因重置清零）。旧实现把 old_status 整份
        # 传给 _install_run，重置后仍是夜间状态，客户端只显示夜战图/夜战任务；
        # 2026-10-29 实机（round2_i8.2_46）：手工把 state_type 改 1 才回到昼间地图。
        keep = {"state_type": 1,
                "ex_ticket": (old_status or {}).get("ex_ticket")}
        _install_run(l1, cyc, diff, status=keep)
        if rotated and had_cycle:
            _reset_point_item(l1, cyc.get("item_id"))
        l1["daily_event_state"] = {}
        if had_cycle and diff in (1, 2, 3, 4):
            from handlers_impl.quest import _career_tick
            _career_tick(l1, ("map_refresh",), 1)
        return index_payload(l1, ok=True)

    return state.mutate(fn, note="daily: resetMap difficulty=%s" % difficulty)


def set_route_check(map_id, is_check, now=None):
    """test/mapRouteSetCheck：保存 map 的路线检查状态。"""
    if not enabled():
        return _disabled()
    map_id = int(map_id)

    def fn(l1):
        routes = l1.setdefault("daily_map_route_with_user_info", {})
        ent = routes.setdefault(str(map_id), {})
        off = official_route(map_id)
        if not ent.get("route"):
            ent["route"] = _route_join(off)
        if not ent.get("route2"):
            ent["route2"] = _route_join(build_alt_route(map_id, off))
        ent["map_id"] = map_id
        ent["is_check"] = 1 if int(is_check or 0) else 0
        return {"ok": True, "map_id": map_id, "is_check": ent["is_check"]}

    return state.mutate(fn, note="daily: route check map=%d" % map_id)


def save_plan(plan, now=None):
    """Daily/startPlan：解析+校验 plan 并写入 status。"""
    if not enabled():
        return _disabled()

    def fn(l1):
        st = read_state(l1)
        status = st["daily_status_with_user_info"]
        cyc = st["daily_cycle"]
        if not status or not cyc:
            return {"ok": False, "reason": "daily 状态未建档"}
        res = validate_plan(cyc.get("map_id") or status.get("map_id"), plan,
                            spots=st["daily_map_with_user_info"],
                            current_spot=status.get("spot_id") or 0)
        if not res["ok"]:
            return res
        p = res["plan"]
        status["plan"] = p["raw"]
        status["plan_progress"] = {
            "done": 0, "total": len(res["ids"]), "ids": res["ids"],
            "score": p["score"], "onlyuseticket": p["onlyuseticket"]}
        cyc["plan_ids"] = res["ids"]
        cyc["plan_score"] = p["score"]
        cyc["onlyuseticket"] = p["onlyuseticket"]
        l1["daily_status_with_user_info"] = status
        l1["daily_cycle"] = cyc
        return {"ok": True, "plan": p["raw"], "ids": res["ids"],
                "status": status}

    return state.mutate(fn, note="daily: startPlan")


def _mark_spot_done(status, spot):
    done = status.setdefault("completed_spots", [])
    sid = int(spot["spot_id"])
    if sid in done:
        return False
    done.append(sid)
    try:
        status["total_complete_num"] = int(
            status.get("total_complete_num") or 0) + 1
    except (TypeError, ValueError):
        status["total_complete_num"] = 1
    status["prev_spot_id"] = status.get("spot_id") or 0
    status["spot_id"] = sid
    spot["spot_num"] = len(done)
    # total_boss_num 是整图 boss 点总数（见 build_status 注释），不随击杀递增；
    # 已击杀 boss 数看 completed_spots 里 sub_type=2 的点位。
    if int(spot.get("spot_type") or 0) == 7:
        try:
            status["total_ex_num"] = int(
                status.get("total_ex_num") or 0) + 1
        except (TypeError, ValueError):
            status["total_ex_num"] = 1
    return True


def apply_event_option(spot_id, option_id, now=None):
    """Daily/eventOption：写事件 buff，标记事件点完成，回局部状态。"""
    if not enabled():
        return _disabled()
    now = int(now if now is not None else state.now())

    def fn(l1):
        st = read_state(l1)
        status = st["daily_status_with_user_info"]
        cyc = st["daily_cycle"]
        if not status:
            return {"ok": False, "reason": "daily 状态未建档"}
        by_id = {int(s["spot_id"]): s
                 for s in st["daily_map_with_user_info"]}
        spot = by_id.get(int(spot_id))
        if not spot:
            return {"ok": False, "reason": "spot 不在当前地图"}
        if int(spot.get("spot_type") or 0) != 4:
            return {"ok": False, "reason": "不是事件点"}
        opts = _split_ints(spot.get("event_options"))
        if int(option_id) not in opts:
            return {"ok": False, "reason": "选项不在该事件池"}
        entry = skill_entry_for_option(option_id)
        if not entry:
            return {"ok": False, "reason": "5211 无该选项"}
        entries = [e for e in parse_fight_environment_skill(
            status.get("fight_environment_skill")) if e[0] != entry[0]]
        entries.append(entry)
        status["fight_environment_skill"] = join_fight_environment_skill(
            entries)
        status["skill_incr_id"] = entry[0]
        if _mark_spot_done(status, spot) and int(status.get("difficulty") or 0) == 4:
            from handlers_impl.quest import _career_tick
            _career_tick(l1, ("vehicle_daily_game",), 1)
        l1["daily_event_state"] = {
            "spot_id": int(spot_id),
            "option_id": int(option_id),
            "event_id": int(spot.get("event") or 0),
            "cycle": int(cyc.get("cycle_id") or 0),
            "fight_environment_skill": status["fight_environment_skill"],
            "updated_at": now,
        }
        l1["daily_status_with_user_info"] = status
        return index_payload(l1, ok=True)

    return state.mutate(fn, note="daily: eventOption spot=%s option=%s"
                        % (spot_id, option_id))


def _owned_guns(l1):
    out = set()
    for row in l1.get("gun_with_user_info") or []:
        try:
            out.add(int(row.get("gun_id")))
        except (TypeError, ValueError):
            continue
    return out


def _owned_components(l1):
    out = set()
    comp = l1.get("vehicle_component_with_user_info") or {}
    if isinstance(comp, dict):
        for k in comp:
            try:
                out.add(int(k))
            except (TypeError, ValueError):
                pass
    for x in l1.get("vehicle_component_collect_info") or []:
        try:
            out.add(int(x))
        except (TypeError, ValueError):
            pass
    return out


def state_change_round():
    """昼夜切换回合数：game_config.daily_state_change_round（本档 = 3）。"""
    try:
        return max(1, int(config_value("daily_state_change_round", 3) or 3))
    except (TypeError, ValueError):
        return 3


def apply_battle_result(win, spot_id, mission_id, now=None, grant_prize=None,
                        grant_gun=None, grant_component=None, turn=None):
    """Mission/battleFinish 灰域分支的数据结算。

    - 胜：加积分道具、跨档奖励、首通判定 + 掉落、进度/spot_num、
      完成/完美点数；
    - 负/中止：不写任何状态，返回 ok=False（可重试）；
    - 幂等键 (cycle,map_id,spot_id,mission_id)，重放返回同一结果；
    - **一个 spot 只结算一次**：同一 spot 的昼夜两条 mission 不能各结算
      一次（评审 8.3.2）；另一个 mission 直接回 ok=False，不加减任何账。
    - turn（战斗回合数，可选）：达到 game_config.daily_state_change_round
      （=3）时把 status.state_type 昼夜翻转一次（每个 spot 最多触发一次）。

    可选回调（都在同一 state.mutate 内执行，保证发奖与记账原子）：
      grant_prize(l1, prize_id)         → 5079 首轮/普通轮奖励
      grant_gun(l1, gun_id) -> inst_id  → 首通人形入账
      grant_component(l1, cid) -> inst  → 难度 4 装甲组件入账
    未传回调时只返回 mission_drop / point_prizes，由调用方自行发放。
    """
    if not enabled():
        return _disabled()
    if not win:
        return {"ok": False, "win": False, "reason": "未胜利，不结算"}
    now = int(now if now is not None else state.now())

    def fn(l1):
        st = read_state(l1)
        status = st["daily_status_with_user_info"]
        cyc = st["daily_cycle"]
        if not status or not cyc:
            return {"ok": False, "reason": "daily 状态未建档"}
        by_id = {int(s["spot_id"]): s
                 for s in st["daily_map_with_user_info"]}
        spot = by_id.get(int(spot_id))
        if not spot:
            return {"ok": False, "reason": "spot 不在当前地图"}
        mtype = int(spot.get("spot_type") or 0)
        allowed = ([int(spot.get("ex_mission_id") or 0)] if mtype == 7
                   else [int(spot.get("day_mission_id") or 0),
                         int(spot.get("night_mission_id") or 0)])
        if mission_id and int(mission_id) not in allowed:
            return {"ok": False, "reason": "mission 不属于该 spot"}
        key = "%d:%d:%d:%d" % (int(cyc.get("cycle_id") or 0),
                               int(cyc.get("map_id") or 0), int(spot_id),
                               int(mission_id or 0))
        battles = cyc.setdefault("battles", {})
        if key in battles:
            replay = dict(battles[key])
            replay["ok"] = True
            replay["replay"] = True
            return replay
        done = set(int(x) for x in status.get("completed_spots") or [])
        if int(spot_id) in done:
            # 同 spot 的另一条昼夜 mission：不能重复拿点数/掉落/首通。
            return {"ok": False, "win": True,
                    "reason": "spot 已完成，忽略重复结算",
                    "spot_id": int(spot_id),
                    "mission_id": int(mission_id or 0)}

        diff = int(status.get("difficulty") or cyc.get("difficulty") or 1)
        # 积分道具以本周期 5209.item 为准（换期会换点物品）；5016.mission_item
        # 只作为回退。
        item_id = int(cyc.get("item_id")
                      or spot.get("pt_item_id")
                      or status.get("point_item_id") or 0)
        fallback = int(spot.get("daily_pt") or 0)
        pt, _iid = mission_pt(mission_id, fallback) if mission_id else \
            (fallback, 0)
        if mtype == 7:
            pt = 0                      # 装甲突击不掉普通点数
        # 首通 + 掉落（在加积分前判定，和是否有积分无关）
        fc_key = "%d:%d" % (int(cyc.get("map_id") or 0), int(spot_id))
        first_clear = st["daily_first_clear"].get(fc_key) != \
            int(cyc.get("cycle_id") or 0)
        drop, detail = pick_drops(diff, (cyc.get("cycle_id"),
                                         cyc.get("map_id"), spot_id,
                                         mission_id or 0),
                                  _owned_guns(l1), _owned_components(l1),
                                  first_clear=first_clear,
                                  prefer_component=(mtype == 7))
        # 首通人形 / 难度 4 组件：回调里入账（同一 mutate 内，原子）
        if detail.get("gun_id") and grant_gun:
            detail["gun_with_user_id"] = grant_gun(l1, detail["gun_id"])
        if detail.get("component_id") and grant_component:
            detail["component_with_user_id"] = grant_component(
                l1, detail["component_id"])
        st["daily_first_clear"][fc_key] = int(cyc.get("cycle_id") or 0)
        l1["daily_first_clear"] = st["daily_first_clear"]

        # 积分 + 完成/完美 bonus
        before = item_count(l1, item_id) if item_id else 0
        bonus = 0
        claimed = st["daily_point_claimed"].setdefault(
            str(cyc.get("cycle_id") or 0), {})
        newly = _mark_spot_done(status, spot)
        if newly and int(spot.get("sub_type") or 0) == 2:
            cyc["boss_kills"] = int(cyc.get("boss_kills") or 0) + 1
        if newly:
            from handlers_impl.quest import _career_tick
            boss = int(spot.get("sub_type") or 0) == 2
            if boss:
                _career_tick(l1, ("daily_game_boss_win",), 1)
            if diff == 4:
                _career_tick(l1, ("vehicle_daily_game",), 1)
                if boss:
                    _career_tick(l1, ("vehicle_daily_game_boss",), 1)
        # 昼夜切换：本场战斗打到 daily_state_change_round(3) 回合及以上时，
        # 把当前 state_type 翻转一次（每个 spot 最多触发一次；客户端
        # SwitchDayNight 是本地 UI，服务端以该回合数为准）。
        if newly and turn is not None:
            try:
                turns = int(turn)
            except (TypeError, ValueError):
                turns = 0
            if turns >= state_change_round():
                switched = status.get("state_switch_spots")
                if not isinstance(switched, list):
                    switched = []
                if int(spot_id) not in [int(x) for x in switched
                                        if str(x).lstrip("-").isdigit()]:
                    status["state_type"] = (
                        2 if int(status.get("state_type") or 1) == 1 else 1)
                    switched.append(int(spot_id))
                    status["state_switch_spots"] = switched
                    status["state_changed_at"] = int(now)
        req = required_spots(st["daily_map_with_user_info"])
        done = set(int(x) for x in status.get("completed_spots") or [])
        req_done = all(int(s["spot_id"]) in done for s in req) if req else False
        boss_done = all(int(s["spot_id"]) in done
                        for s in boss_spots(st["daily_map_with_user_info"]))
        finish_tbl = config_map("daily_finish_prize")
        perfect_tbl = config_map("daily_perfect_prize")
        finish_amt = int(finish_tbl.get(diff, 0) or 0)
        perfect_amt = int(perfect_tbl.get(diff, 0) or 0)
        if boss_done and "finish" not in claimed and finish_amt:
            claimed["finish"] = [finish_amt]
            bonus += finish_amt
            status["finish_prize"] = finish_amt
        if req_done and "perfect" not in claimed and perfect_amt:
            claimed["perfect"] = [perfect_amt]
            bonus += perfect_amt
            status["perfect_prize"] = perfect_amt
            if item_id:
                from handlers_impl.quest import _career_tick
                _career_tick(l1, ("daily_game_reward",), 1)
        # daily_progress = "6:8317"：本周期累计击破 6 个 boss 后发 5079 奖包
        # （客户端无消费点，纯服务端策略；按 cycle 幂等）。
        prog_need, prog_prize = progress_config()
        prog_grant = 0
        if prog_need and "progress" not in claimed \
                and int(cyc.get("boss_kills") or 0) >= prog_need and prog_prize:
            claimed["progress"] = [prog_prize]
            prog_grant = prog_prize
            status["progress_prize"] = prog_prize
        if item_id:
            state.add_item(l1, item_id, int(pt) + int(bonus))
        after = before + int(pt) + int(bonus)
        pt_list, gift, gift2 = pass_prize_lists(pass_window(now))
        prizes = point_prizes(before, after, pt_list, gift, gift2)
        fresh_prizes = []
        for p in prizes:
            rkey = str(p["round"])
            got = claimed.setdefault(rkey, [])
            if p["abs"] in got:
                continue
            got.append(p["abs"])
            fresh_prizes.append(p)
        # 首轮 gift / 普通轮 gift2（5079 prize id）在同一 mutate 内发放
        if grant_prize:
            for p in fresh_prizes:
                grant_prize(l1, int(p["prize_id"]))
            if prog_grant:
                grant_prize(l1, int(prog_grant))
        status["round"] = point_round(after, max_point(pt_list))
        l1["daily_point_claimed"] = st["daily_point_claimed"]

        # 装甲突击记录
        if mtype == 7:
            log = st["daily_exmission_log"]
            rec = None
            for r in log:
                if int(r.get("mission_id") or 0) == int(mission_id or 0) \
                        and int(r.get("cycle") or 0) == \
                        int(cyc.get("cycle_id") or 0):
                    rec = r
                    break
            if rec is None:
                rec = {"mission_id": int(mission_id or 0),
                       "cycle": int(cyc.get("cycle_id") or 0),
                       "clear_time": now, "simu_count": 0,
                       "drop": drop}
                log.append(rec)
            rec["clear_time"] = now
            rec["drop"] = drop
            l1["daily_exmission_log"] = log
        l1["daily_status_with_user_info"] = status
        l1["daily_cycle"] = cyc

        result = {
            "ok": True, "replay": False, "win": True,
            "spot_id": int(spot_id), "mission_id": int(mission_id or 0),
            "pt_added": int(pt) + int(bonus), "pt_before": before,
            "pt_total": after, "bonus": int(bonus),
            "first_clear": bool(first_clear), "drop": drop,
            "drop_detail": detail, "point_prizes": fresh_prizes,
            "perfect_prize": int(status.get("perfect_prize") or 0),
            "finish_prize": int(status.get("finish_prize") or 0),
            "progress_prize": int(status.get("progress_prize") or 0),
            "ex_ticket": int(status.get("ex_ticket") or 0),
        }
        battles[key] = {k: v for k, v in result.items() if k != "status"}
        return result

    return state.mutate(fn, note="daily: battleFinish spot=%s mission=%s"
                        % (spot_id, mission_id))


def get_exmission_log(mission_id):
    """Daily/getExmissionLog：该 560xxx 的通关记录（客户端不解析键）。"""
    out = []
    if not enabled():
        return {"mission_id": int(mission_id or 0), "log": out}
    for rec in read_state()["daily_exmission_log"]:
        if int(rec.get("mission_id") or 0) == int(mission_id or 0):
            out.append(rec)
    return {"mission_id": int(mission_id or 0), "log": out}


def simu(mission_id, now=None):
    """Mission/simu：校验已通关 + ex_ticket>0，扣 1，回上次掉落。"""
    if not enabled():
        return _disabled()
    now = int(now if now is not None else state.now())

    def fn(l1):
        st = read_state(l1)
        status = st["daily_status_with_user_info"]
        if not status:
            return {"ok": False, "reason": "daily 状态未建档"}
        cyc = st["daily_cycle"]
        cyc_id = int(cyc.get("cycle_id") or 0)
        rec = None
        for r in st["daily_exmission_log"]:
            if int(r.get("mission_id") or 0) == int(mission_id or 0) \
                    and int(r.get("cycle") or 0) == cyc_id:
                rec = r
                break
        if rec is None:
            return {"ok": False, "reason": "该 mission 本周期未通关"}
        # 同 mission 2 秒内重复请求视为网络重放：不再扣票（契约 §6 幂等）
        simu_map = cyc.setdefault("simu", {})
        mkey = str(int(mission_id or 0))
        prev = simu_map.get(mkey)
        if prev and int(now) - int(prev.get("time") or 0) <= 2:
            return {"ok": True, "replay": True,
                    "mission_id": int(mission_id or 0),
                    "ex_ticket": int(status.get("ex_ticket") or 0),
                    "drop": prev.get("drop") or empty_drop()}
        ticket = int(status.get("ex_ticket") or 0)
        if ticket <= 0:
            return {"ok": False, "reason": "ex_ticket 不足"}
        status["ex_ticket"] = ticket - 1
        rec["simu_count"] = int(rec.get("simu_count") or 0) + 1
        rec["last_simu_time"] = now
        drop = rec.get("drop") or empty_drop()
        simu_map[mkey] = {"time": now, "drop": drop}
        l1["daily_status_with_user_info"] = status
        l1["daily_cycle"] = cyc
        return {"ok": True, "replay": False,
                "mission_id": int(mission_id or 0),
                "ex_ticket": status["ex_ticket"], "drop": drop}

    return state.mutate(fn, note="daily: simu mission=%s" % mission_id)


# ================================================================= 小工具
# （确定性取样见文件顶部 _digest/_rand_int/_order）
