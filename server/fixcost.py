"""人形修复的成本/时长公式（客户端 GF.Battle.Gun 的反编译结果，2026-10-05 实机互验）。

客户端 `GetFixInformation` / `GetFixDuration`（arm64 libil2cpp 0x2c34970 / 0x2c34bbc）
的算法与常数，全部来自静态配置表：

* 满血 `GetMaxLifeByNumber`（0x2c36d04）：
      per  = ceil((life_basic[0] + (level-1)*life_basic[1]) * 类型系数 * ratio_life / life_basic[2])
      max  = per * number          # number = 编制数（L1 gun_with_user_info.number）
  其中 life_basic（<=100 级）= 55,0.555,100；>100 级用 life_basic_after100 = 96.283,0.138,100
  类型系数 = gun_type_info.basic_attribute_life；ratio_life = 5005 表逐枪字段。
  实测互验：9A-91 lv90=550 / Px4 MOD lv115=380 / Px4 MOD lv111=375 / Python lv93=335 /
  G11 lv117=620 / SP9 lv100=1100 / AK-15 MOD lv117=590 —— 7/7 全中。

* 修复成本 `GetFixInformation`（人力/零件）：
      base = 0.5 * (missing/maxLife) * (1 + number)
             * (10 + 40 * ((missing - 0.7*maxLife) / maxLife))       # fix_cost_damage
      mp   = ceil(base * gun_type_info.mp_fix_ratio)
      part = ceil(base * gun_type_info.part_fix_ratio)
  实机弹窗互验：9A-91 lv90 缺 540/550 → 人力 251 / 零件 88（客户端截图）。

* 修复时长 `GetFixDuration`（秒）：
      D = pow(missing/maxLife, 5) * fix_time_ratio * (20 + level)
          * (400 - 35000 / (150 + missing - 0.7*maxLife))             # fix_time_damage
      duration = ceil(ceil(D) * (100 - reduction) / 100)
  实机互验：同一条 9A-91 → 07:57:07 = 28627s。
  （reduction 来自 GetReductionFactorByFunctonSkillID(0x6c)，本环境恒 0。）

表来源：server/data/stc/5005.json（枪表）、gun_type_info.json（类型系数）、
game_config_info.json（fix_* 参数）。表缺失时返回 None，调用方退化为旧近似。
"""
import json
import math
import re
import threading
from pathlib import Path

STC = Path(__file__).resolve().parent / "data" / "stc"
GUN_TABLE = STC / "5005.json"
GUN_COLUMNS = STC / "_5005_columns.json"
TYPE_TABLE = STC / "gun_type_info.json"
CONFIG_TABLE = STC / "game_config_info.json"

# 退化值（表缺失时使用，与旧实现的近似口径一致）
FALLBACK_SEC_PER_LEVEL = 300

_lock = threading.Lock()
_cache = {}


def _positive_id(value, maximum=2147483647):
    if isinstance(value, str) and re.fullmatch(r"[0-9]{1,12}", value):
        value = int(value)
    return value if type(value) is int and 1 <= value <= maximum else None


def _gun_row_index(cols, source):
    if not isinstance(cols, list) or not isinstance(source, list):
        return {}
    try:
        type_col, ratio_col = cols.index("type"), cols.index("ratio_life")
    except ValueError:
        return {}
    rows = {}
    for row in source:
        if not isinstance(row, (list, tuple)) or len(row) <= max(type_col, ratio_col):
            continue
        gun_id = _positive_id(row[0])
        kind = _positive_id(row[type_col], maximum=6)
        ratio = row[ratio_col]
        try:
            valid_ratio = not isinstance(ratio, bool) and 0 < float(ratio) <= 2147483647
        except (TypeError, ValueError, OverflowError):
            valid_ratio = False
        if gun_id is not None and kind is not None and valid_ratio:
            rows[gun_id] = dict(zip(cols, row))
    return rows


def _load():
    """惰性装载三张表；失败返回 None（调用方退化）。"""
    with _lock:
        if _cache:
            return _cache or None
        try:
            gun = json.loads(GUN_TABLE.read_text(encoding="utf-8"))
            cols = gun.get("columns")
            if cols is None:
                cols = json.loads(GUN_COLUMNS.read_text(encoding="utf-8"))
            rows = _gun_row_index(cols, gun["rows"])
            types = {int(t["id"]): t
                     for t in json.loads(TYPE_TABLE.read_text(encoding="utf-8"))}
            cfg = {}
            for row in json.loads(CONFIG_TABLE.read_text(encoding="utf-8")):
                cfg[row["parameter_name"]] = row["parameter_value"]
        except (OSError, ValueError, KeyError, TypeError):
            _cache.clear()
            return None
        _cache.update({"guns": rows, "types": types, "cfg": cfg})
        return _cache


def _floats(cfg, name, default):
    v = cfg.get(name)
    if not v:
        return default
    try:
        return [float(x) for x in v.split(",")]
    except ValueError:
        return default


def gun_type_of(gun_id):
    d = _load()
    if not d:
        return None
    row = d["guns"].get(int(gun_id))
    if not row:
        return None
    return int(row.get("type") or 0)


def max_life(gun_id, level, number):
    """客户端 GF.Battle.Gun::GetMaxLifeByNumber 的等价实现。"""
    d = _load()
    if not d:
        return None
    row = d["guns"].get(int(gun_id))
    ty = d["types"].get(int(row.get("type") or 0)) if row else None
    if not row or not ty:
        return None
    cfg = d["cfg"]
    try:
        level = int(level)
        number = max(1, int(number))
        if level > 100:
            base, growth, cap = _floats(cfg, "life_basic_after100",
                                        [96.283, 0.138, 100])
        else:
            base, growth, cap = _floats(cfg, "life_basic", [55, 0.555, 100])
        type_ratio = float(ty.get("basic_attribute_life") or 1.0)
        ratio_life = float(row.get("ratio_life") or 100)
        per = math.ceil((base + (level - 1) * growth) * type_ratio
                        * ratio_life / cap)
        return per * number
    except (TypeError, ValueError, ZeroDivisionError):
        return None


def fix_cost(gun_id, level, number, life):
    """(人力, 零件)；表缺失/参数异常返回 None。"""
    d = _load()
    if not d:
        return None
    ml = max_life(gun_id, level, number)
    ty = d["types"].get(gun_type_of(gun_id) or 0)
    if not ml or not ty:
        return None
    try:
        life = int(life)
        number = max(1, int(number))
        missing = ml - life
        if missing <= 0:
            return (0, 0)
        c = _floats(d["cfg"], "fix_cost_damage", [0.5, 1, 10, 0.7, 40])
        r = missing / ml
        base = (c[0] * r * (c[1] + number)
                * (c[2] + c[4] * ((missing - c[3] * ml) / ml)))
        # 线性项 (10+40*(r-0.7)) 在 r<0.45 时为负——客户端不显示负消耗，截 0
        mp = max(0, math.ceil(base * float(ty.get("mp_fix_ratio") or 0)))
        part = max(0, math.ceil(base * float(ty.get("part_fix_ratio") or 0)))
        return (mp, part)
    except (TypeError, ValueError, ZeroDivisionError, IndexError):
        return None


def fix_duration(gun_id, level, life, number, reduction=0):
    """修复时长（秒）；表缺失返回 None（调用方退化为等级近似）。"""
    d = _load()
    if not d:
        return None
    ml = max_life(gun_id, level, number)
    ty = d["types"].get(gun_type_of(gun_id) or 0)
    if not ml or not ty:
        return None
    try:
        life = int(life)
        missing = ml - life
        if missing <= 0:
            return 0
        t = _floats(d["cfg"], "fix_time_damage",
                    [20, 5, 400, 35000, 0.7, 150])
        ratio = float(ty.get("fix_time_ratio") or 1.0)
        dd = ((missing / ml) ** t[1]) * ratio * (t[0] + int(level)) \
            * (t[2] - t[3] / (t[5] + missing - t[4] * ml))
        sec = math.ceil(math.ceil(dd) * (100 - float(reduction)) / 100.0)
        return max(1, sec)
    except (TypeError, ValueError, ZeroDivisionError, IndexError):
        return None


def fallback_duration(level):
    """表不可用时的旧近似（等级线性）。"""
    return max(60, int(level) * FALLBACK_SEC_PER_LEVEL)
