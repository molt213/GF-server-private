"""从 port/out/stc/tables2 生成灰域探查（Daily）静态表。

输出（server/data/stc/，全部为 daily_ 前缀，避免与 5xxx 原表混淆）：
  daily_map.json                       5195 StcDaily_map
  daily_map_light.json                 5200 StcDaily_map_light
  daily_map_model.json                 5201 StcDaily_map_model
  daily_mission_group.json             5203 StcDaily_mission_group
  daily_note.json                      5206 StcDaily_note
  daily_gunequip_obtain.json           5207 StcDaily_gunequip_obtain
  daily_map_spot.json                  5208 StcDaily_map_spot
  daily_event.json                     5210 StcDaily_event
  daily_event_option.json              5211 StcDaily_event_option
  daily_mission_difficulty_group.json  5212 StcDaily_mission_difficulty_group
  daily_map_route.json                 5230 StcDaily_map_route
  daily_exmission_group.json           5231 StcDaily_exmission_group

5209 StcDaily_pass 是**空表**（tables2/5209.json nrows=0），不在本脚本范围内：
它由 tools/build_stc_5209.py 从 PC 客户端 5209.stc 重建并顺带写出
daily_pass.json（见 DAILY_CONTRACT.md §10）。

列名口径：DAILY_CONTRACT.md §11（按 Cmd.StcDaily_* 字段序），不采用
tables2 里的 `class_guess`/`colN` 猜测名（5210/5211/5200 的猜测名是错的）。

本脚本只读端口的解析产物，不碰客户端资源包；可重复执行（幂等覆盖）。
用法：
  python tools/gen_daily_tables.py                 # 默认源 ../../port/out/stc/tables2
  python tools/gen_daily_tables.py --src D:/path/tables2 --check
"""
import argparse
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]          # gfserver/
OUT = ROOT / "server" / "data" / "stc"
DEFAULT_SRC = ROOT.parent / "port" / "out" / "stc" / "tables2"

# 表号 → (输出名, 列名)。列名按 Cmd.StcDaily_* 字段序（契约 §11）。
TABLES = {
    5195: ("daily_map", [
        "id", "coordinate", "type", "random", "start", "prize_tag",
        "neighbor", "map_label", "boss"]),
    5200: ("daily_map_light", [
        "id", "season_code", "light_color", "light_pos", "light_dir",
        "light_angle", "light_brightness", "shadow_angle",
        "bright_contrast_ratio", "dark_contrast_ratio",
        "light_tex_brightness", "dir_light_shadow_colorLock",
        "model_tex_color", "state_code", "model_name",
        "dir_light_shadow_colorUnLock"]),
    5201: ("daily_map_model", [
        "id", "type", "difficulty_group", "height_region", "code",
        "icon_deviation"]),
    5203: ("daily_mission_group", [
        "id", "type", "difficulty", "difficulty_group", "state_type",
        "mission_group", "daily_pt"]),
    5206: ("daily_note", ["id", "name", "title", "code"]),
    5207: ("daily_gunequip_obtain", [
        "id", "type", "equip_or_gun_id", "get_type", "is_limit",
        "drop_difficulty"]),
    5208: ("daily_map_spot", [
        "id", "map_id", "spot_id", "spot_type", "sub_type",
        "difficulty_group", "model_code", "model_height"]),
    5210: ("daily_event", [
        "id", "name", "hint", "script", "options", "notes"]),
    5211: ("daily_event_option", [
        "id", "fight_environment_skill_id", "description", "balance_out",
        "round_duration", "battle_duration", "delay"]),
    5212: ("daily_mission_difficulty_group", [
        "id", "name", "recommend_gun_level", "recommend_fairy_level",
        "recommend_fairy_tip", "recommend_fairies", "recommend_squad_level",
        "recommend_squad_tip", "recommend_squads", "recommended_vehicles",
        "recommended_vehicle_tip", "recommended_vehicles_effect",
        "default_effects", "event_effects", "default_bg", "event_bg"]),
    5230: ("daily_map_route", ["map_id", "route", "create_date",
                               "map_label"]),
    5231: ("daily_exmission_group", [
        "id", "mission_id", "state_type", "vehicle_id", "effect",
        "mission_floor"]),
}


def read_source(src, table_id):
    path = src / ("%d.json" % table_id)
    with open(path, encoding="utf-8") as f:
        d = json.load(f)
    rows = d.get("rows") or []
    ncols = int(d.get("ncols") or 0)
    cols = TABLES[table_id][1]
    if ncols != len(cols):
        raise SystemExit("%d: 源表 ncols=%d 与契约列数 %d 不一致"
                         % (table_id, ncols, len(cols)))
    for i, row in enumerate(rows):
        if len(row) != ncols:
            raise SystemExit("%d: 第 %d 行列数 %d != %d"
                             % (table_id, i, len(row), ncols))
    nrows = int(d.get("nrows") or len(rows))
    if nrows != len(rows):
        print("?? %d: 头 nrows=%d 实际行数=%d（按实际行数写出）"
              % (table_id, nrows, len(rows)))
        nrows = len(rows)
    out = {
        "id": table_id,
        "name": TABLES[table_id][0],
        "nrows": nrows,
        "ncols": ncols,
        "col_types": d.get("col_types") or "",
        "class": "Cmd.StcDaily_%s" % (
            "map" if table_id == 5195 else
            "map_light" if table_id == 5200 else
            "map_model" if table_id == 5201 else
            "mission_group" if table_id == 5203 else
            "note" if table_id == 5206 else
            "gunequip_obtain" if table_id == 5207 else
            "map_spot" if table_id == 5208 else
            "event" if table_id == 5210 else
            "event_option" if table_id == 5211 else
            "mission_difficulty_group" if table_id == 5212 else
            "map_route" if table_id == 5230 else
            "exmission_group"),
        "columns": cols,
        "source": "port/out/stc/tables2/%d.json" % table_id,
        "rows": rows,
    }
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description="生成灰域 daily_*.json")
    ap.add_argument("--src", default=str(DEFAULT_SRC), help="tables2 目录")
    ap.add_argument("--out", default=str(OUT), help="输出目录")
    ap.add_argument("--check", action="store_true", help="只校验不写盘")
    args = ap.parse_args(argv)

    src = Path(args.src)
    out = Path(args.out)
    if not src.is_dir():
        raise SystemExit("源目录不存在: %s" % src)
    if not args.check:
        out.mkdir(parents=True, exist_ok=True)

    total = 0
    for table_id in sorted(TABLES):
        t = read_source(src, table_id)
        total += t["nrows"]
        print("%-5d %-32s rows=%-5d cols=%d"
              % (table_id, t["name"], t["nrows"], t["ncols"]))
        if args.check:
            continue
        path = out / (t["name"] + ".json")
        tmp = out / (t["name"] + ".json.tmp")
        tmp.write_text(json.dumps(t, ensure_ascii=False,
                                  separators=(",", ":")), encoding="utf-8")
        os.replace(str(tmp), str(path))
    print("完成：%d 张表 / %d 行%s"
          % (len(TABLES), total, "（check 模式未写盘）" if args.check else ""))


if __name__ == "__main__":
    main()
