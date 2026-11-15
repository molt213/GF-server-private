#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""生成 server/data/mission_reward_tiers.json（活动关奖励档位表）。

数据源（全部是服务端仓库内的静态数据，不读网络；路径为固定字面量）：
  · data/stc/5016.json            StcMission，列 70 = mapped_mission_id
  · data/stc/mission_event_prize_info.json
        活动关奖励行（list of dict；mission_id / prize_id 都是字符串）
  · data/cdn/android3060/7e2f43c11be5882912e64c4708df74aeassettexttable.ab
        UnityPy TextAsset 'mission'，每行 "mission-<id>,<中文名>"

分组口径：5016 里 mapped_mission_id 非空且非 0 的行属于同一活动组（group），
组内 tier：
    · 本地化名含 "UX" → 2
    · 本地化名含 "EX" → 1
    · 其它            → 0
名称缺失/为空时按「组内 difficulty 排名」兜底：难度最高的成员 = min(2, n-1)，
次高 = 1（n>=3 时），其余 = 0。名称正常情况下都存在，兜底只作防御。

输出：
  {"by_mission": {mid: {"group", "tier", "prize_id", "name"}},
   "groups": {group: [mid, ...]}}
"""
import json
import sys
from pathlib import Path

TABLE_5016 = Path(
    r"D:\claude\gf\gfserver\server\data\stc\5016.json")
TABLE_META = Path(
    r"D:\claude\gf\gfserver\server\data\stc\_table_meta.json")
TABLE_PRIZE = Path(
    r"D:\claude\gf\gfserver\server\data\stc"
    r"\mission_event_prize_info.json")
TEXT_AB = Path(
    r"D:\claude\gf\gfserver\server\data\cdn\android3060"
    r"\7e2f43c11be5882912e64c4708df74aeassettexttable.ab")
OUT_FILE = Path(
    r"D:\claude\gf\gfserver\server\data\mission_reward_tiers.json")
OUT_TMP = Path(
    r"D:\claude\gf\gfserver\server\data\mission_reward_tiers.json.tmp")

# _table_meta.json 的 5016 列名；缺 meta 时用固定下标（与当前表一致）。
FALLBACK_COLS = {0: "id", 6: "if_emergency", 9: "name", 10: "difficulty",
                 70: "mapped_mission_id"}


def _cols():
    try:
        meta = json.loads(TABLE_META.read_text(encoding="utf-8"))
        cols = meta["5016"]["columns"]
    except (OSError, KeyError, ValueError):
        return dict(FALLBACK_COLS)
    return {i: name for i, name in enumerate(cols)}


def _read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _mission_names(path):
    """TextAsset 'mission' → {本地化 key: 中文名}。"""
    import UnityPy
    env = UnityPy.load(str(path))
    for obj in env.objects:
        if obj.type.name != "TextAsset":
            continue
        data = obj.read()
        name = getattr(data, "m_Name", None) or getattr(data, "name", "")
        if name != "mission":
            continue
        script = getattr(data, "m_Script", None)
        if script is None:
            script = getattr(data, "script", "")
        if isinstance(script, bytes):
            script = script.decode("utf-8-sig")
        table = {}
        for line in str(script).replace("\r\n", "\n").split("\n"):
            line = line.strip("\ufeff").strip()
            if not line:
                continue
            key, _sep, text = line.partition(",")
            table[key.strip()] = text
        return table
    raise SystemExit("TextAsset 'mission' not found: %s" % path)


def _tier_by_name(name):
    upper = str(name or "").upper()
    if "UX" in upper:
        return 2
    if "EX" in upper:
        return 1
    return 0


def _rank_tiers(rows, cols):
    """名称缺失时的组内 difficulty 排名兜底 → {mid: tier}。"""
    inv = {v: k for k, v in cols.items()}
    id_i = inv.get("id", 0)
    diff_i = inv.get("difficulty", 10)

    def diff_of(row):
        try:
            return float(row[diff_i] or 0)
        except (TypeError, ValueError):
            return 0.0

    ordered = sorted(rows, key=diff_of)
    tiers = {}
    n = len(ordered)
    for idx, row in enumerate(ordered):
        rank = n - 1 - idx            # 0 = 最低难度
        tiers[str(int(row[id_i]))] = min(2, rank)
    return tiers


def main(argv=None):
    cols = _cols()
    inv = {v: k for k, v in cols.items()}
    id_i = inv.get("id", 0)
    name_i = inv.get("name", 9)
    mapped_i = inv.get("mapped_mission_id", 70)

    rows = _read_json(TABLE_5016)["rows"]
    groups = {}
    for row in rows:
        try:
            mapped = str(row[mapped_i] if mapped_i < len(row) else "")
        except (IndexError, TypeError):
            continue
        if mapped in ("", "0", "None"):
            continue
        groups.setdefault(mapped.strip(), []).append(row)

    names = _mission_names(TEXT_AB)
    prizes = {}
    for item in _read_json(TABLE_PRIZE):
        if not isinstance(item, dict):
            continue
        mid = str(item.get("mission_id") or "").strip()
        if mid:
            prizes[mid] = str(item.get("prize_id") or "").strip()

    by_mission = {}
    out_groups = {}
    name_missing = 0
    for group, members in groups.items():
        mids = sorted({str(int(r[id_i])) for r in members}, key=int)
        out_groups[group] = mids
        # 名称缺失的成员先收集，再按组内 difficulty 排名兜底。
        missing_rows = []
        for row in members:
            mid = str(int(row[id_i]))
            key = str(row[name_i] if name_i < len(row) else "").strip()
            name = names.get(key) or ""
            if not name:
                name_missing += 1
                missing_rows.append(row)
                continue
            by_mission[mid] = {
                "group": group,
                "tier": _tier_by_name(name),
                "prize_id": prizes.get(mid, ""),
                "name": name,
            }
        if missing_rows:
            rank = _rank_tiers(missing_rows, cols)
            for row in missing_rows:
                mid = str(int(row[id_i]))
                by_mission[mid] = {
                    "group": group,
                    "tier": rank.get(mid, 0),
                    "prize_id": prizes.get(mid, ""),
                    "name": "",
                }

    # 排序输出，diff 友好；by_mission / groups 以数值升序。
    by_mission = {k: by_mission[k] for k in sorted(by_mission, key=int)}
    out_groups = {k: out_groups[k] for k in sorted(out_groups, key=int)}
    payload = {"by_mission": by_mission, "groups": out_groups}
    OUT_TMP.write_text(json.dumps(payload, ensure_ascii=False, indent=1),
                       encoding="utf-8")
    OUT_TMP.replace(OUT_FILE)

    tiers = {}
    for item in by_mission.values():
        tiers[item["tier"]] = tiers.get(item["tier"], 0) + 1
    with_prize = sum(1 for item in by_mission.values()
                     if item["prize_id"] not in ("", "0"))
    zero_prize = [mid for mid, item in by_mission.items()
                  if item["prize_id"] == "0"]
    no_prize = [mid for mid, item in by_mission.items() if not item["prize_id"]]
    print("写盘 %s" % OUT_FILE)
    print("5016 分组: %d 组 / %d 关" % (len(out_groups), len(by_mission)))
    print("tier 分布: %s" % json.dumps(tiers, sort_keys=True))
    print("有 prize_id: %d；prize_id=0: %d %s；无 prize 行: %d %s"
          % (with_prize, len(zero_prize), zero_prize,
             len(no_prize), no_prize))
    print("名称缺失(走 difficulty 兜底): %d" % name_missing)
    return 0


if __name__ == "__main__":
    sys.exit(main())
