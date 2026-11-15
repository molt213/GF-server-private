"""从 data/cdn/stc_package.zip 生成战斗/妖精相关静态表。

输出（server/data/stc/）：
  5030.json  StcSpot_buff_config  8 行
  5031.json  StcSpecial_spot_config 2846 行
  5035.json  StcEnemy_team 16944 行
  5046.json  StcMission_skill 6137 行
  5115.json  StcFairy 54 行

另外生成 server/data/map_spots_extra.json（5002 的额外列，按
mission_id -> spot_id 索引；只保留 special_eft/spot_effect/active_cycle/
forbid_specialspot/map_code/code/ally_team_id/random_get/hostage_info 中有值
的点位）。随机地格（random_get=1）、友军出生点（ally_team_id）与人质点
（hostage_info='hostage_id,hostage_hp'，供 5073 1404 判定）走这里，
map_spots.json 保持 6 列格式不变。

列名说明：
  - 5030/5115 的列名来自反编译字段/既有 handlers.py 的索引口径；
  - 5046 前 15 列来自 MissionSkillCfg 字段序（逆向结果），15 列之后只
    标 colN（未定案，不臆造）；
  - 5031 只用 col33 作为 spot_buff_config_id（值域 0..8 与 5030 id 对齐，
    是推断，未在客户端反汇编中逐字段确认）；
  - 5035 col10=ai / col11=ai_content 为推断（791701/791702 均为 0/空，
    与逆向结果一致）。

.stc 容器解析与 tools/stc_table_extract.py 相同。本脚本只读 APK 资源包
stc_package.zip，不改 APK/PC 资源。
"""
import json
import struct
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ZIP = ROOT / "server" / "data" / "cdn" / "stc_package.zip"
OUT = ROOT / "server" / "data" / "stc"
META = OUT / "_table_meta.json"
MAP_EXTRA = ROOT / "server" / "data" / "map_spots_extra.json"

TYPE_CHAR = {0x05: "i", 0x08: "i", 0x0B: "s", 0x09: "f", 0x01: "b"}

COLUMNS = {
    "5030": ["id", "name", "code", "type", "vision_buff", "no_airborne",
             "grow_enemy_pool", "no_entry"],
    "5035": ["id", "name", "guns", "col3", "enemy_team_pool", "col5",
             "col6", "col7", "col8", "col9", "ai", "ai_content"] +
            ["col%d" % i for i in range(12, 25)],
    "5046": ["id", "name", "code", "description", "introduce",
             "group_id", "level", "item_cose", "start_range",
             "spot_type_condition", "spot_belong_condition",
             "spot_teams_condition", "spot_build_condition",
             "res_begin_cast", "res_after_cast"] +
            ["col%d" % i for i in range(15, 42)],
    "5115": ["id", "name", "code", "description", "introduce", "type",
             "pow", "hit", "dodge", "armor", "critical_harm_rate", "grow",
             "proportion", "skill_id", "quality_exp"] +
            ["col%d" % i for i in range(15, 44)],
}
# 5031：只给 0..14 与 33 命名，其余 colN。col33 的语义是推断。
COLUMNS["5031"] = ["id", "name", "code", "description",
                   "special_spot_config_id", "type", "col6", "col7", "col8",
                   "col9", "col10", "col11", "col12", "col13", "col14"] + \
                  ["col%d" % i for i in range(15, 33)] + \
                  ["spot_buff_config_id", "col34", "col35"]


def parse_stc(z, entry):
    b = z.read(entry)
    tid, _payload, nrows, ncols = struct.unpack_from("<HIIB", b, 0)
    types = list(b[11:11 + ncols])
    ct = "".join(TYPE_CHAR.get(t, "?") for t in types)
    p = 11 + ncols
    _first_rowid, first_off = struct.unpack_from("<II", b, p)
    ndir = (first_off - p) // 8

    def read_val(t, off):
        if t == 0x0B:
            ln = struct.unpack_from("<H", b, off + 1)[0]
            return b[off + 3:off + 3 + ln].decode("utf-8", "replace"), off + 3 + ln
        if t == 0x01:
            return bool(b[off]), off + 1
        if t in (0x05, 0x08):
            return struct.unpack_from("<i", b, off)[0], off + 4
        if t == 0x09:
            return round(struct.unpack_from("<f", b, off)[0], 6), off + 4
        raise ValueError("unknown col type %02X" % t)

    rows = []
    for blk in range(ndir):
        _rid, off = struct.unpack_from("<II", b, p + blk * 8)
        if blk + 1 < ndir:
            end = struct.unpack_from("<I", b, p + (blk + 1) * 8 + 4)[0]
        else:
            end = len(b)
        o = off
        while o < end:
            vals = []
            for t in types:
                v, o = read_val(t, o)
                vals.append(v)
            rows.append(vals)
    return {"id": tid, "nrows": nrows, "ncols": ncols, "col_types": ct,
            "rows": rows}


def write_table(z, idx, table_id):
    table = parse_stc(z, idx[table_id])
    cols = COLUMNS[str(table_id)]
    assert len(cols) == table["ncols"], (table_id, len(cols), table["ncols"])
    table["columns"] = cols
    path = OUT / ("%d.json" % table_id)
    path.write_text(json.dumps(table, ensure_ascii=False, separators=(",", ":")),
                    encoding="utf-8")
    return table


def write_meta(tables):
    meta = json.loads(META.read_text(encoding="utf-8"))
    for tid, table in tables.items():
        meta[str(tid)] = {
            "columns": table["columns"],
            "source": "stc_package.zip",
            "nrows": table["nrows"],
            "note": "tools/gen_mission_battle_tables.py",
        }
    META.write_text(json.dumps(meta, ensure_ascii=False, indent=1),
                    encoding="utf-8")


def write_map_extra(z, idx):
    t = parse_stc(z, idx[5002])
    # 5002 列序（Cmd.StcSpot）：
    # 0 id / 1 mission_id / 3 special_eft / 8 ally_team_id / 10 random_get /
    # 13 active_cycle / 16 map_code / 17 hostage_info / 19 forbid_specialspot /
    # 23 spot_effect / 25 code
    out = {}
    for r in t["rows"]:
        mid = str(r[1])
        sid = str(r[0])
        extra = {}
        for key, col in (("special_eft", 3), ("ally_team_id", 8),
                         ("random_get", 10), ("active_cycle", 13),
                         ("map_code", 16), ("hostage_info", 17),
                         ("forbid_specialspot", 19),
                         ("spot_effect", 23), ("code", 25)):
            v = r[col]
            if key == "random_get":
                # 5002 的 random_get 列是字符串（"0"/"1"）；非 0 才记录。
                try:
                    v = int(v or 0)
                except (TypeError, ValueError):
                    v = 0
            if v in ("", 0, None):
                continue
            extra[key] = v
        # map_code 每个点都有，单独存在时没有信息量；只有其它字段命中才记录。
        if set(extra) <= {"map_code"}:
            continue
        out.setdefault(mid, {})[sid] = extra
    MAP_EXTRA.write_text(
        json.dumps(out, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8")
    return len(out), sum(len(v) for v in out.values())


def write_mission_special(z, idx):
    """5016 第 8 列 → server/data/mission_special.json（旧派生物，仅兜底用）。"""
    t = parse_stc(z, idx[5016])
    out = {}
    for r in t["rows"]:
        try:
            out[str(r[0])] = int(r[8] or 0)
        except (IndexError, TypeError, ValueError):
            out[str(r[0])] = 0
    path = ROOT / "server" / "data" / "mission_special.json"
    path.write_text(json.dumps(out, ensure_ascii=False,
                               separators=(",", ":")), encoding="utf-8")
    return sum(1 for v in out.values() if v == 1), len(out)


def main():
    z = zipfile.ZipFile(ZIP)
    idx = {int(n[:-4]): n for n in z.namelist()
           if n.endswith(".stc") and n[:-4].isdigit()}
    tables = {}
    for tid in (5030, 5031, 5035, 5046, 5115):
        tables[tid] = write_table(z, idx, tid)
        print("%d: rows=%d cols=%d" % (tid, len(tables[tid]["rows"]),
                                       tables[tid]["ncols"]))
    write_meta(tables)
    missions, spots = write_map_extra(z, idx)
    print("map_spots_extra: %d missions / %d spots" % (missions, spots))
    nights, total = write_mission_special(z, idx)
    print("mission_special: %d missions / %d night" % (total, nights))


if __name__ == "__main__":
    main()
