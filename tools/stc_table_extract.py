"""从 stc_package.zip 直接解析 .stc 表 -> 服务端 data/stc/<name>.json（营地/兵棋组）。

.stc 容器（见 memory gf-stc-static-tables）：
  [u16 表号][u32 payload=size-6][u32 行数][u8 列数][列类型×N]
  [行块目录 (u32 首行ID, u32 块偏移)×M][行数据]
  行区起点 = 目录第一项的偏移；列型 05=int32 08=int32变体 09=float32 01=bool 0B=string
  字符串 = [enc u8][len u16][utf8]

列名来源：`port/out/typed_inventory.v2.tsv`（M1 解密的 global-metadata 字段表，
每行 = 类型名<TAB>字段名<TAB>字段类型<TAB>token，按声明序）。列名只在
「类声明字段的类型序列（int->i string->s float->f bool->b）」与 .stc 头列型串
完全一致时才写入 JSON（fields[:ncols] 前缀匹配；多出的声明字段是包里没有的列，
如 Cmd.StcExplore_mall 声明 11 个字段但表只有 6 列）。

用法（全部绝对路径，CWD 无关）：
  python stc_table_extract.py --scan [--filter Chess]   # 列签名匹配（找表号）
  python stc_table_extract.py --dump 5135 [--rows 5]    # 打印某表头 + 前 N 行
  python stc_table_extract.py --emit                    # 按 MAPPING 落盘
  python stc_table_extract.py --verify                  # 回读已落盘文件 vs zip 重解析
"""
import argparse
import json
import struct
import sys
import zipfile
from pathlib import Path

ZIP_SERVER = Path(r"D:\claude\gf\gfserver\server\data\cdn\stc_package.zip")
ZIP_PORT = Path(r"D:\claude\gf\gfport\port\out\stc\stc_package.zip")
FIELDS_TSV = Path(r"D:\claude\gf\gfport\port\out\typed_inventory.v2.tsv")
OUT_DIR = Path(r"D:\claude\gf\gfserver\server\data\stc")

TYPE_CHAR = {0x05: "i", 0x08: "i", 0x0B: "s", 0x09: "f", 0x01: "b"}
FIELD_CHAR = {"int": "i", "string": "s", "float": "f", "bool": "b"}

# 目标表：out 文件名 -> (类名, [表号], 说明)。多表号 = 同名类多份副本，
# 内容 id 不重叠则合并（union），重叠则按顺序优先并报告冲突。
MAPPING = [
    # ---- 营地（Explore）----
    ("explore_mall",        "StcExplore_mall",        [5028], "6 列（类声明 11 字段，前 6 个是列）"),
    ("explore_area",        "StcExplore_area",        [5052], "iss 候选 8 张，仅 5052 内容是 explore_area-*；5088/5092/5103/5108/5192/5232/5235 经内容排除"),
    ("explore_script",      "StcExplore_script",      [5050], "iis 候选 3 张：5133 内容是 skin_class-*，5053 的 code 列全空；5050 的 sample501 对应 lua 层 sample501.lua（ExploreDrama）"),
    ("explore_affair_client", "StcExplore_affair_client", [5051], ""),
    ("explore_affair_server", "StcExplore_affair_server", [5060], "isss 候选 6 张：5161/5163/5206/5219 经内容排除，5146 是 Chess_game_config"),
    ("explore_item",        "StcExplore_item",        [5054], ""),
    ("explore_time_type",   "StcExplore_time_type",   [5056], ""),
    # ---- 兵棋（Chess）----
    ("chess_gun_type",      "StcChess_gun_type",      [5134], ""),
    ("chess_camp_type",     "StcChess_camp_type",     [5135], ""),
    ("chess_buff",          "StcChess_buff",          [5138], ""),
    ("chess_chip",          "StcChess_chip",          [5139], ""),
    ("chess_chip_target_select", "StcChess_chip_target_select", [5140], ""),
    ("chess_creation_perform", "StcChess_creation_perform", [5141], ""),
    ("chess_enemy",         "StcChess_enemy",         [5142], ""),
    ("chess_skill",         "StcChess_skill",         [5143], ""),
    ("chess_skill_trigger", "StcChess_skill_trigger", [5144], ""),
    ("chess_board_spot",    "StcChess_spot",          [5145], "列=类声明 14 字段；相邻关系在 neighbor"),
    ("chess_game_config",   "StcChess_game_config",   [5146], ""),
    ("chess_map",           "StcChess_map",           [5147], ""),
    ("chess_model",         "StcChess_model",         [5148], ""),
    ("chess_mission",       "StcChess_mission",       [5149], ""),
    ("chess_creation_logic", "StcChess_creation_logic", [5151], ""),
    ("chess_scorelevel",    "StcChess_scorelevel",    [5152], ""),
    ("chess_random_enemy",  "StcChess_random_enemy",  [5153], ""),
    ("chess_random_spot",   "StcChess_random_spot",   [5154], "高置信未 100%（见 remaining）"),
    ("chess_selectframe",   "StcChess_selectframe",   [5155], ""),
    ("chess_seasonevent",   "StcChess_seasonevent",   [5157], ""),
    ("chess_choice_stage",  "StcChess_choice_stage",  [5159], ""),
    ("chess_voice",         "StcChess_voice",         [5164], ""),
    ("chess_gasha_reward",  "StcChess_gasha_reward",  [5179], ""),
]


def out_file(name):
    """out 名字（本文件 MAPPING 写死）白名单校验后定位文件，禁止目录逃逸。"""
    if not name or any(c not in "abcdefghijklmnopqrstuvwxyz0123456789_" for c in name):
        raise ValueError("bad table name: %r" % name)
    p = OUT_DIR / (name + ".json")
    if p.parent.resolve() != OUT_DIR.resolve():
        raise SystemExit("目标目录不符：%s" % p)
    return p


def load_fields():
    """类名 -> [(字段名, 字段类型)]（按声明序，去掉 XLua hotfix 注入字段）。"""
    out = {}
    with FIELDS_TSV.open(encoding="utf-8") as f:
        for line in f:
            if line.startswith("#"):
                continue
            p = line.rstrip("\r\n").split("\t")
            if len(p) < 3:
                continue
            name, fld, ftype = p[0], p[1], p[2]
            if fld.startswith("__Hotfix0_") or fld == "_c__Hotfix0_ctor":
                continue
            out.setdefault(name, []).append((fld, ftype))
    return out


def zip_path():
    if ZIP_SERVER.exists():
        return ZIP_SERVER
    return ZIP_PORT


def entry_index(z):
    idx = {}
    for n in z.namelist():
        base = n.rsplit("/", 1)[-1]
        if base.endswith(".stc") and base[:-4].isdigit():
            idx[int(base[:-4])] = n
    return idx


def parse_stc(z, entry):
    """解析一个 .stc 条目 -> dict(id,nrows,ncols,col_types,rows)。"""
    b = z.read(entry)
    tid, payload, nrows, ncols = struct.unpack_from("<HIIB", b, 0)
    types = list(b[11:11 + ncols])
    ct = "".join(TYPE_CHAR.get(t, "?") for t in types)
    p = 11 + ncols
    first_rowid, first_off = struct.unpack_from("<II", b, p)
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
            return struct.unpack_from("<f", b, off)[0], off + 4
        raise ValueError("unknown col type %02X at %d" % (t, off))

    rows = []
    for blk in range(ndir):
        rid, off = struct.unpack_from("<II", b, p + blk * 8)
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


def col_names(cls, fields, ncols, ct):
    """列名（仅当类型序列前缀匹配时）。返回 (names|None, 说明)。"""
    fs = fields.get(cls) or fields.get("Cmd." + cls) or []
    if len(fs) < ncols:
        return None, "类字段 %d < 列 %d" % (len(fs), ncols)
    sig = "".join(FIELD_CHAR.get(t, "?") for _, t in fs[:ncols])
    if sig != ct:
        return None, "签名不符 fields=%s cols=%s" % (sig, ct)
    names = [f for f, _ in fs[:ncols]]
    extra = len(fs) - ncols
    return names, ("+%d 个声明字段不是本表列" % extra) if extra else ""


def cmd_scan(fields, filt):
    z = zipfile.ZipFile(zip_path())
    hdr = []
    for tid, entry in sorted(entry_index(z).items()):
        b = z.open(entry).read(128)
        if len(b) < 12:
            continue
        _, _, nrows, ncols = struct.unpack_from("<HIIB", b, 0)
        ct = "".join(TYPE_CHAR.get(t, "?") for t in b[11:11 + ncols])
        hdr.append((tid, nrows, ncols, ct))
    for cls in sorted(fields):
        if filt and filt not in cls:
            continue
        if not cls.startswith("Cmd.Stc"):
            continue
        fs = fields[cls]
        sig = "".join(FIELD_CHAR.get(t, "?") for _, t in fs)
        hits = [(t, r, nc) for t, r, nc, ct in hdr if ct == sig]
        if hits:
            print("%-30s sig=%-28s %s" % (cls.split(".")[-1], sig, hits))


def cmd_dump(fields, tid, nrows_show):
    z = zipfile.ZipFile(zip_path())
    idx = entry_index(z)
    t = parse_stc(z, idx[tid])
    print("table %d: rows=%d parsed=%d cols=%d types=%s entry=%s"
          % (t["id"], t["nrows"], len(t["rows"]), t["ncols"], t["col_types"],
             idx[tid]))
    for cls in fields:
        if len(fields[cls]) != t["ncols"]:
            continue          # 只看字段数正好等于列数的类（精确签名）
        names, why = col_names(cls, fields, t["ncols"], t["col_types"])
        if names:
            print("  class=%s columns=%s %s" % (cls, names, why))
    for r in t["rows"][:nrows_show]:
        print("   ", json.dumps(r, ensure_ascii=False))


def build_default_gun(z, idx):
    """从 5146 的 default_gun 行派生（枪种 -> 8 个默认枪 id）对象。

    raw 形如 '1:0,2:0,...,158:0'（48 项 = 6 枪种 × 8 槽，左=枪 id、右=默认值）。
    枪种按 5005（Cmd.StcGun）第 10 列 type 反查，只做分组，不改值。
    """
    cfg = parse_stc(z, idx[5146])["rows"]
    row = [r for r in cfg if r[1] == "default_gun"]
    if not row:
        raise SystemExit("5146 没有 default_gun 行")
    raw = row[0][3]
    gun_type = {}
    for r in parse_stc(z, idx[5005])["rows"]:
        gun_type[r[0]] = r[9]
    by_type = {}
    pairs = []
    for item in raw.split(","):
        left, _, right = item.partition(":")
        gid = int(left)
        pairs.append((gid, int(right)))
        by_type.setdefault(str(gun_type.get(gid, "?")), []).append(gid)
    obj = {"source_table": 5146, "source_row_id": row[0][0],
           "parameter_name": "default_gun", "raw": raw,
           "pairs": [[g, v] for g, v in pairs],
           "by_gun_type": by_type}
    return obj


def emit_default_gun(z, idx):
    """派生表 chess_default_gun.json 落盘。"""
    obj = build_default_gun(z, idx)
    out_file("chess_default_gun").write_text(
        json.dumps(obj, ensure_ascii=False, separators=(", ", ": ")),
        encoding="utf-8")
    print("chess_default_gun   <- 5146.default_gun: %d 项, 枪种 %s"
          % (len(obj["pairs"]), sorted(obj["by_gun_type"])))
    return obj


def cmd_emit(fields):
    z = zipfile.ZipFile(zip_path())
    idx = entry_index(z)
    report = []
    for out, cls, tids, note in MAPPING:
        names = None
        ncols = ct = None
        all_rows = []
        seen = {}
        dup_conflict = 0
        per = []
        for tid in tids:
            t = parse_stc(z, idx[tid])
            per.append("%d:%d行" % (tid, len(t["rows"])))
            if len(t["rows"]) != t["nrows"]:
                raise SystemExit("!! %s 表 %d 解析行数 %d != 头行数 %d"
                                 % (out, tid, len(t["rows"]), t["nrows"]))
            if names is None:
                names, why = col_names(cls, fields, t["ncols"], t["col_types"])
                ct = t["col_types"]
                ncols = t["ncols"]
                if names is None:
                    print("!! %s: 无列名（%s）" % (out, why))
            else:
                if t["ncols"] != ncols or t["col_types"] != ct:
                    print("!! %s: 表 %d 头 (%d 列 %s) 与首个表 (%d 列 %s) 不一致"
                          % (out, tid, t["ncols"], t["col_types"], ncols, ct))
            for r in t["rows"]:
                if len(tids) == 1:
                    all_rows.append(r)      # 单表：原样保留，不做任何去重
                    continue
                key = r[0]
                if key in seen:
                    if seen[key] != r:
                        dup_conflict += 1
                    continue
                seen[key] = r
                all_rows.append(r)
        obj = {"id": tids[0], "class": cls, "source_tables": tids,
               "nrows": len(all_rows), "ncols": ncols, "col_types": ct,
               "rows": all_rows}
        if names:
            obj["columns"] = names
        if note:
            obj["note"] = note
        if dup_conflict:
            obj["dup_id_conflicts"] = dup_conflict
        out_file(out).write_text(
            json.dumps(obj, ensure_ascii=False, separators=(", ", ": ")),
            encoding="utf-8")
        report.append((out, cls, tids, per, len(all_rows), ncols, ct, names,
                       dup_conflict))
    for out, cls, tids, per, n, ncols, ct, names, dc in report:
        print("%-26s %-26s src=%-28s rows=%-6d cols=%-3d %s%s"
              % (out, cls, ",".join(map(str, tids)), n, ncols, ct,
                 " dup=%d" % dc if dc else ""))
        print("      %s -> %s" % (", ".join(per), names or "(无列名)"))
    emit_default_gun(z, idx)


def cmd_verify(fields):
    z = zipfile.ZipFile(zip_path())
    idx = entry_index(z)
    bad = 0
    for out, cls, tids, note in MAPPING:
        obj = json.loads(out_file(out).read_text(encoding="utf-8"))
        raw = []
        for tid in tids:
            raw.extend(parse_stc(z, idx[tid])["rows"])
        if len(tids) == 1:
            ok = (obj["nrows"] == len(raw) and obj["rows"] == raw)
        else:
            ok = obj["nrows"] == len({r[0] for r in raw})
        if not ok:
            bad += 1
        print("%-26s rows=%-6d zip_rows=%-6d %s" % (out, obj["nrows"], len(raw),
                                                    "OK" if ok else "MISMATCH"))
        for r in obj["rows"][:3]:
            print("      ", json.dumps(r, ensure_ascii=False))
    # 派生表 chess_default_gun.json
    ref = json.loads(out_file("chess_default_gun").read_text(encoding="utf-8"))
    raw = build_default_gun(z, idx)
    ok = (ref["raw"] == raw["raw"] and ref["by_gun_type"] == raw["by_gun_type"]
          and len(ref["pairs"]) == 48)
    if not ok:
        bad += 1
    print("%-26s pairs=%d 枪种=%s %s"
          % ("chess_default_gun", len(ref["pairs"]), sorted(ref["by_gun_type"]),
             "OK" if ok else "MISMATCH"))
    print("verify: %d 张不符" % bad)
    return bad


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--scan", action="store_true")
    ap.add_argument("--dump", type=int)
    ap.add_argument("--rows", type=int, default=5)
    ap.add_argument("--emit", action="store_true")
    ap.add_argument("--verify", action="store_true")
    ap.add_argument("--filter", default="")
    args = ap.parse_args()
    fields = load_fields()
    if args.scan:
        cmd_scan(fields, args.filter)
    elif args.dump:
        cmd_dump(fields, args.dump, args.rows)
    elif args.emit:
        cmd_emit(fields)
    elif args.verify:
        sys.exit(1 if cmd_verify(fields) else 0)
    else:
        ap.print_help()


if __name__ == "__main__":
    main()
