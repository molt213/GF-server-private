"""handlers.py 公共层原文搬运（源：server/handlers.py 头部常量/注册缓存/压缩包内静态表/邮件/包裹/共用转换与账本；BASE 因本文件深一层目录而多包一层 dirname）。"""
import json
import os
import re
import struct
import sys
import threading
import zipfile
from decimal import Decimal, InvalidOperation
from pathlib import Path

import state
from state import repair_missing_item_ids, battlepass_points, _normalize_item_id

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STC_DIR = os.path.join(BASE, "data", "stc")
# PR5 的 _boss_index 等只读 STC ZIP 路径；_stc_zip_rows 已改用
# event_control.open_stc_zip（当前代 STC 包），此常量保留给直接读包的调用方。
STC_PACKAGE_FILE = os.path.join(BASE, "data", "cdn", "stc_package.zip")
L1_FILE = state._runtime_path(os.path.join(BASE, "content", "player", "l1.json"))
PRODUCTS_FILE = os.path.join(BASE, "content", "player", "products.json")
MAIL_FILE = state._runtime_path(os.path.join(BASE, "content", "player", "mail.json"))
# 商城「上限扩充」货架（静态表，实抓自官方响应；客户端 InitConstructionGoodsData
# 会按 max_limit 逐项索引这张表，空表直接 IndexOutOfRange → 商店整屏不建）
MAX_COST_FILE = os.path.join(BASE, "content", "mall", "max_cost_list.json")
# 诊断回放文件（存在即回放官方实抓响应，见 mall_static_tables）
MALL_SAMPLE_FILE = state._runtime_path(os.path.join(BASE, "data", "_mall_sample_response.json"))
# 诊断开关：存在则不做「活动页代币价 → 钻石价」转换（见 _gem_convert）
MALL_KEEP_TOKEN_FILE = state._runtime_path(os.path.join(BASE, "data", "_mall_keep_token"))
# 诊断开关：按 classification 分臂的换算策略（见 _mall_ab_policy）
MALL_AB_FILE = state._runtime_path(os.path.join(BASE, "data", "_mall_ab.json"))
# 活动页钻石化后的落点：礼包 → 特惠礼包（见 _gem_convert）
MALL_GEM_TARGET_CLS = "3001"
# 奖池表（商城商品 prize_id → 奖励，见 prize_rows）
PRIZE_FILE = os.path.join(STC_DIR, "prize_info.json")
# 前线协议赛季配置（表 5187 抽出：发奖地图/皮肤/时间，见 battlepass_rewards）
BP_REWARD_FILE = os.path.join(STC_DIR, "battlepass_reward.json")
# 前线协议钻石解锁价（热加载；缺 boxes 时的兼容回退道具 = 140085，见
# battlepass_get_bonus / _bp_unlock_boxes：实际每期解锁道具取 5187.boxes）
BP_PRICE_FILE = os.path.join(BASE, "content", "battlepass.json")
BP_UNLOCK_ITEM = 140085
# 前线协议点数道具（5000 表 10606）：**唯一真源** = item_with_user_info 数量，
# battlepass_pt_item["10606"] 只是落盘兼容镜像（见 sync_battlepass_pt_item）。
BP_PT_ITEM = state.BP_PT_ITEM

HANDLERS = {}

_lock = threading.Lock()
_cache = {}  # tag -> (mtime, obj)


def handler(name):
    def deco(fn):
        if name.startswith("Mission/"):
            from . import rogue_card
            fn = rogue_card.guard(name, fn)
        HANDLERS[name] = fn
        return fn
    return deco


def dispatch(key, uid, req):
    """按 "Ctl/Act" 找 handler；未知端点返回 None。"""
    with state.account_write():
        return _dispatch_admitted(key, uid, req)


def _dispatch_admitted(key, uid, req):
    fn = HANDLERS.get(key)
    if fn and key.startswith("Mission/"):
        from .battle_settle import _complete_reinforcement, _recover_defeat, _reinforce_save_error

        with state._lock:
            if key != 'Mission/battleFinish':
                _recover_defeat()
            # 不让下一次移动、结算或开局消费一笔尚未完成 L1 补给的增援。
            # reinforceTeam 本身也支持直接调用，故由该 handler 自己处理恢复。
            if key != "Mission/reinforceTeam":
                try:
                    _complete_reinforcement()
                except (OSError, ValueError, TypeError) as exc:
                    return _reinforce_save_error(exc)
            return fn(uid, req)
    if key in {"Gun/teamGun", "Gun/teamGuns", "Gun/exchangeTeam", "Gun/applyShareTeam",
               "Gun/presetToTeam", "Equip/gunEquip", "Gun/combineGun", "Commander/changeGender"}:
        # 编队等接口成功回 []，成就系统的 dict 后置钩子不处理。锁内保留短暂的达成态。
        from .quest import _career_snapshot
        with state._lock:
            gender = state.ui(state.load()).get("gender") if key == "Commander/changeGender" else None
            result = fn(uid, req)
            if result == []:
                event = None
                if key == "Gun/combineGun":
                    event = "combine_gun"
                elif (key == "Commander/changeGender" and str(gender) in ("0", "1")
                      and str(state.ui(state.load()).get("gender")) != str(gender)):
                    event = "change_gender"
                _career_snapshot(event)
            return result
    return fn(uid, req) if fn else None


def _reset_player_cache():
    with _lock:
        _cache.pop("l1", None)
        _cache.pop("mails", None)


def l1():
    """玩家数据（mtime 热加载）。"""
    with _lock:
        mtime = os.path.getmtime(L1_FILE)
        rec = _cache.get("l1")
        if not rec or rec[0] != mtime:
            with open(L1_FILE, encoding="utf-8") as f:
                _cache["l1"] = (mtime, json.load(f))
        return _cache["l1"][1]


def stc(name):
    """静态表 data/stc/<name>.json（mtime 热加载）。

    name 只允许小写下划线（全部由代码写死，不来自请求），再拼目录内路径。
    """
    if not re.match(r"^[a-z0-9_]+$", name):
        raise ValueError("bad stc name: %r" % name)
    path = os.path.join(STC_DIR, name + ".json")
    with _lock:
        mtime = os.path.getmtime(path)
        rec = _cache.get("stc:" + name)
        if not rec or rec[0] != mtime:
            with open(path, encoding="utf-8") as f:
                _cache["stc:" + name] = (mtime, json.load(f))
        return _cache["stc:" + name][1]


# ---------------------------------------------------------------- 压缩包内静态表
# 少数表只在有效 STC ZIP 里，没有落成 data/stc/<name>.json。
# 这里只读解析（.stc 容器格式与 tools/stc_table_extract.py 相同），按代缓存；
# 解析失败回 []，调用方自行回退旧逻辑。
_STC_ZIP_COLUMNS = {
    # 5068 Cmd.StcRecommended_formula（19 列，列名由类字段序确认）
    "5068": ("id", "develop_type", "type", "name", "en_name", "content",
             "background", "mp", "ammo", "mre", "part", "type_rarity",
             "preview", "is_produce", "produce_mp", "produce_ammo",
             "produce_mre", "produce_part", "produce_preview"),
    # 5114 Cmd.StcOrganization_bounty（部门悬赏，128 行 / 5 个 int 列）
    #   列序 = typed_inventory.v2.tsv:81476 的字段声明序；quantity = 发放份数
    #   （不是等级经验），organization_level = 该档需要的部门等级。
    "5114": ("id", "org_id", "reward", "quantity", "organization_level"),
    # 5167 Cmd.StcCareer_quest（生涯任务行，16 列）
    #   列名 = typed_inventory.v2.tsv 里 Cmd.StcCareer_quest 的声明序，
    #   与 .stc 头列型串 issssiisssiiissi 逐列一致。
    "5167": ("id", "type", "unlock_lv", "unlock_ids", "unlock_label",
             "count", "prize_id", "title", "content", "unlock_course",
             "new_type", "grade_id", "sort", "condition", "new_unlock_ids",
             "goto_page_id"),
    # 5168 Cmd.StcCareer_quest_group（分组标题，iiissi）
    "5168": ("id", "type", "sub_type", "title", "sub_title",
             "function_control_id"),
    # 5169 Cmd.StcCareer_quest_grade（档位，iiiss）
    #   注意：ask 里写的 parent_id/sort 是 Cmd.StcMall_classification 的同形
    #   列名；本表在 metadata 里的字段名是 group/grade（位序完全相同：
    #   第 2 列 = 分组 2..12，第 3 列 = 档位 11..61）。
    "5169": ("id", "group", "grade", "name", "description"),
    # 5188 Cmd.StcDaily（21 行，19 列）/ 5189 Cmd.StcWeekly（11 行，18 列）：
    #   identity 就是每日/每周任务 id，Index/Quest 的列表字段用它填真实 id。
    "5188": ("identity", "mission_type", "type", "count", "user_exp", "mp",
             "ammo", "mre", "part", "core", "gem", "gun_id", "item_ids",
             "title", "content", "function_control_id", "prize_id",
             "exchange_prize_id", "goto_page_id"),
    "5189": ("identity", "type", "count", "user_exp", "mp", "ammo", "mre",
             "part", "core", "gem", "gun_id", "item_ids", "title", "content",
             "function_control_id", "prize_id", "exchange_prize_id",
             "goto_page_id"),
    # 5204 Cmd.StcReturnEvent（回归活动页配置，5 行）：
    #   page_id 1=签到 / 2=任务 / 3=基金 / 4=占位 / 5=邀请码。
    #   page1.return_task 形如 "1,30,30004;…"（天,活跃度,奖励id）；
    #   page2.return_task 形如 "1:1,2,3;…"（天:任务id列表），prize_id 是
    #   "活跃度,奖励id" 档位表；page3 同形；page5.prize_id 是单个奖励 id。
    #   列名 = typed_inventory 里 Cmd.StcReturnEvent 的字段声明序。
    "5204": ("id", "page_id", "continuous_time", "return_task", "prize_id",
             "prize_id_extra"),
    # 5205 Cmd.StcReturnTask（21 个回归任务定义）：
    #   count=完成需要的次数，prize_id=完成奖励（30011-30031），
    #   activity_bonus=完成时增加的活跃度（20/30）。
    "5205": ("id", "type", "count", "title", "describe",
             "function_control_id", "prize_id", "activity_bonus",
             "goto_page_id"),
}
_STC_TYPE_CHAR = {0x05: "i", 0x08: "i", 0x0B: "s", 0x09: "f", 0x01: "b"}


def _parse_stc_blob(blob):
    """解析 .stc 容器 → [[列值, ...], ...]（与 tools/stc_table_extract.py 同格式）。

    头：[u16 表号][u32 payload][u32 行数][u8 列数][列类型×N]
        [行块目录 (u32 首行ID, u32 块偏移)×M][行数据]。
    列型 05/08=int32（5040、5041 的 08 为 int64）、09=float32、01=bool、0B=字符串（[enc u8][len u16][utf8]）。
    坏数据一律回 []，不抛。
    """
    try:
        if len(blob) < 12:
            return []
        _tid, _payload, _nrows, ncols = struct.unpack_from("<HIIB", blob, 0)
        wide = _tid in (5040, 5041)
        if wide and _payload != len(blob) - 6:
            return []
        types = list(blob[11:11 + ncols])
        p = 11 + ncols
        if p + 8 > len(blob):
            return []
        _first_rowid, first_off = struct.unpack_from("<II", blob, p)
        ndir = max(0, (first_off - p) // 8)
        if wide and (first_off > len(blob) or first_off != p + ndir * 8 or not ndir):
            return []

        def read_val(t, off):
            if t == 0x0B:
                ln = struct.unpack_from("<H", blob, off + 1)[0]
                return (blob[off + 3:off + 3 + ln].decode("utf-8", "replace"),
                        off + 3 + ln)
            if t == 0x01:
                return bool(blob[off]), off + 1
            if t == 0x08 and wide:
                return struct.unpack_from("<q", blob, off)[0], off + 8
            if t in (0x05, 0x08):
                return struct.unpack_from("<i", blob, off)[0], off + 4
            if t == 0x09:
                return struct.unpack_from("<f", blob, off)[0], off + 4
            raise ValueError("unknown col type %02X" % t)

        rows = []
        for blk in range(ndir):
            _rid, off = struct.unpack_from("<II", blob, p + blk * 8)
            if blk + 1 < ndir:
                end = struct.unpack_from("<I", blob, p + (blk + 1) * 8 + 4)[0]
            else:
                end = len(blob)
            if wide and not first_off <= off < end <= len(blob):
                return []
            o = off
            if o < 0 or o > len(blob):
                continue
            first = len(rows)
            while o < end:
                vals = []
                for t in types:
                    v, o = read_val(t, o)
                    vals.append(v)
                rows.append(vals)
            if wide and (o != end or not rows[first] or rows[first][0] != _rid):
                return []
        if wide and len(rows) != _nrows:
            return []
        return rows
    except (IndexError, struct.error, ValueError):
        return []


def _stc_zip_rows(table_id):
    """读取当前代的 <table_id>.stc；配置、网关与业务表使用同一包。"""
    from event_control import open_stc_zip
    name = str(int(table_id))
    key = "stczip:" + name
    try:
        with open_stc_zip() as (version, stream, info), _lock:
            stamp = version, info.st_ino, info.st_mtime_ns
            rec = _cache.get(key)
            if rec and rec[0] == stamp:
                return rec[1]
            rows = []
            with zipfile.ZipFile(stream) as zf:
                for entry in zf.namelist():
                    if entry.rsplit("/", 1)[-1] == name + ".stc":
                        rows = _parse_stc_blob(zf.read(entry))
                        break
            cols = _STC_ZIP_COLUMNS.get(name)
            if cols and rows:
                rows = [dict(zip(cols, r)) for r in rows]
            _cache[key] = (stamp, rows)
            return rows
    except (OSError, ValueError, zipfile.BadZipFile):
        return []


def _env_int(name, default=0):
    """环境变量整数开关（坏值回 default，不让导入期因拼错而崩）。"""
    try:
        return int(os.environ.get(name, "") or default)
    except (TypeError, ValueError):
        return int(default)


def ui():
    """L1 user_info 快捷方式。"""
    return l1()["user_info"]


class _AchievementReply(dict):
    """只在进程内转交一次投递提示，不改变 JSON。"""


class _AchievementRows(list):
    """快速批造的数组回包。"""


def _achievement_reply(value, committed=True):
    if not committed:
        return value
    reply = _AchievementRows(value) if isinstance(value, list) else _AchievementReply(value)
    reply.achievement_pending = True
    return reply


def _develop_number(req, *keys, default=None, minimum=0, maximum=2147483647):
    """506 制造字段接受整数及等值数字串。显式零、缺参和冲突的别名分开判断。"""
    if not isinstance(req, dict):
        return None
    values = set()
    for key in keys:
        if key in req:
            value = req[key]
            if type(value) not in (int, str) or not re.fullmatch(r"[0-9]{1,10}", str(value)):
                return None
            values.add(int(value))
    if not values:
        return default
    if len(values) == 1:
        number = values.pop()
        if minimum <= number <= maximum:
            return number
    return None


def _instance_key(value):
    """506 实例号可以是 Int64 或十进制串。排除布尔、浮点和非正数。"""
    if type(value) in (int, str) and re.fullmatch(r"[1-9][0-9]{0,18}", str(value)):
        if int(value) < 2**63:
            return str(value)
    return None


def _instance_keys(values, field=None):
    if not isinstance(values, list):
        return None
    keys = {}
    for value in values:
        if field and isinstance(value, dict):
            value = value.get(field)
        key = _instance_key(value)
        if not key:
            return None
        keys[key] = None
    return list(keys)


def _change_locks(req, table, *, fields=("lock", "unlock"), legacy=()):
    """批量请求按目标置值，同一批先核完再写。只有旧单号请求才翻转。"""
    error = _develop_reject("锁定对象或参数无效，请重新选择。")
    if not isinstance(req, dict):
        return error
    changes = {}
    if any(k in req for k in fields):
        for field, flag in zip(fields, ("1", "0")):
            keys = _instance_keys(req.get(field, []))
            if keys is None or changes.keys() & set(keys):
                return error
            changes.update(dict.fromkeys(keys, flag))
    elif legacy:
        key = _instance_key(next((req[k] for k in legacy if k in req), None))
        if key:
            changes[key] = None
    if not changes:
        return error

    def apply(d):
        rows = d.get(table)
        if isinstance(rows, list):
            rows = {str(r.get("id")): r for r in rows if isinstance(r, dict)}
        if not isinstance(rows, dict) or not all(isinstance(rows.get(k), dict) for k in changes):
            raise _NoAction(error)
        changed = False
        for key, flag in changes.items():
            row = rows[key]
            if flag is None:
                flag = "0" if str(row.get("is_locked")) == "1" else "1"
            if row.get("is_locked") != flag:
                row["is_locked"] = flag
                changed = True
        if not changed:
            raise _NoAction([])
        return []

    return _commit_action(apply, "changeLock %s n=%d" % (table, len(changes)))


def _worn_equip_ids(d):
    guns = d.get("gun_with_user_info") or []
    if isinstance(guns, dict):
        guns = guns.values()
    return {str(gun.get(field)) for gun in guns if isinstance(gun, dict)
            for field in ("equip1", "equip2", "equip3", "equip4") if gun.get(field)}


def _equip_protected(key, row, worn):
    return (str(row.get("is_locked")) == "1" or key in worn
            or str(row.get("gun_with_user_id") or "0") != "0"
            or str(row.get("team_id") or "0") != "0")


def _repair_targets(raw, id_field, quick):
    """506 发 {单位号: 槽号}，兼容旧单号、数组。槽号不能再当成待修实例。"""
    if isinstance(raw, dict):
        pairs = raw.items()
    else:
        pairs = []
        for item in raw if isinstance(raw, list) else [raw]:
            if isinstance(item, dict):
                ident = item.get(id_field, item.get("id", item.get("squad_id")))
                slot = item.get("squad_fix_slot", item.get("fix_slot"))
                pairs.append((ident, slot))
            else:
                pairs.append((item, None))
    result = {}
    for value, raw_slot in pairs:
        key = _instance_key(value)
        slot = None
        if raw_slot is not None:
            slot = _develop_number({"slot": raw_slot}, "slot", minimum=0 if quick else 1)
            if slot is None:
                return {}
        if not key or key in result:
            return {}
        result[key] = slot
    return result


def _develop_reject(message="制造参数无效。"):
    return {"__raw_text__": "error:202|" + message}


class _NoAction(Exception):
    """本次业务未发生，保留原有的空领或拒绝回执，不提交试算中的改动。"""


def _commit_action(apply, note):
    try:
        return state.mutate(apply, note)
    except _NoAction as rejected:
        return rejected.args[0]


def _achievement_player(d, uid=None):
    if not isinstance(d, dict):
        return uid
    ui = d.get("user_info")
    ui = ui if isinstance(ui, dict) else {}
    progress = d.get("achievement_progress")
    progress = progress if isinstance(progress, dict) else {}
    return ui.get("id") or progress.get("user_id") or uid


def _achievement_tick(d, key, n=1, *, uid=None):
    """业务已通过校验，在同一份 L1 草稿中累计增量和达成记录，禁止在此写邮件。"""
    from achievement_system import _advance
    if type(n) is not int or n <= 0:
        raise ValueError("invalid achievement count")
    player = _achievement_player(d, uid)
    if not player:
        raise ValueError("missing achievement player")
    _advance(d, player, {key: n})


def _achievement_owner(mail, player):
    # 兼容未存 user_id 的旧单人邮箱。显式指向其他用户的邮件不能签收或用于查重。
    return str(mail.get("user_id") or player) == str(player)


def _achievement_paid(mails, d):
    """旧档只在信上有已领标记。同一玩家的重复信以任一份已领为准。"""
    player = _achievement_player(d)
    paid = {str(i) for i in (d.get("_achievement_meta") or {}).get("paid_ids", [])}
    paid.update(str(m["sub_id"]) for m in mails if isinstance(m, dict) and m.get("sub_id")
                and str(m.get("type")) == "2" and str(m.get("if_received")) == "1"
                and _achievement_owner(m, player))
    return player, paid


def _record_achievement_claim(d, mail):
    """在附件的同次提交中补齐发信和领取收据，保留未建防重表的旧进度。"""
    import achievement_system as ach
    rid = str(mail["sub_id"])
    book = d.setdefault(ach.META_KEY, {})
    credited = book.setdefault("paid_ids", [])
    if rid in credited:
        return False
    rewarded = book.setdefault("rewarded_ids", ach._ids(d.get(ach.PROGRESS_KEY) or {}))
    if rid not in rewarded:
        rewarded.append(rid)
    credited.append(rid)
    book["mail_seq"] = max(_mi_int(book, "mail_seq"), _mi_int(mail, "id"))
    return True


def _issue_achievement_mails(d, uid):
    """仅在 state._lock 内，对已提交的完成 ID 补发。已领取邮件可能已从邮箱删除。"""
    import achievement_system as ach
    meta = d.get(ach.META_KEY) or {}
    progress = d.get(ach.PROGRESS_KEY) or {}
    rewarded = meta.get("rewarded_ids")
    if not isinstance(rewarded, list):
        return False
    known = {str(i) for i in rewarded}
    pending = [rid for rid in dict.fromkeys(ach._ids(progress)) if rid not in known]
    if not pending:
        return False
    player = str(_achievement_player(d, uid))
    rows = {str(r[ach.C_ID]): r for r in ach._table()}
    mails = mails_content(for_update=True)
    present = {str(m.get("sub_id")) for m in mails
               if str(m.get("type")) == "2" and _achievement_owner(m, player)}
    present.update(str(i) for i in meta.get("paid_ids", []))
    last = max([_mi_int(meta, "mail_seq")] + [_mi_int(m, "id") for m in mails])
    now = state.now()
    additions, issued = [], []
    for rid in pending:
        if rid not in rows:
            continue  # 定义缺失不算发信，下次表可用时仍能恢复
        if rid not in present:
            last += 1
            additions.append(ach._new_mail(rows[rid], player, now, last))
        issued.append(rid)
    if not issued:
        return False
    if additions:
        mails.extend(additions)
        try:
            _save_mails(expected=mails)
        finally:
            # 写入或替换中断后绝不能用未落盘的缓存签发回执。
            with _lock:
                _cache.pop("mails", None)
    rewarded.extend(issued)
    meta["mail_seq"] = last
    state.save(d, "achievement mail " + "+".join(issued))
    return True


def _career_mail_open(mail, now):
    return (str(mail.get("if_received", 0)) == "0"
            and 0 <= _career_int(mail.get("start_time", 0), -1) <= now
            <= _career_int(mail.get("end_time", 2147483647), -1))


def _mail_time_open(mail, now=None):
    """普通信起止秒均含边界，缺省或零表示不设限。专用信仍按各自的收据及周期判断。"""
    if not isinstance(mail, dict):
        return False
    if str(mail.get("type")) in ("2", "14", "21"):
        return True
    if now is None:
        now = state.now()

    def timestamp(key):
        value = mail.get(key)
        if value in (None, ""):
            return 0
        if type(value) is int or (isinstance(value, str) and value.isdecimal()):
            parsed = _career_int(value, -1)
            return 0 if parsed == 0 else parsed
        return -1

    start, end = timestamp("start_time"), timestamp("end_time")
    return 0 <= start <= now and (end == 0 or now <= end)


def _seven_uint(value, low=0, high=2147483647):
    if isinstance(value, str) and re.fullmatch(r"[0-9]{1,12}", value):
        value = int(value)
    return value if type(value) is int and low <= value <= high else None


def _seven_receipts(d):
    """缺账可从现有邮件恢复；存在但无法核验的账不参与发放或领取。"""
    rec = d.get("user_record")
    if isinstance(rec, dict) and any(
            rec.get(key) not in (None, "") and _seven_uint(rec[key], high=limit) is None
            for key, limit in (("seven_type", 2147483647), ("seven_start_time", 253402271999))):
        return None
    if "seven_login_supply" not in d:
        return {}
    return _validated_seven_book(d["seven_login_supply"])


def _validated_seven_book(book):
    if not isinstance(book, dict):
        return None
    period = book.get("period")
    if (not isinstance(period, list) or len(period) != 2
            or type(period[0]) is not int or not 0 < period[0] <= 2147483647
            or type(period[1]) is not int or not 0 < period[1] <= 253402271999):
        return None
    days, paid, last_id = (book.get(k) for k in ("days", "paid", "last_id"))
    for values, limit in ((days, 2147483647), (paid, 7)):
        if (not isinstance(values, list) or len(values) > 7
                or any(type(v) is not int or not 0 < v <= limit for v in values)
                or len(values) != len(set(values))):
            return None
    if (any(day > len(days) for day in paid) or type(last_id) is not int
            or not 0 <= last_id <= 2147483647):
        return None
    return book


def _seven_activity(rec):
    """服务端活动身份不受客户端 Int32 时间字段限制。"""
    if isinstance(rec, dict):
        kind = _seven_uint(rec.get("seven_type"), low=1)
        start = _seven_uint(rec.get("seven_start_time"), low=1, high=253402271999)
        if kind is not None and start is not None:
            return kind, start


def _seven_period(d, now):
    activity = _seven_activity(d.get("user_record"))
    if activity:
        kind, start = activity
        end = start + _game_config_int("seven_attendance_duration") * 86400
        if start <= now < end:
            return kind, start, end


def _seven_mail_package(mail):
    """把七日信的扁平附件解成实际可交付的 Package；发信、凭证与领取共用。"""
    pkg = _package()
    try:
        for key in (*state.WALLET_KEYS, "core", "gem", "gem_pay", "user_exp", "bp_pay"):
            raw = mail.get(key)
            value = _seven_uint(0 if raw in (None, "") else raw)
            if value is None:
                return None
            pkg[key] = value
        for key in ("item_ids", "gift", "coins"):
            raw = mail.get(key)
            if raw in (None, "", "0", 0):
                continue
            parts = str(raw).replace("|", ",").split(",")
            chunks = _item_chunks(raw)
            if len(chunks) != len(parts) or any(min(chunk) <= 0 for chunk in chunks):
                return None
            pkg[key] = raw
        for key in ("gun_id", "sangvis", "fairy_ids", "equip_ids", "furniture", "skin", "commander_uniform"):
            raw = mail.get(key)
            if raw in (None, "", "0", 0, []):
                continue
            text = str(raw).strip()
            text = text.replace(";", ",") if key == "sangvis" else text
            text = text.replace("|", ",") if key in ("sangvis", "equip_ids", "commander_uniform") else text
            token = r"[0-9]+(?:-[0-9]+){0,3}" if key == "fairy_ids" else r"[0-9]+"
            for part in text.split(","):
                part = part.strip()
                if not re.fullmatch(token, part) or _seven_uint(part.split("-", 1)[0], low=1) is None:
                    return None
            pkg[key] = _int_csv(text) if key == "furniture" else text
        # 这条邮件链没有可兑现的芯片/重装组件协议，也不能自动选择多值奖池。
        if any(mail.get(key) not in (None, "", "0", 0, []) for key in ("chip", "vehicle_component")):
            return None
        gun = str(pkg["gun_id"] or "").strip()
        if gun and _seven_uint(gun, low=1) is None:
            return None  # 邮件下发只支持单枪，不把多值串发给客户端。
        if not _pkg_has_multi_pool(pkg) and _package_has_grantable_content(pkg):
            return pkg
    except (TypeError, ValueError, OverflowError):
        return None


def _seven_day(mail, period, now):
    """只认本期邮件；未领坏附件不是凭证，历史已核销标记仍保留防重。"""
    if period and isinstance(mail, dict) and str(mail.get("type")) == "14":
        day = _seven_uint(mail.get("sub_id"), low=1, high=7)
        sent = _seven_uint(mail.get("start_time", period[1]), high=253402271999)
        end = _seven_uint(mail.get("end_time", period[2] - 1), high=253402271999)
        if (day is not None and sent is not None and end is not None and sent <= end
                and period[1] <= sent <= now < period[2]
                and (str(mail.get("if_received")) == "1" or _seven_mail_package(mail) is not None)):
            return day


def _seven_candidate(rec, old, period, now, rows):
    """合并旧登录日和可核验的邮件证据，不截断冲突证据来制造可写账。"""
    kind, start, _ = period
    if old.get("period") == [kind, start]:
        days, paid = set(old["days"]), set(old["paid"])
    else:
        days, paid = set(), set()
        if not old and not rec.get("seven_period_start"):
            today = (now - start) // 86400 + 1
            days = {day for v in str(rec.get("seven_attendance_days") or "").split(",")
                    if (day := _seven_uint(v, low=1, high=today)) is not None}
        days.update((_seven_uint(m.get("start_time", start), high=253402271999) - start)
                    // 86400 + 1 for m, _ in rows)
    ids = [_seven_uint(m.get("id"), low=1) for m, _ in rows]
    if None in ids or any(day > len(days) for _, day in rows):
        return None
    paid.update(day for m, day in rows if str(m.get("if_received")) == "1")
    return _validated_seven_book({"period": [kind, start], "days": sorted(days),
                                  "paid": sorted(paid), "last_id": max([old.get("last_id", 0)] + ids)})


def _client_mails(mails, d=None):
    """主线、七日补给和生涯都按邮件存在性判可领。已领原件只留在存档。"""
    result, seen = [], set()
    # main 的七日照会/周期账（seven）与 PR5 的成就已领防重（paid）并列初始化。
    seven = None
    paid = None
    now = state.now()
    for m in mails:
        if not isinstance(m, dict) or not _mail_time_open(m, now):
            continue
        kind = str(m.get("type"))
        if str(m.get("if_received")) == "1" and (
                kind in ("10", "14") or str(m.get("remark")).startswith("local_main_")):
            continue
        if kind == "2":
            if d is None:
                d = state.load()
            if paid is None:
                player, paid = _achievement_paid(mails, d)
            rid = str(m.get("sub_id") or "")
            if ((player and not _achievement_owner(m, player)) or str(m.get("if_received")) == "1"
                    or (rid and (rid in paid or ("2", rid) in seen))):
                continue
            seen.add(("2", rid))
        if kind == "21":
            if d is None:
                d = state.load()
            book = d.get("_career_quests", {})
            key = str(m.get("sub_id"))
            if (key in book.get("paid", {}) or key not in book.get("done", {})
                    or book.get("mail_id", {}).get(key) != _mi_int(m, "id")
                    or ("21", key) in seen or not _career_mail_open(m, now)):
                continue
            seen.add(("21", key))
        if kind == "14":
            if d is None:
                d = state.load()
            if seven is None:
                period = _seven_period(d, now)
                book = _seven_receipts(d)
                rows = [(row, day) for row in mails if (day := _seven_day(row, period, now))]
                if period and book is not None:
                    book = _seven_candidate(d["user_record"], book, period, now, rows)
                seven = period, now, book
            period, now, book = seven
            day = _seven_day(m, period, now)
            end = _seven_uint(m.get("end_time", now), high=253402271999)
            if (not book or day is None or day > len(book["days"]) or day in book["paid"]
                    or end is None or day in seen or now > end):
                continue
            seen.add(day)
            if "_seven_issue" in m:
                m = {key: value for key, value in m.items() if key != "_seven_issue"}
        result.append(m)
    return result


def mails_content(*, for_update=False):
    """邮件列表（content/player/mail.json，mtime 热加载）。行 schema 见
    samples 里 Index/home 的 index_getmaillist。文件缺失回空表。"""
    try:
        with _lock:
            try:
                mtime = os.path.getmtime(MAIL_FILE)
            except FileNotFoundError:
                if not for_update:
                    return []
                # 存档契约允许缺失 mail.json。首次发奖时创建可供 _save_mails 写回的列表。
                _cache["mails"] = (None, [])
                return _cache["mails"][1]
            rec = _cache.get("mails")
            if not rec or rec[0] != mtime:
                with open(MAIL_FILE, encoding="utf-8") as f:
                    _cache["mails"] = (mtime, json.load(f))
            return _cache["mails"][1]
    except OSError:
        if for_update:
            raise
        return []


# 邮件写回用固定字面量路径（与 state.py 同口径：不从请求拼路径）。
_MAIL_PATH = state._runtime_path(Path(__file__).resolve().parent.parent / "content" / "player" / "mail.json")
_MAIL_TMP = state._runtime_path(Path(__file__).resolve().parent.parent / "content" / "player" / "mail.json.tmp")


def _save_mails(*, expected=None):
    """把内存中的邮件表写回 mail.json（原子替换，同 state.save 口径）。"""
    with state.account_write(), _lock:
        rec = _cache.get("mails")
        if expected is not None and (not rec or rec[1] is not expected):
            raise OSError("mail cache changed before achievement delivery")
        if not rec:
            return
        _MAIL_TMP.write_text(json.dumps(rec[1], ensure_ascii=False),
                             encoding="utf-8")
        _MAIL_TMP.replace(_MAIL_PATH)
        _cache.pop("mails", None)     # 下次 mtime 检查时重载


def _item_num(d, item_id):
    """读取 item_with_user_info 中指定 item_id 的数量（坏档安全）。

    非 dict 行跳过（旧实现直接 it.get 会 AttributeError → HTTP 500）；
    容器按其它 helper 口径兼容：dict 取其中 values，非 list/dict 视为空表。
    """
    if not isinstance(d, dict):
        return 0
    if _normalize_item_id(item_id) == BP_PT_ITEM:
        return battlepass_points(d)[0]
    rows = d.get("item_with_user_info")
    if isinstance(rows, dict):
        rows = rows.values()
    elif not isinstance(rows, list):
        rows = ()
    for it in rows:
        if not isinstance(it, dict):
            continue
        if str(it.get("item_id")) == str(item_id):
            try:
                return int(it.get("number") or 0)
            except (TypeError, ValueError, OverflowError):
                return 0
    return 0


def _game_config_int(name, default=0, *, reject_bool=False, exact_bounds=None):
    """读取 game_config_info；指定边界时只接受范围内的精确整数。"""
    try:
        for r in stc("game_config_info"):
            if not isinstance(r, dict) or str(r.get("parameter_name")) != name:
                continue
            raw = r.get("parameter_value")
            if exact_bounds is not None:
                low, high = exact_bounds
                if isinstance(raw, float) and low <= raw <= high and raw.is_integer():
                    raw = int(raw)
                parsed = _request_uint({'value': raw}, ('value',), low=low, high=high)
                return default if parsed is None else parsed
            if reject_bool and isinstance(raw, bool):
                return default
            return int(raw or default)
    except (OSError, TypeError, ValueError, OverflowError):
        pass
    return default


def _bj_day_start(ts):
    """北京时间当天 00:00 的时间戳（游戏日切点）。"""
    return ((int(ts) + 8 * 3600) // 86400) * 86400 - 8 * 3600


_PKG_LIST_KEYS = ("gun_id", "furniture", "equip_ids", "fairy_ids", "chip")
_PKG_STR_KEYS = ("item_ids", "gift", "coins", "skin")
_PKG_KEYS = ("user_exp", "mp", "ammo", "mre", "part", "gem", "core",
             "gun_id", "item_ids", "gift", "furniture", "equip_ids", "coins",
             "skin", "bp_pay", "fairy_ids", "chip")


def _package(**kv):
    """Package 的标准键集（与官方样本 samples.json:82158-82176 的 ex_prize 同形）。"""
    p = {k: ([] if k in _PKG_LIST_KEYS else ("" if k in _PKG_STR_KEYS else 0))
         for k in _PKG_KEYS}
    p.update(kv)
    return p


def _merge_package(dst, src):
    """把 src 的 package 累加进 dst（同键相加/串接）。

    commander_uniform 不在 _PKG_KEYS 里（见 _prize_package 注释），但必须在这里
    显式合并：_chess_row_package 走的就是 `_merge_package(p, _prize_package(...))`，
    不合并就会把制服键丢掉（兑换/抽奖 prize 行 = 0 入账的直接原因之一）。
    """
    for k in _PKG_KEYS:
        v = src.get(k)
        if not v:
            continue
        if k == "equip_ids":
            dst[k] = _package_equip_ids(dst.get(k)) + _package_equip_ids(v)
        elif k in _PKG_LIST_KEYS:
            dst[k] = list(dst.get(k) or []) + list(v)
        elif k in _PKG_STR_KEYS:
            a, b = str(dst.get(k) or ""), str(v)
            dst[k] = (a + "," + b).strip(",") if a else b
        else:
            dst[k] = int(dst.get(k) or 0) + int(v)
    if src.get("gem_pay"):
        dst["gem_pay"] = int(dst.get("gem_pay") or 0) + int(src["gem_pay"])
    for key, sep in (("sangvis", ","), ("vehicle_component", ";")):
        value = str(src.get(key) or "").strip()
        if value and value != "0":
            old = str(dst.get(key) or "").strip()
            dst[key] = old + sep + value if old and old != "0" else value
    cu = src.get("commander_uniform")
    if cu:
        dst["commander_uniform"] = list(dst.get("commander_uniform") or []) + list(cu)
    # equips 同样不在 _PKG_KEYS（客户端 GetPackage 读的整行数组口径，
    # 见 _grant_package 的 equip 分支）——合并时不能丢。
    eq = src.get("equips")
    if eq:
        dst["equips"] = list(dst.get("equips") or []) + list(eq)
    if src.get("guns"):
        # 同模板可有多份，只有同一实例才合并。506 只要遇到根级单号就跳过数组。
        guns = {g["gun_with_user_id"]: g for g in dst.get("guns", [])}
        for g in src["guns"]:
            guns.setdefault(g["gun_with_user_id"], g)
        dst["guns"] = list(guns.values())
        dst.pop("gun_with_user_id", None)
    return dst


def _package_has_content(pkg):
    """Package 是否有实际发放内容（全零/全空包 → False）。"""
    if not isinstance(pkg, dict):
        return False
    for k in _PKG_KEYS:
        v = pkg.get(k)
        if k in _PKG_LIST_KEYS:
            if v:
                return True
        elif k in _PKG_STR_KEYS:
            if str(v or "").strip() not in ("", "0", "None"):
                return True
        else:
            try:
                if int(v or 0):
                    return True
            except (TypeError, ValueError):
                if str(v or "").strip() not in ("", "0", "None"):
                    return True
    for k in ("gem_pay", "commander_uniform", "equips", "sangvis",
              "vehicle_component"):
        v = pkg.get(k)
        if isinstance(v, (list, tuple, dict)):
            if v:
                return True
        elif str(v or "").strip() not in ("", "0", "None"):
            return True
    return False


def _scale_prize_package(pkg, num):
    """全列奖包按份数 num 放大：数值×num、CSV 量（item_ids/gift/coins）
    ×num、列表项（gun_id/equip_ids/fairy_ids/furniture）重复 num 次；
    skin/commander_uniform 等唯一型不复制。

    sangvis / vehicle_component 只在「单一 id / 单一组件规格」时按 num 重复
    （多值且 id 互异的是选择池，不能在整包发奖里复制/放大；交由调用方按
    选择发放）。num<=1 原样浅拷贝。
    """
    out = dict(pkg) if isinstance(pkg, dict) else _package()
    try:
        n = int(num)
    except (TypeError, ValueError):
        n = 1
    if n <= 1:
        return out
    for k in ("user_exp", "mp", "ammo", "mre", "part", "core", "gem",
              "gem_pay", "bp_pay"):
        try:
            out[k] = int(out.get(k) or 0) * n
        except (TypeError, ValueError):
            out[k] = 0
    for k in ("item_ids", "gift", "coins"):
        v = out.get(k)
        if isinstance(v, (list, tuple)):
            v = ",".join(str(x) for x in v)
        chunks = []
        for iid, cnt in _item_chunks(v):
            chunks.append("%d-%d" % (iid, int(cnt * n)))
        out[k] = ",".join(chunks)
    for k in ("gun_id", "equip_ids", "fairy_ids", "furniture"):
        v = out.get(k)
        if not v:
            continue
        if isinstance(v, str):
            items = [x.strip() for x in v.replace("|", ",").split(",")
                     if x.strip()]
        elif isinstance(v, (list, tuple)):
            items = list(v)
        else:
            items = [v]
        out[k] = items * n
    # sangvis：单一 id（或已重复的同一 id）→ 重复 n 倍；多值选择池保持原串
    # （不放大；_grant_prize/_grant_package 也不整包发）。
    sv = str(out.get("sangvis") or "").strip()
    if sv and sv != "0":
        sv_tokens = [x.strip() for x in sv.replace(";", ",").split(",")
                     if x.strip()]
        if (sv_tokens and all(x.isdigit() for x in sv_tokens)
                and len(set(sv_tokens)) == 1):
            out["sangvis"] = ",".join([sv_tokens[0]] * (len(sv_tokens) * n))
    # vehicle_component：纯 id 串（'1001' / '2001;2002'）且同一 id → 重复 n 倍；
    # 单组件附加规格串（'1106-0-770082,reload,precision'）→ 整串重复 n 次；
    # 多值选择池保持原串不放大。
    vc = str(out.get("vehicle_component") or "").strip()
    if vc and vc != "0":
        vc_parts = [x.strip() for x in vc.split(";") if x.strip()]
        if (vc_parts and all(x.isdigit() for x in vc_parts)
                and len(set(vc_parts)) == 1):
            out["vehicle_component"] = ";".join(
                [vc_parts[0]] * (len(vc_parts) * n))
        else:
            vc_ids = _pkg_vehicle_component_ids(out)
            if len(vc_parts) <= 1 and len(set(vc_ids)) == 1:
                out["vehicle_component"] = ";".join([vc] * n)
    return out


def sync_battlepass_pt_item(d):
    """把兼容落盘键 battlepass_pt_item["10606"] 对齐 item 10606 数量。

    前线协议 pt 的**唯一真源**是 item_with_user_info 的 10606 数量；
    battlepass_pt_item 只在登录/发奖后做兼容同步（供其它读 L1 文本的地方
    看到一致值）。没有 10606 且原键缺失时不凭空创建空字典/写 "0"。
    返回当前 10606 数量（int）。
    """
    return state.sync_battlepass_pt_item(d)


def _package_equip_ids(value):
    if isinstance(value, (list, tuple)):
        return [eid for raw in value if (eid := _positive_package_id(raw))]
    return _int_csv(value)


def _positive_package_id(value):
    text = str(value).strip()
    if text.isdecimal():
        try:
            return max(0, int(text))
        except ValueError:
            pass
    return 0


def _package_skin_ids(value):
    return [sid for raw in str(value or "").split(",") if (sid := _positive_package_id(raw))]


def _package_has_grantable_content(pkg):
    """Check for positive rewards using the same parsers as _grant_package."""
    if not _package_has_content(pkg):
        return False
    if any(state._int_or_zero(pkg.get(k)) > 0 for k in (*state.WALLET_KEYS, "gem", "core", "gem_pay", "user_exp", "bp_pay")):
        return True
    if any(iid > 0 and count > 0 for k in ("item_ids", "gift", "coins")
           for iid, count in _item_chunks(pkg.get(k))):
        return True
    return bool(_pkg_gun_ids(pkg) or _package_equip_ids(pkg.get("equip_ids"))
                or _package_skin_ids(pkg.get("skin"))
                or _furniture_ids_of(pkg.get("furniture"))
                or _uniform_ids_of(pkg.get("commander_uniform"))
                or _pkg_sangvis_ids(pkg) or _pkg_vehicle_component_ids(pkg)
                or any(_parse_fairy_reward(entry)[0] > 0
                       for entry in _fairy_reward_entries(pkg.get("fairy_ids"))))


def _grant_inventory_item(d, item_id, count):
    """Award items within the caller's transaction, including season rollover."""
    return state.add_item(d, item_id, count)


# 506 GameData.CurrentLeveMaxExp(当前等级, true)，见 docs/M3_final.md §2.4。
# 第 26–99 级每级为 100 * floor((0.2 * lv)²)。第 100 级起系数未核准。
_COMMANDER_EXP_STEPS = tuple(100 * (lv if lv <= 25 else lv * lv // 25)
                             for lv in range(1, 100))


def _commander_int(value):
    """UserInfo.Exp 为非负 Int32。存档、奖包兼容十进制字符串。"""
    if isinstance(value, str) and re.fullmatch(r"0|[1-9][0-9]{0,9}", value):
        value = int(value)
    return value if type(value) is int and 0 <= value <= 2147483647 else None


def _commander_exp_plan(d, amount):
    """只计算本次增量、累计、等级及能否消费旧字段，供混领邮件在发奖前预验。"""
    gain = _commander_int(amount)
    if gain is None:
        raise ValueError("invalid commander experience gain")
    u = d.get("user_info", {})
    level = _commander_int(u.get("lv", 1)) if isinstance(u, dict) else None
    total = _commander_int(u.get("experience", 0)) if isinstance(u, dict) else None
    if not level or total is None:
        if gain:
            raise ValueError("invalid commander level or experience")
        return 0, None

    # 旧 _grant_package 经 state.add_res 写出正十进制串。只有初级且无累计时
    # 可排除已入账；双正、已有等级和不明旧值均留在原账，不能叠加到等级下界。
    raw = u.get("user_exp")
    legacy = None
    if level == 1 and not total and isinstance(raw, str):
        legacy = _commander_int(raw)
    if legacy:
        total = legacy
    elif not total and 1 < level <= 100:
        # 仅修正缺失或归零的累计，已有非零值不猜补，超过可核实区间不外推。
        total = sum(_COMMANDER_EXP_STEPS[:level - 1])
    total += gain
    if total > 2147483647:
        raise ValueError("commander experience overflow")
    if not total:
        return 0, None

    # 506 UserInfo.set_Exp -> ExpToLevel 逐级扣除，余额恰为 0 也升级。
    derived, remaining = 1, total
    for step in _COMMANDER_EXP_STEPS:
        if remaining < step:
            break
        remaining -= step
        derived += 1
    lv = max(level, derived)
    if (not legacy and total == _commander_int(u.get("experience"))
            and lv == _commander_int(u.get("lv"))):
        return 0, None
    return gain, (str(total), str(lv), bool(legacy))


def _apply_commander_exp(d, plan):
    total, level, consume = plan
    u = state.ui(d)
    u.update(experience=total, lv=level)
    if consume:
        del u["user_exp"]


def add_commander_experience(d, amount):
    """在本次业务的玩家副本上加经验，返回本次收益，不含旧档修正。"""
    gain, plan = _commander_exp_plan(d, amount)
    if gain:
        _apply_commander_exp(d, plan)
    return gain


def migrate_buggy_commander_experience(d):
    """修复可证实的历史缺口，返回是否改变副本。调用方与本次业务一同提交。"""
    _, plan = _commander_exp_plan(d, 0)
    if plan is None:
        return False
    _apply_commander_exp(d, plan)
    return True


def _pkg_gun_ids(pkg):
    """包内 gun_id 列表/串 → 正整数 id 列表（保留去重前的全部项）。"""
    raw = (pkg or {}).get("gun_id")
    if isinstance(raw, (list, tuple)):
        out = []
        for x in raw:
            if isinstance(x, bool):
                continue
            if isinstance(x, int):
                if x > 0:
                    out.append(x)
                continue
            s = str(x).strip()
            if s.isdigit() and int(s) > 0:
                out.append(int(s))
        return out
    return _int_csv(raw)


def _pkg_sangvis_ids(pkg):
    """包内 sangvis 串（'3004' / '1001,1002'）→ 正整数 id 列表。"""
    raw = str((pkg or {}).get("sangvis") or "").replace(";", ",")
    return [i for i in _int_csv(raw) if i > 0]


def _pkg_vehicle_component_ids(pkg):
    """包内 vehicle_component 串 → 正整数组件 id 列表。

    全列 5079 col25 两种口径：'1001' / '2001;2002'（分号 id 列表），以及
    单组件附加规格串 '1106-0-770082,reload,precision'（取每段 '-' 前的正
    整数组件 id，后缀/属性名无独立语义证据，不臆测）。多值互异即选择池。
    """
    raw = str((pkg or {}).get("vehicle_component") or "").strip()
    out = []
    for tok in raw.replace(";", ",").split(","):
        s = tok.strip()
        if not s:
            continue
        if "-" in s:
            s = s.split("-", 1)[0].strip()
        if s.isdigit() and int(s) > 0:
            out.append(int(s))
    return out


def _grant_package(d, pkg, *, selected=False):
    """把 package 落账：四资源走 add_wallet（explore_info 钱包锚），gem/core/
    experience 落 user_info，道具/枪/家具按 id 建行，制服落 commander_uniform_info。

    selected 仅供礼盒/生涯等已验证并确定了资产的路径；通用奖包仍拒发混合选择池。
    礼盒另有重装实例回包构造，须由该构造独自建行。

    制服行（2026-10-14 侦察新增）：客户端 GameData::ReadUserInfo（VA 0x210c6d4）
    在 0x211b4dc 读 'commander_uniform_info' → 逐元素 new CommanderUniform(JsonData)
    （0x3cd2bf8，键 user_id/commander_uniform_id(+可选 create_time/color_get)）→
    追加进静态表 +0x9d8；制服界面 CommanderUniformListController::ConvertUniformData
    （VA 0x3cd5e84）就是枚举这张表。服务端不写这行，兑换/抽奖就「扣了票没制服」。
    幂等：已有同 id 行就跳过（重复兑换/重启重放都不会叠加）。
    """
    wallet = {k: int(pkg.get(k) or 0) for k in state.WALLET_KEYS}
    # 在写入其它奖励前校验原值，避免 int(True) 或截断小数。
    exp = pkg.get("user_exp")
    if exp is not None and exp != "":
        add_commander_experience(d, exp)
    if any(wallet.values()):
        state.add_wallet(d, **{k: v for k, v in wallet.items() if v})
    for k in ("gem", "core", "gem_pay", "bp_pay"):
        v = state._int_or_zero(pkg.get(k))
        if v:
            state.add_res(d, **{k: v})
    # coins 是"币种id-数量"（5079 col16，如 "1-100,2-3,3-50"）：1/2/3 =
    # user_info.coin1/2/3（与 _grant_mail_inner 同口径），其余 id 当道具发。
    for cid, cnt in _item_chunks(pkg.get("coins")):
        if cid in (1, 2, 3):
            state.add_wallet(d, **{"coin%d" % cid: cnt})
        elif cid:
            state.add_item(d, cid, cnt, source="coins")
    for iid, cnt in _item_chunks(pkg.get("item_ids")):
        _grant_inventory_item(d, iid, cnt)
    # gift（5079 col14，如 "204-1"）= 礼物，落 gift_with_user_info（与兵棋
    # 5179 gift 行同表同形：{item_id, number}；_chess_grant_gift 已实机验收）。
    for gid, cnt in _item_chunks(pkg.get("gift")):
        if gid:
            _chess_grant_gift(d, gid, cnt)
    # 实例只取本次发放结果，不能沿用模板里缓存的旧编号。
    pkg.pop("guns", None)
    # 多个不同的模板是选择池。只有已核验选择或已明确逐实例的奖励允许混发。
    gun_ids = _pkg_gun_ids(pkg)
    sangvis_ids = _pkg_sangvis_ids(pkg)
    component_ids = _pkg_vehicle_component_ids(pkg)
    if not selected:
        if len(set(gun_ids)) > 1:
            state.log_note("_grant_package: 跳过未选择的多值 gun_id 池")
            gun_ids = []
        if len(set(sangvis_ids)) > 1:
            state.log_note("_grant_package: 跳过未选择的多值 sangvis 池")
            sangvis_ids = []
        if len(set(component_ids)) > 1:
            state.log_note("_grant_package: 跳过未选择的多值 vehicle_component 池")
            component_ids = []
    if pkg.get("gun_id"):
        pkg["gun_id"] = gun_ids
    if pkg.get("sangvis"):
        pkg["sangvis"] = ",".join(map(str, sangvis_ids))
    if pkg.get("vehicle_component"):
        pkg["vehicle_component"] = ";".join(map(str, component_ids))
    guns = [_package_gun(_grant_gun(d, gid)) for gid in gun_ids]
    if guns:
        pkg.pop("gun_with_user_id", None)
        pkg["guns"] = guns
    # fairy_ids（5079 col22）：活动首胜奖 31 行只有这一列（如 '26-0-100-5'），
    # 邮件行已按原始串下发；这里必须真正建 fairy_with_user_info 行，否则
    # 玩家领到的是空邮件、账本却记已发。条目格式见 _parse_fairy_reward。
    if pkg.get("fairy_ids"):
        state.instance_map(d, "fairy_with_user_info")
    for entry in _fairy_reward_entries(pkg.get("fairy_ids")):
        fid, passive, lv, skill_lv = _parse_fairy_reward(entry)
        if fid <= 0:
            continue
        _new_fairy_row(d, fid, passive_skill=passive,
                       fairy_lv=lv, skill_lv=skill_lv)
    fur = _furniture_ids_of(pkg.get("furniture"))
    if fur:
        rows = state.rows_list(d, "furniture_with_user_info")
        # 行 id / seq 坏值安全转 int（不因旧行 id 非数字抛 ValueError → 500）。
        def _fid_int(v):
            try:
                return int(v or 0)
            except (TypeError, ValueError, OverflowError):
                return 0
        nid = max([_fid_int(r.get("id")) for r in rows]
                  + [_fid_int(d.get("furniture_id_seq"))]) + 1
        created = []
        for f in fur:
            rows.append({"id": str(nid), "dorm": "0", "x": -1, "y": -1,
                         "furniture_id": str(f)})
            created.append((nid, f))
            nid += 1
        d["furniture_id_seq"] = nid - 1
        _refresh_dorm_meta(d)
        # 回写 package 形状：客户端 Package::GetPackage 对 furniture 数组
        # 逐元素取 get_Item('dorm_with_user_id') + get_Item('furniture_id')
        # （VA 0x2795bd4-0x2795d38，元素是 **int 就抛 Instance of JsonData is
        # not a dictionary** —— 2026-10-14 实机 crashlog 实证）。这里把发出去的
        # 包替换成对象数组，dorm_with_user_id = 刚落库的实例 id。
        pkg["furniture"] = [{"dorm_with_user_id": i, "furniture_id": f}
                            for i, f in created]
    # equip_ids（5079 col15，'150' / '83,83'）：list 或 CSV 串都吃。发出去的包
    # 同时补 'equips' 整行数组 —— GetPackage 读的是 'equips'（元素进
    # Equip::.ctor，VA 0x27957d0-0x279583c），equip_ids 只是邮件行口径。
    eqs = _package_equip_ids(pkg.get("equip_ids"))
    if eqs:
        state.instance_map(d, "equip_with_user_info")
        made = [_new_equip_row(d, eid) for eid in eqs if eid > 0]
        if made:
            pkg["equips"] = made
    for sid in _package_skin_ids(pkg.get("skin")):
        state.add_skin(d, sid)
    cu = _uniform_ids_of(pkg.get("commander_uniform"))
    if cu:
        rows = state.rows_list(d, "commander_uniform_info")
        have = {str(r.get("commander_uniform_id"))
                for r in rows if isinstance(r, dict)}
        uid = str(state.ui(d).get("id") or 0)
        for i in cu:
            if str(i) in have:
                continue
            rows.append({"user_id": uid, "commander_uniform_id": str(i),
                         "color_get": [], "get_color_num": "0",
                         "create_time": str(int(state.now()))})
    if sangvis_ids:
        from .activity import _new_sangvis_row
        own = state.rows_list(d, "sangvis_with_user_info")
        coll = d.get("sangvis_capture_collect_info")
        if coll is None:
            coll = d["sangvis_capture_collect_info"] = []
        if isinstance(coll, list):
            for sid in sangvis_ids:
                if str(sid) not in coll:
                    coll.append(str(sid))
        else:
            state.log_note("_grant_package: sangvis_capture_collect_info=%s，保留旧值"
                           % type(coll).__name__)
        made = []
        for sid in sangvis_ids:
            unit = _new_sangvis_row(d, sid)
            own.append(unit)
            made.append(unit)
        pkg["sangvis_list"] = made
    if component_ids:
        from .activity import _new_component_row
        state.instance_map(d, "vehicle_component_with_user_info")
        pkg["vehicle_component_list"] = [_new_component_row(d, cid) for cid in component_ids]
    # 前线协议 pt 单一真源 = item 10606：任何经 _grant_package 发放 10606
    # 的奖励（任务/协议/邮件/商城等）都同步兼容键 battlepass_pt_item["10606"]。
    sync_battlepass_pt_item(d)
    return pkg


def _prize_package(prize_id, *, require_full=False):
    """5079 奖品行 → Package 形状。

    优先用 prize_all 全列行（键集 = 官方 ex_prize 样本 17 键 + 制服旁路）；
    prize_all 无表/无行时退回 7 列投影（prize_info）的旧口径，保证不回归。
    全列版的列映射（与 prize_full 逐列对齐实证）：0 id / 2 user_exp / 3 mp /
    4 ammo / 5 mre / 6 part / 7 core / 8 gem / 9 gem_pay / 10 gun_id /
    12 item_ids / 13 furniture / 14 gift / 15 equip_ids / 16 coins /
    17 skin / 21 bp_pay / 24 commander_uniform。

    制服键**不能**进 _PKG_KEYS/_package()：邮件行要的是扁平字符串口径
    （handlers.py:1549/1939 与官方 samples 一致），默认必须「不出现该键」。
    这里的形状必须是**对象数组** [{commander_uniform_id:int},…]：
    Package::GetPackage（VA 0x2793904，block 0x2795f0c-0x279639c）先
    CheckJsonValid(json,['commander_uniform'])，空串/缺键整块跳过；再
    get_IsArray（0x2795fc0），**非数组即静默退出**；元素用 get_Int 读
    'commander_uniform_id'（对 Int 元素调 get_Item(string) 会抛
    InvalidOperationException，所以不能发 CSV 串或纯 int 数组）。
    """
    p = _package()
    row = _prize_all_row(prize_id)
    if require_full and (not isinstance(row, dict)
                         or any(k not in row for k in _PKG_KEYS)):
        return None
    if isinstance(row, dict):
        for k in ("user_exp", "mp", "ammo", "mre", "part", "core", "gem",
                  "gem_pay", "bp_pay"):
            try:
                p[k] = int(row.get(k) or 0)
            except (TypeError, ValueError):
                p[k] = 0
        for k in ("item_ids", "gift", "coins", "sangvis", "chip"):
            v = row.get(k)
            p[k] = "" if v in (None, "0") else str(v)
        # col25 vehicle_component（如 '1001' / '2001;2002'）：重装组件列，
        # 以前未映射 → prize 200001 等只含组件的奖包被判空包（_grant_prize
        # 返回 [] 且不落库）。保留 ';' 原串，由 _grant_package 逐 id 建行。
        vc = row.get("vehicle_component")
        p["vehicle_component"] = (
            "" if str(vc or "").strip() in ("", "0", "None") else str(vc).strip())
        sk = row.get("skin")
        p["skin"] = "" if str(sk) in ("", "0", "None") else str(sk)
        gid = str(row.get("gun_id") or "0")
        p["gun_id"] = _prize_gun_ids(gid)
        # 家具按**对象数组**发（GetPackage 逐元素读 dorm_with_user_id /
        # furniture_id，纯 int 元素会抛 JsonData not a dictionary —— 实机
        # crashlog 实证）。dorm_with_user_id 这里先给 0 占位，
        # _grant_package 发奖时会回写成真实实例 id。
        p["furniture"] = [{"dorm_with_user_id": 0, "furniture_id": f}
                          for f in _int_csv(row.get("furniture"))]
        # equip_ids 只接受纯数字 CSV（'150' / '83,83'）。prize_all 有 10 行
        # （11017、11041-11049）是 '14-10000' / '1-10000,...' 这种带后缀的
        # 格式，语义无独立证据（不是装备 id-数量 口径，见 5079 全表）；明确
        # 排除不落账（也不发 equips 回包），避免误判为已发装备。
        p["equip_ids"] = _int_csv(row.get("equip_ids"))
        # fairy_ids（col22，形如 '33-0' / '26-0-100-5' / '1009-0'）：5079 全表
        # 447 行非空，31 个活动首胜奖（mission_reward_tiers 的 36635 等）**只有
        # 这一列**。以前这里留空表 ⇒ 邮件行 fairy_ids='' ⇒ 玩家收到一封没有
        # 任何附件的空奖励邮件，而账本已记已发。现在保留原始条目：
        # _mission_reward_mail_row 用 _mail_csv 写出 '26-0-100-5'（与 5079/
        # 官方邮件行同口径），_grant_package 按 _parse_fairy_reward 建妖精行。
        p["fairy_ids"] = _fairy_reward_entries(row.get("fairy_ids"))
        ids = _uniform_ids(prize_id)
        if ids:
            p["commander_uniform"] = [{"commander_uniform_id": i} for i in ids]
        return p
    r = prize_rows().get(str(prize_id))
    if not r:
        return p
    for k, i in (("mp", 1), ("ammo", 2), ("mre", 3), ("part", 4)):
        try:
            p[k] = int(r[i] or 0)
        except (TypeError, ValueError):
            p[k] = 0
    # 枪列可能为空串或逗号选择池：多值互异保留全列表（供 _pkg_has_multi_pool
    # 识别选择池并拒绝整包），单值/重复同 id 取首个正整数（与旧口径一致）。
    p["gun_id"] = _prize_gun_ids(r[5])
    p["item_ids"] = str(r[6] or "")
    ids = _uniform_ids(prize_id)
    if ids:
        p["commander_uniform"] = [{"commander_uniform_id": i} for i in ids]
    return p


def _item_chunks(text):
    """解析 "id-数量,id-数量" / "id-数量|id-数量" → [(id, num)]。"""
    out = []
    for chunk in str(text or "").replace("|", ",").split(","):
        chunk = chunk.strip()
        if "-" not in chunk:
            continue
        iid, _, num = chunk.partition("-")
        if iid.strip().isdecimal() and num.strip().removeprefix("-").isdecimal():
            try:
                out.append((int(iid), int(num)))
            except ValueError:
                continue
    return out


def _ensure_plain_ack(*new_routes):
    """把端点动态补进 gfserver.PLAIN_ACK_ROUTES。

    本 ask 只允许改 handlers.py，而 gfserver 在 import handlers 之后才定义
    PLAIN_ACK_ROUTES，无法在模块加载期直接改。handler 被调用时 gfserver 已
    完整加载，因此在返回前把路由塞进它的集合即可（响应分支在 dispatch 之后
    才检查这个集合）。找不到 gfserver 模块时静默跳过（离线单测场景）。
    """
    for mod_name in ("__main__", "gfserver"):
        mod = sys.modules.get(mod_name)
        routes = getattr(mod, "PLAIN_ACK_ROUTES", None) if mod else None
        if isinstance(routes, set):
            routes.update(new_routes)


def _arg_int(value, default=0):
    """请求字段 → int：缺省/空串回 default，非数字回 None（调用方拒绝整单）。"""
    if value is None or value == "":
        return default
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError):
        return None


def _request_uint(req, keys, default=None, low=0, high=2147483647):
    """仅缺键才缺省；所有已提供别名必须是同值的范围内整数。"""
    result = None
    for key in keys:
        if key not in req:
            continue
        value = req[key]
        if isinstance(value, str) and len(value) <= 19 and value.isascii() and value.isdecimal():
            value = int(value)
        if type(value) is not int or not low <= value <= high:
            return None
        if result is not None and value != result:
            return None
        result = value
    return default if result is None else result


def _mi_int(row, key, default=0):
    """STC/L1 行取值 → int（字符串/数字都吃，坏值回 default）。"""
    try:
        return int(float((row or {}).get(key) or default))
    except (TypeError, ValueError):
        return default


def _mi_int_first(row, key, default=0):
    """STC 行里 '91275;0' / '7758;7759' 这类分号串 → 第一个正整数。

    5016.win_spot_id 有 7 行是多值串（其中 '0;8914' 的首段是 0），直接
    int() 会回落 default=0，导致这些图没有胜利点位；这里跳过 0/空段。
    """
    for part in re.split(r"[;,]", _mi_str(row, key)):
        part = part.strip()
        if part.isdigit() and int(part) > 0:
            return int(part)
    return default


def _mi_str(row, key, default=""):
    v = (row or {}).get(key)
    return default if v is None else str(v)


def _split_ids(text):
    """'a,b|c' → [int, ...]（只收正整数，空段/0 跳过）。"""
    out = []
    for part in re.split(r"[,|]", str(text or "")):
        part = part.strip()
        if part.isdigit() and int(part) > 0:
            out.append(int(part))
    return out


def _first_int(text, default=0):
    """条件参数串的第一个整数（"2" / "9120301:1" / "2,50" → 首值）。"""
    m = re.search(r"\d+", str(text or ""))
    return int(m.group(0)) if m else default


def _career_int(value, default=0):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _quest_period_ends(now):
    """(今日结束, 本周结束) 的 epoch 秒（北京时间周一 00:00 换周）。"""
    day_start = _bj_day_start(now)
    day_end = day_start + 86400
    days = (now + 8 * 3600) // 86400          # 1970-01-01 是周四
    week_end = day_end + (6 - (days + 3) % 7) * 86400
    return day_end, week_end


QUEST_PROGRESS_KEY = "quest_progress"


def _quest_ensure_period(d, now=None):
    """确保 quest_progress 周期与当前北京日/周一致，跨周期重置对应桶。

    2026-12-15 每周任务修复（B1.1）：
      · day != 今日结束 epoch → rec["day"]=day_end; rec["daily"]={}；
      · week != 本周结束 epoch → rec["week"]=week_end; rec["weekly"]={};
        rec["weekly_accum"]=0，并把 item_with_user_info 里 item_id=="10605"
        （5000 表 code=weekly_accumulation；官方样本 item 10605.number ==
        weekly_accumulation）的 number 置 "0"，对齐官方按周重置道具。
    返回 (rec, day_ok, week_ok)：True 表示调用前已是当前周期（未重置）。
    「week 已是本周但 weekly_accum 键缺失」的首次部署迁移不在这里补键，
    留给 quest.py::_weekly_accum_value 按领取账本基线回推。
    """
    now = state.now() if now is None else now
    day_end, week_end = _quest_period_ends(now)
    rec = d.get(QUEST_PROGRESS_KEY)
    if not isinstance(rec, dict):
        rec = d[QUEST_PROGRESS_KEY] = {}
    try:
        day_ok = int(rec.get("day") or 0) == int(day_end)
    except (TypeError, ValueError, OverflowError):
        day_ok = False
    if not day_ok:
        rec["day"] = int(day_end)
        rec["daily"] = {}
    try:
        week_ok = int(rec.get("week") or 0) == int(week_end)
    except (TypeError, ValueError, OverflowError):
        week_ok = False
    if not week_ok:
        rec["week"] = int(week_end)
        rec["weekly"] = {}
        rec["weekly_accum"] = 0
        items = d.get("item_with_user_info")
        rows = (list(items.values()) if isinstance(items, dict)
                else (items if isinstance(items, list) else []))
        for it in rows:
            if isinstance(it, dict) and str(it.get("item_id")) == "10605":
                it["number"] = "0"
    return rec, day_ok, week_ok


def _rb_tick(d, *keys, n=1):
    """在同一业务写入中累计永久生涯和 5205。只有后者受回归期限制。"""
    from .quest import _career_tick
    _career_tick(d, keys, int(n))
    info = d.get("returnback_event_info")
    if not isinstance(info, dict) or not info.get("rt_start_time") or int(n) <= 0:
        return
    from .activity import _rb_int, returnback_record_progress
    progress = info.get("rt_progress")
    if not isinstance(progress, dict):
        progress = {}
    types = set(keys)
    if "eat" in types:
        types.add("eat_gun")
    for row in _stc_zip_rows("5205"):
        if not isinstance(row, dict) or row.get("type") not in types:
            continue
        tid = _rb_int(row.get("id"))
        left = _rb_int(row.get("count")) - _rb_int(progress.get(str(tid)))
        if left > 0:
            returnback_record_progress(d, tid, min(left, int(n)))


def _quest_tick(d, *keys, n=1):
    """在 l1 的 quest_progress 里给若干 type 键 +n（daily 与 weekly 同加）。

    只在 `state.mutate(apply)` 的 apply 内调用（需要拿到可写 d）。
    返回实际累加的键列表，便于调用处留痕。
    """
    now = state.now()
    rec, _day_ok, _week_ok = _quest_ensure_period(d, now)
    hit = []
    for key in keys:
        key = str(key or "").strip()
        if not key:
            continue
        for bucket in ("daily", "weekly"):
            b = rec.get(bucket)
            if not isinstance(b, dict):
                b = rec[bucket] = {}
            try:
                cur = int(b.get(key) or 0)
            except (TypeError, ValueError):
                cur = 0
            b[key] = cur + int(n)
        hit.append(key)
    _rb_tick(d, *hit, n=n)
    return hit


def _game_config_str(name, default=""):
    """game_config_info 字符串值（键名写死在代码里）。"""
    try:
        for r in stc("game_config_info"):
            if str(r.get("parameter_name")) == name:
                return str(r.get("parameter_value") or default)
    except (OSError, TypeError):
        pass
    return default


def _uniform_ids_of(value):
    """package 里的 commander_uniform 值 → [制服id,…]（幂等入账用）。

    三种口径都吃：对象数组（_prize_package 发的）、int 数组
    （Package::AddPackageJson 兼容形）、扁平字符串 '4420,4440'（邮件行口径）。"""
    out = []
    if isinstance(value, dict):
        value = [value]
    if isinstance(value, (list, tuple)):
        for e in value:
            if isinstance(e, dict):
                v = e.get("commander_uniform_id") or e.get("id") or 0
            else:
                v = e
            s = str(v or "").strip()
            if s.isdigit() and int(s) > 0:
                out.append(int(s))
        return out
    for x in str(value or "").replace("|", ",").split(","):
        x = x.strip()
        if x.isdigit() and int(x) > 0:
            out.append(int(x))
    return out


def _prize_all_row(prize_id):
    """data/stc/prize_all.json 行 = 客户端 5079 **全 26 列**投影（11552 行，
    列名照 Cmd.StcPrize 字段序，与 prize_full 同形但覆盖全表含 12xxx 前进
    营地奖品）。2026-10-14 定案：7 列投影（prize_info）漏了 furniture(13)/
    gift(14)/equip_ids(15)/coins(16)/core(7) 等列 —— 前进营地黑市 356 个
    奖品里 190 个是家具奖，走 7 列投影组包 = 空包，买完什么都不发。"""
    try:
        rows = stc("prize_all")
    except OSError:
        return None
    if isinstance(rows, dict):
        return rows.get(str(prize_id))
    if not isinstance(rows, list):
        return None
    rec = _cache.get("prize_all_map")
    if not rec or rec[0] is not rows:      # stc() 按 mtime 缓存同一 list 对象
        m = {}
        for r in rows:
            if isinstance(r, dict):
                m[str(r.get("id"))] = r
        rec = _cache["prize_all_map"] = (rows, m)
    return rec[1].get(str(prize_id))


def _int_csv(value):
    """'7203' / '83,83' / '' → [int,…]（保持重复与顺序）。"""
    return [ident for x in str(value or "").replace("|", ",").split(",")
            if (ident := _positive_package_id(x))]


def _prize_gun_ids(raw):
    """5079/prize_info gun_id 列 → 正整数列表。

    多值且互异（如 1626 的 90+ 人形池）保留全部 id 列表，供
    _pkg_has_multi_pool 识别选择池并拒绝整包；单值或重复同 id 只回首个
    正整数（与旧 7 列 fallback 口径一致）。
    """
    toks = [x.strip() for x in str(raw or "").replace("|", ",").split(",")
            if x.strip()]
    ids = [int(x) for x in toks if x.isdigit() and int(x) > 0]
    if len(set(ids)) > 1:
        return ids
    return ids[:1]


def _pkg_has_multi_pool(pkg):
    """包内 sangvis / vehicle_component / gun_id 是否为多值选择池（互异 id > 1）。"""
    sv = _pkg_sangvis_ids(pkg)
    vc = _pkg_vehicle_component_ids(pkg)
    gun = _pkg_gun_ids(pkg)
    return (len(set(sv)) > 1 or len(set(vc)) > 1 or len(set(gun)) > 1)


def _fairy_reward_entries(value):
    """5079 col22 fairy_ids / 邮件行 fairy_ids → ['26-0-100-5', …]。

    值可以是 list/tuple、单个 int/str、或逗号串（邮件行口径）。条目保留原始
    'fairy_id[-passive_skill[-fairy_lv[-skill_lv]]]' 文本：邮件行要与 5079
    同口径下发，_grant_package 再按 _parse_fairy_reward 建实例。
    """
    if isinstance(value, dict):
        value = [value]
    if isinstance(value, (list, tuple)):
        raw = []
        for x in value:
            if isinstance(x, dict):
                v = (x.get("fairy_id") or x.get("id") or 0)
                parts = [str(v)]
                for k in ("passive_skill", "fairy_lv", "skill_lv"):
                    if x.get(k) not in (None, ""):
                        parts.append(str(x.get(k)))
                raw.append("-".join(parts))
            else:
                raw.append(str(x))
    else:
        raw = str(value or "").split(",")
    out = []
    for x in raw:
        s = str(x).strip()
        if s and s not in ("0", "None"):
            out.append(s)
    return out


def _parse_fairy_reward(entry):
    """fairy_ids 单项 → (fairy_id, passive_skill, fairy_lv, skill_lv)。

    格式依据 5079 全表：'18-910118' = 妖精 18 + 天赋 910118；'18-0' = 妖精
    18 + 默认天赋；'26-0-100-5' = 妖精 26 + 默认天赋 + 100 级 + 技能 5 级
    （该值只出现在活动首胜奖 31 行，见 mission_reward_tiers.json 的 36635
    等）。缺省等级/技能为 1，缺省天赋由 _fairy_default_passive_skill 决定。
    """
    parts = [p.strip() for p in str(entry or "").split("-")]

    def num(idx, default=0):
        if idx >= len(parts):
            return default
        s = parts[idx]
        return int(s) if s.lstrip("-").isdigit() else default

    fid = num(0, 0)
    if fid <= 0:
        return 0, 0, 1, 1
    passive = max(0, num(1, 0))
    lv = max(1, min(FAIRY_LV_MAX, num(2, 1) or 1))
    skill_lv = max(1, num(3, 1) or 1)
    return fid, passive, lv, skill_lv


def _uniform_ids(prize_id):
    """该 prize_id 带的制服 id 列表（data/stc/chess_uniform_prize.json =
    5079 第 24 列（0-based idx24, commander_uniform）逗号串的服务端投影，
    319 行；无表/无该行 → []）。"""
    try:
        t = stc("chess_uniform_prize")
    except OSError:
        return []
    v = t.get(str(prize_id)) if isinstance(t, dict) else None
    out = []
    for x in str(v or "").replace("|", ",").split(","):
        x = x.strip()
        if x.isdigit() and int(x) > 0:
            out.append(int(x))
    return out


def _stc_rows(name):
    """静态表行列表（缺表回 []，不抛）。"""
    try:
        table = stc(name)
    except (OSError, ValueError):
        return []
    return (table.get("rows") or []) if isinstance(table, dict) else (table or [])


def _valid_5005_rows(rows, *, uint_columns=(), draw=False):
    """统一验证基本字段和调用方所需列；坏的同 ID 行不遮挡后续有效行。"""
    if not isinstance(rows, (list, tuple)):
        return
    for row in rows:
        if not isinstance(row, (list, tuple)) or len(row) <= 10:
            continue
        fields = dict(id=row[0], kind=row[9], rank=row[10])
        if (_request_uint(fields, ('id',), low=1) is None
                or _request_uint(fields, ('kind',), low=1, high=6) is None
                or _request_uint(fields, ('rank',), low=1) is None):
            continue
        if any(col >= len(row) or _request_uint({'v': row[col]}, ('v',)) is None
               for col in uint_columns):
            continue
        if draw and (len(row) <= 49 or not isinstance(row[49], (str, int))):
            continue
        yield row


def _find_5005_row(gun_id, *, uint_columns=()):
    ident = _request_uint({'v': gun_id}, ('v',), low=1)
    if ident is None:
        return None
    return next((r for r in _valid_5005_rows(_stc_rows('5005'), uint_columns=uint_columns)
                 if int(r[0]) == ident), None)


_GUN_BUILD_COLUMNS = (11, 12, 13)  # 时间、基础弹药、基础口粮


def _stc_objs(name):
    """stc 表当对象数组读（缺表/形状不对回空表）。"""
    try:
        rows = stc(name)
    except OSError:
        return []
    if isinstance(rows, dict):
        rows = rows.get("rows") or []
    return rows if isinstance(rows, list) else []


def _req_int(req, key, default=0):
    try:
        return int(float((req or {}).get(key) or default))
    except (TypeError, ValueError):
        return default


def _gun_row_by_id(d, key):
    rows = d.get("gun_with_user_info") if isinstance(d, dict) else None
    if not isinstance(rows, list):
        return None
    for g in rows:
        if isinstance(g, dict) and str(g.get("id")) == str(key):
            return g
    return None


def _formation_id(value):
    """旧编成编号可有等价值表示；不能截断、溢出或把布尔当作队号。"""
    if type(value) not in (str, int, float):
        return 0
    try:
        number = Decimal(str(value))
        if number.is_finite() and 0 < number <= 2**63 - 1 and number == number.to_integral_value():
            return int(number)
    except (InvalidOperation, ValueError):
        pass
    return 0


def _fi_int(value, default=0):
    """好友数据/请求字段 → int（坏值回 default）。"""
    try:
        if value is None or value == "":
            return default
        return int(value)
    except (TypeError, ValueError, OverflowError):
        return default


def _grant_prize(d, prize_id, num=1, capture=None):
    """按奖池表 5079 发一个奖包（完整 26 列优先；缺行才回退 7 列）。返回 got。

    2026-12-21 修复：旧实现先按 prize_info 7 列发奖，got 非空就跳过全列包 →
    丢了 gift/coins/equip_ids/fairy_ids/commander_uniform/core/gem 等列（45 期
    付费 11 个等级 coins、付费 25 级 gift 等会丢）。现在始终优先用
    _prize_package(pid)（prize_all 全列）按 num 缩放后交 _grant_package
    **一次落账**（它已处理后四资源/gem/core/gem_pay/user_exp/coins/item_ids/
    gift/gun_id/fairy_ids/furniture/equip_ids/skin/commander_uniform，不重复
    发同一字段）。仅 prize_all 缺行时回退 7 列 prize_info 投影（同样支持
    num 乘法/列表重复语义）。返回 got 清单（含 {'package': pid}）供调用方
    判真/日志；缺行回 [{'prize_missing': pid}]。
    capture（可选 list）：实际落账的 Package（含 _grant_package 回写的实际
    furniture dorm_with_user_id/equips 等）追加进去；got 形状保持不变。
    """
    got = []
    pid = str(prize_id or "0")
    if pid in ("", "0"):
        return got
    try:
        n = max(1, int(num or 1))
    except (TypeError, ValueError):
        n = 1
    if _prize_all_row(pid) is None and not prize_rows().get(pid):
        return [{"prize_missing": pid}]
    pkg = _prize_package(pid)
    if not isinstance(pkg, dict):
        pkg = _package()
    # 多值 sangvis / vehicle_component / gun_id 是选择池（Bumdle_sangvischoose /
    # package_choose / 人形池），不能在没有 select_list 的整包路径全发
    # （1500154 会一次发 26 个铁血、1800011 一次发 47 个组件、1626 一次发
    # 90+ 人形）。留日志并拒绝整包。
    if _pkg_has_multi_pool(pkg):
        state.log_note("_grant_prize: prize %s 含多值 sangvis/"
                       "vehicle_component/gun_id 选择池，拒绝整包发放" % pid)
        return got
    pkg = _scale_prize_package(pkg, n)
    if _package_has_content(pkg):
        _grant_package(d, pkg)
        if capture is not None:
            try:
                capture.append(pkg)
            except AttributeError:
                pass
        got.append({"package": pid})
    return got


def _prize_for_grant(prize_id, num=1):
    """礼盒固定奖预检：必须有完整的 5079 行，不接受未选择的池或未解析的列。"""
    pkg = _prize_package(prize_id, require_full=True)
    if not pkg or num < 1 or _pkg_has_multi_pool(pkg):
        return None
    row = _prize_all_row(prize_id)
    for k in ("gun_id", "equip_ids", "furniture", "skin", "sangvis"):
        raw = str(row.get(k) or "0")
        if raw != "0" and not re.fullmatch(r"[1-9][0-9]*(?:,[1-9][0-9]*)*", raw):
            return None
    if str(row.get("gun_id") or "0") != "0" and not pkg["gun_id"]:
        return None
    if pkg["chip"]:
        return None
    if pkg.get("vehicle_component"):
        ids = _pkg_vehicle_component_ids(pkg)
        if not ids or len(set(ids)) != 1:
            return None
        pkg["vehicle_component"] = ";".join(map(str, ids * num))
    if any(not re.fullmatch(r"[1-9][0-9]*(?:-[0-9]+){0,3}", entry)
           for entry in pkg["fairy_ids"]):
        return None
    pkg["chip"] = []
    for k in ("user_exp", "mp", "ammo", "mre", "part", "core", "gem", "gem_pay", "bp_pay"):
        if not re.fullmatch(r"[0-9]+", str(row.get(k, 0))):
            return None
    for k in ("item_ids", "gift", "coins"):
        if not pkg[k]:
            continue
        parts = _item_chunks(pkg[k])
        if (len(parts) != len(pkg[k].replace("|", ",").split(","))
                or any(i <= 0 or n <= 0 for i, n in parts)):
            return None
        pkg[k] = ",".join("%d-%d" % (i, n * num) for i, n in parts)
    for k in ("gun_id", "equip_ids", "furniture", "fairy_ids"):
        pkg[k] *= num
    if pkg["sangvis"]:
        ids = _int_csv(pkg["sangvis"])
        if not ids or len(set(ids)) > 1 or len(ids) != len(pkg["sangvis"].split(",")):
            return None
        pkg["sangvis"] = ",".join(map(str, ids * num))
    return pkg if any(pkg.values()) else None


def _career_grant(d, prizes):
    """按完整 5079 行预检整批。调用方只在全部资产和 506 投影成功后提交副本。"""
    from .shop import _grant_present
    from .train import _equip_roll_spec

    def entries(raw, pattern):
        if raw in ("", 0, "0"):
            return []
        parts = str(raw).split(",")
        if not all(re.fullmatch(pattern, s) for s in parts):
            raise ValueError("invalid prize parameter")
        return parts

    scalar = ("user_exp", "mp", "ammo", "mre", "part", "gem", "core", "gem_pay", "bp_pay")
    pairs = {k: {} for k in ("item_ids", "gift", "coins")}
    specs = {"gun_id": (5005, r"[1-9][0-9]*(?:-[1-9][0-9]*-[1-5]-[0-9]+-[0-9]+)?"),
             "equip_ids": (5038, r"[1-9][0-9]*(?:-[0-9]+)?"),
             "fairy_ids": (5115, r"[1-9][0-9]*(?:-[0-9]+){0,3}"),
             "sangvis": (5094, r"[1-9][0-9]*"), "commander_uniform": (5083, r"[1-9][0-9]*")}
    parsed = {k: [] for k in specs}
    known = {}
    allowed = set(scalar) | set(pairs) | set(specs) | {"id", "name", "content", "icon"}
    pkg = _package(gem_pay=0)
    for pid in prizes:
        row = _prize_all_row(pid)
        if not row or row["id"] != pid or any(v not in ("", "0", 0)
                                              for k, v in row.items() if k not in allowed):
            raise ValueError("unsupported career prize")
        if not any(row[k] not in ("", "0", 0) for k in (*scalar, *pairs, *specs)):
            raise ValueError("empty career prize")
        for k in scalar:
            if not re.fullmatch(r"[0-9]+", str(row[k])):
                raise ValueError("invalid prize amount")
            pkg[k] += int(row[k])
        for k, amounts in pairs.items():
            for part in entries(row[k], r"[1-9][0-9]*-[1-9][0-9]*"):
                i, n = map(int, part.split("-"))
                amounts[i] = amounts.get(i, 0) + n
        for k, (table, pattern) in specs.items():
            for part in entries(row[k], pattern):
                args = tuple(map(int, part.split("-")))
                if table not in known:
                    known[table] = {r[0] for r in _stc_zip_rows(table)}
                if args[0] not in known[table]:
                    raise ValueError("unknown career reward")
                parsed[k].append(args)

    for k, amounts in pairs.items():
        pkg[k] = ",".join("%d-%d" % pair for pair in amounts.items())
    guns, eqs = parsed["gun_id"], parsed["equip_ids"]
    if any(len(a) > 1 and (a[1] > 100 or not 1 <= a[3] <= 10 or a[4] > 10) for a in guns):
        raise ValueError("invalid gun reward")
    if any(len(a) > 1 and a[1] > 10000 for a in eqs):
        raise ValueError("invalid equip reward")
    if any((len(a) >= 3 and not 1 <= a[2] <= FAIRY_LV_MAX) or
           (len(a) == 4 and not 1 <= a[3] <= 10) for a in parsed["fairy_ids"]):
        raise ValueError("invalid fairy reward")
    pkg["gun_id"] = [a[0] for a in guns]
    pkg["equip_ids"] = [a[0] for a in eqs]
    pkg["fairy_ids"] = ["-".join(map(str, a)) for a in parsed["fairy_ids"]]
    pkg["sangvis"] = ",".join(str(a[0]) for a in parsed["sangvis"])
    owned = {int(r["commander_uniform_id"]) for r in d.get("commander_uniform_info", [])}
    pkg["commander_uniform"] = [{"commander_uniform_id": a[0]}
                                for a in parsed["commander_uniform"] if a[0] not in owned]
    if not any(pkg.values()):
        raise ValueError("no new assets")
    # 两个旧构造器遇到错误容器会清空旧表，必须在发奖前拦截。
    for k, field in (("equip_ids", "equip_with_user_info"), ("fairy_ids", "fairy_with_user_info")):
        if pkg[k] and not isinstance(d.get(field, {}), dict):
            raise ValueError("invalid inventory")
    _grant_present(d, pkg, selected=True)
    if guns:
        steps = {int(r["lv"]): int(r["exp"]) for r in _stc_rows("gun_exp_info")}
        for args, out, gun in zip(guns, pkg["guns"], d["gun_with_user_info"][-len(guns):], strict=True):
            if len(args) == 1:
                continue
            _, level, links, skill1, skill2 = args
            xp = sum(steps[i] for i in range(1, level))
            gun.update(gun_level=str(level), gun_exp=str(xp), number=str(links),
                       skill1=str(skill1), skill2=str(skill2))
            gun["life"] = str(_gun_max_hp(gun))
            out.update(gun_level=level, gun_exp=xp, number=links, skill1=skill1,
                       skill2=skill2, life=int(gun["life"]))
    for args, out in zip(eqs, pkg.get("equips", []), strict=True):
        if len(args) == 2:
            # 5038 的属性按万分比校准。14 的 max_level=0，10000 不能当作强化经验。
            eq = d["equip_with_user_info"][str(out["id"])]
            for k, (lo, hi) in _equip_roll_spec(args[0]).items():
                if hi > lo:
                    eq[k] = str(args[1])
                    out[k] = args[1]
    for args, out in zip(parsed["fairy_ids"], pkg.get("fairys", []), strict=True):
        fairy = d["fairy_with_user_info"][str(out["fairy_with_user_id"])]
        out.update(fairy_lv=int(fairy["fairy_lv"]), skill_lv=int(fairy["skill_lv"]))
        if len(args) == 4 and out["skill_lv"] != args[3]:
            raise ValueError("incomplete fairy reward")
    return pkg


def _grant_prize_assets(d, pkg, *, selected=False):
    """直接发奖的确定资产交给同一落账路径。

    bp_pay 已由 _grant_package 的 add_res 计入，这里不再重复累加；
    重装组件由 PR5 的 _grant_package 逐 id 建行并回写 vehicle_component_list。
    """
    _grant_package(d, pkg, selected=selected)
    return pkg


def _gun_collect_add(d, gun_id):
    """把 gun_id 并入 user_info.gun_collect（**曾经拥有**口径，只增不减）。

    客户端 UserInfo::CalculateGunCollectRate(0x377e5e8) 按 ',' 拆串逐个
    Convert.ToInt32 查 5005；GunDevelopLog::get_isCollect(0x2425b1c) 也读
    同一集合。移除/退役/合成消耗人形不得从收集串删除。
    返回是否真的新增。
    """
    try:
        gid = int(gun_id)
    except (TypeError, ValueError):
        return False
    if gid <= 0:
        return False
    ids, seen = _gun_collect_ids(d)
    if str(gid) in seen:
        return False
    ids.append(str(gid))
    state.ui(d)[GUN_COLLECT_KEY] = ",".join(ids)
    return True


def _auto_lock_enabled(d):
    """Index/gameSetting 落 JSON 串，兼容已解码的设置，缺键或坏值不推断默认值。"""
    record = d.get("user_game_setting")
    settings = record.get("settings") if isinstance(record, dict) else None
    if isinstance(settings, str):
        try:
            settings = json.loads(settings)
        except ValueError:
            return False
    return isinstance(settings, dict) and settings.get("autoLock") is True


def _grant_gun(d, gun_id):
    """只为奖励新行判首获。图鉴保留退役记录，旧档还要看追加前的库存。"""
    rows = state.rows_list(d, "gun_with_user_info")
    gun = _new_gun_row(d, gun_id)
    if (_gun_collect_add(d, gun_id) and _auto_lock_enabled(d)
            and not any(_mi_int(r, "gun_id") == gun_id for r in rows)):
        gun["is_locked"] = "1"
    rows.append(gun)
    return gun


def _package_gun(row):
    """与开箱的 506 GetPackage 数值字段一致，不下发登录行的用户字段。"""
    keys = ("gun_id", "gun_level", "gun_exp", "number", "skill1",
            "life", "pow", "hit", "dodge", "rate")
    return {"gun_with_user_id": int(row["id"]), **{k: int(row[k]) for k in keys}}


def _gun_max_hp(gun):
    import fixcost
    value = fixcost.max_life(_mi_int(gun, "gun_id"), _mi_int(gun, "gun_level", 1),
                             _mi_int(gun, "number", 1))
    return value or max(1, _mi_int(gun, "life", 1))


def _adjust_gun_hp(gun, old_max):
    # Preserve missing HP when the level, link count or model changes.
    hp = _mi_int(gun, "life")
    new_max = _gun_max_hp(gun)
    if hp > 0:
        gun["life"] = str(max(1, new_max - max(0, old_max - hp)))


def _gun_growth_cap(gun, key):
    """强化增量上限。缺少可信的成长参数时返回 None，调用方保留素材。"""
    import math
    lv = _mi_int(gun, "gun_level", 1)
    col = {"pow": 21, "rate": 22, "hit": 24, "dodge": 25}[key]
    stat = "power" if key == "pow" else key
    try:
        r = _gun_5005(_mi_int(gun, "gun_id"))
        if not r:
            return None
        growth = _game_config_str(stat + "_grow" + ("_after100" if lv > 100 else ""))
        slope, scale, denom, intercept = map(float, growth.split(","))
        coeff = next(float(t["basic_attribute_" + key]) for t in stc("gun_type_info")
                     if int(t["id"]) == int(r[9]))
        if (not all(map(math.isfinite, (slope, scale, denom, intercept, coeff)))
                or min(scale, denom, coeff) <= 0 or slope < 0):
            return None
        return max(0, math.ceil(((lv - 1) * slope + intercept) * coeff * float(r[col])
                                * float(r[30]) / scale / denom - 1e-9))
    except (OSError, ValueError, TypeError, IndexError, KeyError, StopIteration, OverflowError):
        return None


def _gun_exp_limit(tier, cap_lv):
    """缺档时按同一改造阶段的累计经验兜底。不能跳过空段导致后续档位前移。"""
    from .factory import GUN_EAT_MAX_EXP
    try:
        cap = int(_game_config_str("max_gun_exp").split(",")[tier])
        if cap > 0:
            return cap
    except (ValueError, IndexError):
        pass
    steps = {_mi_int(r, "lv"): _mi_int(r, "exp") for r in _stc_rows("gun_exp_info")
             if isinstance(r, dict)}
    if all(steps.get(lv, 0) > 0 for lv in range(1, cap_lv)):
        return sum(steps[lv] for lv in range(1, cap_lv))
    return GUN_EAT_MAX_EXP


def _advance_gun_exp(gun, gained, d=None):
    """Apply actual XP credit once, respecting MOD caps without trimming legacy XP."""
    from .battle_settle import _gun_level_by_exp, _gun_level_cap
    old = _mi_int(gun, "gun_exp")
    prev = _mi_int(gun, "gun_level", 1)
    tier = min(3, max(0, _mi_int(gun, "if_modification")))
    cap_lv = _gun_level_cap(gun)
    if prev >= cap_lv or int(gained) <= 0:
        return 0
    credited = max(0, min(int(gained), _gun_exp_limit(tier, cap_lv) - old))
    if credited <= 0:
        return 0
    total = old + credited
    lv = max(prev, min(cap_lv, _gun_level_by_exp(total)))
    gun["gun_exp"] = str(total)
    if prev < lv:
        old_max = _gun_max_hp(gun)
        gun["gun_level"] = str(lv)
        _adjust_gun_hp(gun, old_max)
        if d is not None:
            _rb_tick(d, "gun_level_up_count", n=lv - prev)
    return credited


def _new_gun_row(d, gun_id):
    """5005 → 新枪行（Lv1 基础值）。列：r[9]=type r[10]=rank r[11]=建造秒
    r[12]=baseammo r[13]=basemre r[20..25]=life/pow/rate/speed/hit/dodge。"""
    g = _find_5005_row(gun_id, uint_columns=(12, 13))
    life = _gun_max_hp({"gun_id": gun_id, "gun_level": 1, "number": 1, "life": 100})
    # 不调用 state.ui：坏 user_info 不在拒绝/读路径凭空改写；非 dict 按空串
    # user_id，避免 AttributeError → 500（2026-12-22 复核）。
    ui = d.get("user_info") if isinstance(d, dict) else None
    uid = str(ui.get("id") or "") if isinstance(ui, dict) else ""
    return {
        "id": state.next_id(d, "gun_with_user_info"),
        "user_id": uid, "gun_id": str(gun_id),
        "gun_exp": "0", "gun_level": "1", "team_id": "0",
        "if_modification": "0", "location": "0", "position": "0",
        "life": str(life),
        "ammo": str(g[12]) if g else "10",
        "mre": str(g[13]) if g else "10",
        "pow": "0",
        "hit": "0",
        "dodge": "0",
        "rate": "0",
        "skill1": "1", "skill2": "0", "fix_end_time": "0",
        "is_locked": "0", "number": "1",
        "equip1": "0", "equip2": "0", "equip3": "0", "equip4": "0",
        "favor": "500000", "max_favor": "1000000", "favor_toplimit": "1000000",
        "soul_bond": "0", "skin": "0", "can_click": "0",
        "soul_bond_time": "0", "special_effect": "0", "is_collect": "0",
    }


# ------------------------------------------------------- 登录 settle：item id / 好感

def _item_ids_need_repair(d):
    """是否需要修复 item_with_user_info 行 id（坏容器自身也需归一）。

    2026-12-22 复核：旧实现直接迭代 d.get(...) or [] —— 17/True/3.5 等
    非可迭代坏档抛 TypeError（登录链 HTTP 500），dict 只迭代键并静默返回 0。
    list 内缺失/重复 id 或夹杂非 dict 值时需要修复；dict 视为坏容器（需
    归一为 list 并在其中一并修复）；其它非 None 坏值归一为 []；None/缺失不写盘。
    """
    if not isinstance(d, dict):
        return False
    items = d.get("item_with_user_info")
    if isinstance(items, list):
        seen = set()
        for it in items:
            if not isinstance(it, dict):
                return True
            key = state._normalize_item_id(it.get('id'))
            if key is None or key in seen:
                return True
            seen.add(key)
        return False
    return items is not None


class _LoginRepairNotNeeded(Exception):
    """A concurrent login already repaired the current save."""


def _settle_login_repair(needed, repair, note):
    if not needed(state.load()):
        return 0

    def repair_if_needed(d):
        if not needed(d):
            raise _LoginRepairNotNeeded
        return repair(d)

    try:
        return state.mutate(repair_if_needed, note)
    except _LoginRepairNotNeeded:
        return 0


def settle_item_ids_now():
    """登录链：补齐 item_with_user_info 缺失/空/0 id（幂等，无差异不写盘）。

    客户端 GameData.ReadUserInfo 逐行读 id 并 SetItem；缺 id 的行（含
    item 3=快速制造契约）注入失败 → quickDevelop=0。修复规则见
    state.repair_missing_item_ids。返回本次补齐行数。
    """
    n = _settle_login_repair(_item_ids_need_repair, repair_missing_item_ids,
                             "settleItemIds: 补齐 item_with_user_info 缺失 id")
    if n:
        state.log_note("settleItemIds: 补齐 item_with_user_info 缺失 id %d 行" % n)
    return n


GUN_FAVOR_MIGRATE = "500000"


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


def settle_gun_favor(d):
    """旧档普通枪行好感迁移：favor 缺失/0 → 500000（50 心）。幂等。

    坏容器（dict/标量）按 _wish_rows_writable 口径归一为 list：dict 保留其
    中 dict 行，其它坏值丢弃；非 None 坏容器留痕；非 dict 行跳过。
    """
    rows = d.get("gun_with_user_info")
    if not isinstance(rows, list):
        src = rows
        if isinstance(rows, dict):
            rows = [v for v in rows.values() if isinstance(v, dict)]
        else:
            rows = []
        d["gun_with_user_info"] = rows
        if src is not None:
            state.log_note("gun_with_user_info=%s 坏档已归一为 list（%d 行）"
                           % (type(src).__name__, len(rows)))
    n = 0
    for row in rows:
        if not isinstance(row, dict):
            continue
        if _gun_favor_needs_migration(row.get("favor")):
            row["favor"] = GUN_FAVOR_MIGRATE
            n += 1
    return n


def _gun_favor_need_repair(d):
    rows = d.get("gun_with_user_info") if isinstance(d, dict) else None
    if isinstance(rows, list):
        return any(isinstance(r, dict)
                   and _gun_favor_needs_migration(r.get("favor"))
                   for r in rows)
    return rows is not None  # dict/标量坏容器需要归一


def settle_gun_favor_now():
    """登录链：旧档 gun_with_user_info 好感迁移（无差异不写盘）。

    坏容器（非 list，如 17/True/3.5/dict）不得抛 TypeError/AttributeError；
    dict 归一为 list（保留 dict 行）并迁移其中好感，标量坏值归一为 [] 留痕。
    """
    n = _settle_login_repair(_gun_favor_need_repair, settle_gun_favor,
                             "settleGunFavor: 检查旧档人形好感与行容器")
    if n:
        state.log_note("settleGunFavor: 迁移 %d 行人形 favor -> 500000" % n)
    return n


def _impulse_cfg(l1):
    """从脉冲反应堆（establish_type 901）行读（周期秒, 上限）。

    容错（2026-10-12 复核 G-S7）：parameter_1 两段都 > 0 **也不够**——'1:5' 会算出
    period=0，settle_impulse 随后整除 0（登录路径每次 500）；parameter_2 为负是
    truthy，会把上限变负、604 恢复永久冻结。所以两处都做「结果必须 > 0」的校验，
    不合法就保留兜底值（IMPULSE_PERIOD/IMPULSE_MAX）。"""
    period, cap = IMPULSE_PERIOD, IMPULSE_MAX
    if not isinstance(l1, dict):
        return period, cap
    houses = l1.get("outhouse_establish_info")
    if isinstance(houses, dict):
        houses = list(houses.values())
    elif not isinstance(houses, list):
        houses = []
    for r in houses:
        if not isinstance(r, dict):
            continue
        if str(r.get("establish_type")) != "901":
            continue
        try:
            p1 = str(r.get("parameter_1") or "").split(":")
            if len(p1) == 2:
                a, b = int(p1[0]), int(p1[1])
                if a > 0 and b > 0 and a // b > 0:
                    period = a // b
        except (TypeError, ValueError):
            pass
        try:
            v = int(r.get("parameter_2") or 0)
            if v > 0:
                cap = v
        except (TypeError, ValueError):
            pass
        break
    return period, cap


def settle_impulse(l1):
    """结算脉冲产出：按 last_recover_time 补枚数（封顶），返回本次补到的枚数。

    坏容器（17/True/3.5/str/dict）不得抛 TypeError/AttributeError：dict 坏容器
    保留其中 dict 行并归一为 list，标量坏值归一为 []，非 None 坏容器留痕；
    列表中的非 dict 行跳过（2026-12-22 复核）。
    """
    if not isinstance(l1, dict):
        return 0
    now = state.now()
    period, cap = _impulse_cfg(l1)
    if period <= 0:          # 兜底后仍不合法：放弃本次结算（绝不做除零）
        return 0
    items = l1.get("item_with_user_info")
    if not isinstance(items, list):
        src = items
        if isinstance(items, dict):
            items = [v for v in items.values() if isinstance(v, dict)]
        else:
            items = []
        l1["item_with_user_info"] = items
        if src is not None:
            state.log_note("item_with_user_info=%s 坏档已归一为 list（%d 行）"
                           % (type(src).__name__, len(items)))
    for it in items:
        if not isinstance(it, dict):
            continue
        if str(it.get("item_id")) != IMPULSE_ITEM:
            continue
        try:
            base = int(it.get("last_recover_time") or 0)
            cur = int(it.get("number") or 0)
        except (TypeError, ValueError):
            return 0
        # 自愈①：存量 604 可能高于上限（旧版无封顶 / 手工改档），先写回 cap，
        # 否则 add 恒为 0、客户端一直显示超上限的数字。
        if cur > cap:
            cur = cap
            it["number"] = str(cap)
        # 自愈②：假时钟残留（last_recover_time 在未来）会让 now-base 为负、
        # 恢复永久冻结；把相位重置到 now（本次结算 0 枚，下个周期再产）。
        if base > now:
            base = now
            it["last_recover_time"] = str(now)
        if base <= 0:
            it["last_recover_time"] = str(now)
            return 0
        periods = (now - base) // period
        if periods <= 0:
            return 0
        add = min(periods, max(0, cap - cur))
        if add:
            it["number"] = str(cur + add)
        # 相位保留：计时推进到最近一个产出点，客户端的倒计时连续不重置
        it["last_recover_time"] = str(base + periods * period)
        return add
    return 0


def _impulse_due(l1):
    """预检：是否存在到点/待自愈的 604 行，或 item_with_user_info 为待归一坏容器。

    坏容器口径同 _item_ids_need_repair：None/缺失不写盘（返回 False）；dict/
    标量坏容器返回 True 让 settle_impulse 归一为 list 并留痕；非 dict 行跳过。
    """
    if not isinstance(l1, dict):
        return False
    now = state.now()
    period, cap = _impulse_cfg(l1)
    if period <= 0:          # 同上：不合法就别把登录结算引向除零
        return False
    raw = l1.get("item_with_user_info")
    if raw is None:
        return False
    if not isinstance(raw, list):
        return True
    for it in raw:
        if not isinstance(it, dict):
            continue
        if str(it.get("item_id")) != IMPULSE_ITEM:
            continue
        try:
            base = int(it.get("last_recover_time") or 0)
            cur = int(it.get("number") or 0)
        except (TypeError, ValueError):
            return False
        # 自愈也必须能触发写盘：settle_impulse 里「存量超上限写回 cap」「相位在未来
        # 重置到 now」两条修复，若这里只用「cur < cap 且到点」判定，超上限时 cur 恒
        # < cap 为假、时间戳在未来时 now-base 为负，两条自愈永远不会执行（2026-11-06
        # 复核：14 枚是手工改档修出来的，代码路径当时不可达）。先放行这两种异常。
        if cur > cap or base > now:
            return True
        # 正常产出：cur < cap 与 settle_fixes / 603 融合势能（_sangvis_bp_due）同口径：
        # 已到上限就没有可补的，不必触发一次写盘。
        return base > 0 and cur < cap and (now - base) >= period
    return False
