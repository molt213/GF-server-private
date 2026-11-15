#!/usr/bin/env python3
"""5016 胜利条件静态门槛（不改任何文件）。

检查项（任务书第 5 条）
  1. 每个可开战非灰域 mission 的 win_spot_id>0 或 win_type 非空；
  2. win_step 为空；
  3. win_type 所有 token 在 5073 存在且 type 受支持；
  4. 使用 1305 的关至少 1 个 enemy_team_id 点位；
  5. 1402 的 N>0，且 turn_limit>0 时 N <= turn_limit；
  6. 5016.json 与 zip 内 5016.stc 全表逐格一致。

额外闸门
  · 与 .pre_winrules.bak 相比只允许改第 16/72/79 列；
  · zip 其它条目解压后字节不变；5016 行块划分不变。

可开战 = map_spots 有该 mission 且点位数 > 0；campaign == -404 排除。
有 map 但无 5016 行的 mission 无法只改单元格，列为 WARN（不计失败）。

用法：python tools/audit_mission_win.py
退出码：0 = 全部通过；1 = 有失败项。
"""
import json
import re
import sys
import zipfile
from collections import Counter
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
ROOT = TOOLS.parent                       # gfserver/
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

import stc_patch  # noqa: E402

TABLE = "5016"
COL_WIN_SPOT = 16
COL_TURN_LIMIT = 27
COL_CAMPAIGN = 4
COL_WIN_TYPE = 72
COL_WIN_STEP = 79
ALLOWED_COLS = {COL_WIN_SPOT, COL_WIN_TYPE, COL_WIN_STEP}
GRAY_ZONE_CAMPAIGN = -404
SUPPORTED_TYPES = {
    1101, 1102, 1103, 1106, 1301, 1303, 1305, 1306,
    1401, 1402, 1404, 2302,
}

STC_JSON = ROOT / "server" / "data" / "stc" / "5016.json"
CONFIG_JSON = ROOT / "server" / "data" / "stc" / "5073.json"
MAPS_JSON = ROOT / "server" / "data" / "map_spots.json"
ZIP = ROOT / "server" / "data" / "cdn" / "stc_package.zip"
BAK_JSON = STC_JSON.with_name(STC_JSON.name + ".pre_winrules.bak")
BAK_ZIP = ZIP.with_name(ZIP.name + ".pre_winrules.bak")


def as_int(value, default=0):
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return default


def first_int(text, default=0):
    m = re.search(r"\d+", str(text or ""))
    return int(m.group(0)) if m else default


def load_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def load_table_rows(path, what):
    table = load_json(path)
    rows = table.get("rows") or []
    by_id = {}
    for row in rows:
        mid = as_int(row[0], -1)
        if mid < 0:
            raise SystemExit("%s 行首列不是 mission id: %r" % (what, row[:1]))
        if mid in by_id:
            raise SystemExit("%s mission id 重复: %s" % (what, mid))
        by_id[mid] = row
    return table, rows, by_id


def enemy_spots(spots):
    return [s for s in spots if as_int(s[4], 0) != 0]


def own_spots(spots):
    return [s for s in spots if as_int(s[1], -1) == 1]


def zip_blocks(path):
    blob = stc_patch.load_table(str(path), TABLE)
    fid, types, blocks = stc_patch.parse_container(blob)
    return fid, types, blocks, blob


def run_audit():
    failures = []
    warnings = []
    stats = Counter()

    table, rows, by_id = load_table_rows(STC_JSON, "5016")
    cfg_table, cfg_rows, cfg = load_table_rows(CONFIG_JSON, "5073")
    maps_raw = load_json(MAPS_JSON)
    maps = {int(k): v for k, v in maps_raw.items()}

    playable = []
    for row in rows:
        mid = as_int(row[0], -1)
        if as_int(row[COL_CAMPAIGN], 0) == GRAY_ZONE_CAMPAIGN:
            stats["skip_gray"] += 1
            continue
        spots = maps.get(mid) or []
        if not spots:
            stats["skip_no_map"] += 1
            continue
        playable.append((row, spots))

    stats["playable_non_gray"] = len(playable)
    stats["directed_edges"] = sum(
        len([t for t in str(s[3]).split(",") if t.strip()])
        for _row, spots in playable for s in spots)
    stats["maps_with_own_spots"] = sum(
        1 for _row, spots in playable if own_spots(spots))

    for row, spots in playable:
        mid = as_int(row[0], -1)
        spot_text = "" if row[COL_WIN_SPOT] is None else str(row[COL_WIN_SPOT]).strip()
        win_type = "" if row[COL_WIN_TYPE] is None else str(row[COL_WIN_TYPE]).strip()
        win_step = "" if row[COL_WIN_STEP] is None else str(row[COL_WIN_STEP]).strip()
        turn_limit = as_int(row[COL_TURN_LIMIT], 0)
        spot_ids = {as_int(s[0], -1) for s in spots}

        # 1. 占点或 win_type 至少一个
        spot_val = 0
        if spot_text:
            if ";" in spot_text:
                failures.append("%s: win_spot_id 仍含 ';': %r"
                                % (mid, spot_text))
            try:
                spot_val = int(spot_text)
            except ValueError:
                failures.append("%s: win_spot_id 不是整数: %r"
                                % (mid, spot_text))
        if spot_val <= 0 and not win_type:
            failures.append("%s: win_spot_id<=0 且 win_type 为空" % mid)
        if spot_val > 0 and spot_val not in spot_ids:
            failures.append("%s: win_spot_id=%d 不在本图点位"
                            % (mid, spot_val))
        if spot_val > 0:
            stats["condition_win_spot"] += 1

        # 2. win_step 必须为空
        if win_step:
            failures.append("%s: win_step 非空: %r" % (mid, win_step))
        else:
            stats["win_step_empty"] += 1

        # 3/4/5. win_type token
        type_hits = Counter()
        if win_type:
            stats["condition_win_type"] += 1
            enemies = enemy_spots(spots)
            for group in win_type.split("|"):
                tokens = [t.strip() for t in group.split(",") if t.strip()]
                if not tokens:
                    failures.append("%s: win_type 含空组: %r"
                                    % (mid, win_type))
                    continue
                for token in tokens:
                    if not token.isdigit():
                        failures.append("%s: win_type token 非数字: %r"
                                        % (mid, token))
                        continue
                    tid = int(token)
                    crow = cfg.get(tid)
                    if not crow:
                        failures.append("%s: win_type token %d 不在 5073"
                                        % (mid, tid))
                        continue
                    ctype = as_int(crow[1], 0)
                    type_hits[ctype] += 1
                    if ctype not in SUPPORTED_TYPES:
                        failures.append("%s: 5073 id=%d type=%d 不受支持"
                                        % (mid, tid, ctype))
                    if ctype == 1305 and not enemies:
                        failures.append("%s: 使用 1305 但本图 0 敌人点位"
                                        % mid)
                    if ctype == 1402:
                        need = first_int(crow[2], 0)
                        if need <= 0:
                            failures.append("%s: 5073 id=%d 1402 N=%d 非法"
                                            % (mid, tid, need))
                        elif turn_limit > 0 and need > turn_limit:
                            failures.append(
                                "%s: 1402 N=%d > turn_limit=%d"
                                % (mid, need, turn_limit))
        if type_hits.get(1305):
            stats["win_type_1305"] += 1
        elif type_hits.get(1402):
            stats["win_type_1402"] += 1
        elif win_type:
            stats["win_type_other"] += 1

    # 6. zip vs JSON 逐格
    fid, types, blocks, _blob = zip_blocks(ZIP)
    if fid != int(TABLE):
        failures.append("zip 5016 表号=%s" % fid)
    if len(types) != 95:
        failures.append("zip 5016 列数=%d" % len(types))
    zip_rows = {}
    for _first, block_rows in blocks:
        for row in block_rows:
            zip_rows[as_int(row[0], -1)] = row
    stats["zip_rows"] = len(zip_rows)
    stats["zip_cols"] = len(types)
    stats["cells_compared"] = len(rows) * 95
    if len(zip_rows) != len(rows):
        failures.append("zip 5016 行数=%d != JSON %d"
                        % (len(zip_rows), len(rows)))
    mismatches = 0
    for row in rows:
        mid = as_int(row[0], -1)
        zrow = zip_rows.get(mid)
        if zrow is None:
            failures.append("zip 5016 缺行: %s" % mid)
            continue
        for col in range(95):
            if zrow[col] != row[col]:
                mismatches += 1
                if mismatches <= 10:
                    failures.append(
                        "zip/JSON 不一致 mission=%s col=%d zip=%r json=%r"
                        % (mid, col, zrow[col], row[col]))
    stats["cells_mismatched"] = mismatches
    if mismatches:
        failures.append("zip/JSON 共 %d 格不一致" % mismatches)

    # 额外：备份对比（只允许 16/72/79 变化）
    if BAK_JSON.exists():
        _btable, brows, bby = load_table_rows(BAK_JSON, "5016.bak")
        if len(brows) != len(rows):
            failures.append("备份 5016 行数=%d != 当前 %d"
                            % (len(brows), len(rows)))
        changed_cols = Counter()
        other_diffs = 0
        for mid, brow in bby.items():
            row = by_id.get(mid)
            if row is None:
                failures.append("备份有而当前缺行: %s" % mid)
                continue
            for col in range(95):
                if brow[col] != row[col]:
                    changed_cols[col] += 1
                    if col not in ALLOWED_COLS:
                        other_diffs += 1
                        if other_diffs <= 10:
                            failures.append(
                                "备份对比：mission=%s 非允许列 col=%d "
                                "%r -> %r" % (mid, col, brow[col], row[col]))
        stats["backup_changed_cols"] = dict(changed_cols)
        stats["backup_other_col_diffs"] = other_diffs
        if other_diffs:
            failures.append("备份对比：%d 个非 16/72/79 单元格被改"
                            % other_diffs)
    else:
        warnings.append("备份 %s 不存在，跳过「只改 16/72/79」对比"
                        % BAK_JSON)

    if BAK_ZIP.exists():
        bfid, btypes, bblocks, _bblob = zip_blocks(BAK_ZIP)
        layout_a = [(first, len(rws)) for first, rws in bblocks]
        layout_b = [(first, len(rws)) for first, rws in blocks]
        if layout_a != layout_b:
            failures.append("5016 行块划分与备份不同")
        if btypes != types:
            failures.append("5016 列型与备份不同")
        with zipfile.ZipFile(BAK_ZIP) as zba, zipfile.ZipFile(ZIP) as zcur:
            names_a = zba.namelist()
            names_b = zcur.namelist()
            if names_a != names_b:
                failures.append("zip 条目列表与备份不同")
            else:
                same = 0
                for name in names_a:
                    if name == TABLE + ".stc":
                        continue
                    if zba.read(name) != zcur.read(name):
                        failures.append("zip 非 5016 条目字节变化: %s" % name)
                    else:
                        same += 1
                stats["non_5016_entries_same"] = same
    else:
        warnings.append("备份 %s 不存在，跳过 zip 条目/块划分对比"
                        % BAK_ZIP)

    # 有 map 但无 5016 行：无法只改单元格，列 WARN
    map_only = sorted(set(maps) - set(by_id))
    stats["map_only_without_5016"] = len(map_only)
    if map_only:
        warnings.append("有 map 但无 5016 行（未纳入失败判定）：%s"
                        % map_only)

    stats["failures"] = len(failures)
    stats["warnings"] = len(warnings)
    return failures, warnings, dict(stats)


def main():
    failures, warnings, stats = run_audit()
    print("[audit] 可开战非灰域=%d；condition(spot)=%d condition(type)=%d；"
          "1305=%d 1402=%d other=%d"
          % (stats.get("playable_non_gray", 0),
             stats.get("condition_win_spot", 0),
             stats.get("condition_win_type", 0),
             stats.get("win_type_1305", 0),
             stats.get("win_type_1402", 0),
             stats.get("win_type_other", 0)))
    print("[audit] 跳过：无图=%d 灰域=%d；有图无 5016 行=%d"
          % (stats.get("skip_no_map", 0), stats.get("skip_gray", 0),
             stats.get("map_only_without_5016", 0)))
    print("[audit] zip/JSON：rows=%d cols=%d cells=%d mismatched=%d"
          % (stats.get("zip_rows", 0), stats.get("zip_cols", 0),
             stats.get("cells_compared", 0),
             stats.get("cells_mismatched", 0)))
    print("[audit] 备份列改动：%s；非允许列差异=%d；其它 zip 条目相同=%d"
          % (stats.get("backup_changed_cols", {}),
             stats.get("backup_other_col_diffs", 0),
             stats.get("non_5016_entries_same", 0)))
    for item in warnings:
        print("[audit][WARN] %s" % item)
    for item in failures:
        print("[audit][FAIL] %s" % item)
    print("[audit] %s（failures=%d warnings=%d）"
          % ("PASS" if not failures else "FAIL",
             len(failures), len(warnings)))
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
