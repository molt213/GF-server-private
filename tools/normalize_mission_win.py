#!/usr/bin/env python3
"""把 5016 的胜利条件归一化成「客户端 + 服务端都能判定」的形态。

范围
  可开战 = server/data/map_spots.json 里有该 mission 且点位数 > 0。
  灰域探查（campaign == -404）有专用结算，整类排除。
  只改 5016 的第 16/72/79 列（win_spot_id / win_type / win_step）。

规则（对应任务书 1a-1f）
  a. win_spot_id 含 ';' → 取第一个非 0 整数写回；不在本图点位列 → 0。
     非 ';' 的单值也做同样的「是否在本图点位」校验：不可用 → 0。
     （不校验就会留下客户端永远走不到的占点目标，win_type 仍会被
      useWinSpot 分支挡掉；这是规则 a/d 的必要补全。）
  b. win_step 一律清空（客户端 useWinStep=true 会跳过 win_type）。
  c. win_type 按 '|' 分组、',' 取与；只保留所有 token 都在 5073、
     且 type ∈ SUPPORTED 的组。另外剔除两类被静态门槛（audit）判死的组：
       · 1305（全灭敌人）但本图 0 个 enemy_team_id 点位；
       · 1402（坚持 N 回合）且 turn_limit>0 时 N > turn_limit。
  d. 有可用 win_spot_id（>0 且在本图点位表）→ 保留占点，win_type 清空。
  e. 否则 win_type 仍空 → 兜底：
       · 有敌人且全部可从 belong==1 点位沿 route（有向）BFS 到达 → '3'（1305）；
       · 其它（有敌人但不可达 / 0 敌人）→ 1402：
           turn_limit == 1 → 58000502（args=1）
           否则            → 13501（args=2）
  f. lose_type 与其它列不改。

写盘
  · server/data/stc/5016.json               原子替换
  · server/data/cdn/stc_package.zip 内 5016.stc（复用 tools/stc_patch.py）
  · server/data/cdn/stc_version.json        SHA-256(新 zip)[:32]
  · 备份 *.pre_winrules.bak（已存在则不覆盖，保留首次改前状态）

用法
  python tools/normalize_mission_win.py --dry-run
  python tools/normalize_mission_win.py --apply
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import sys
import time
from collections import Counter, deque
from pathlib import Path

# 所有路径都固定在 gfserver/ 内；本工具不接受任意路径参数。
TOOLS = Path(__file__).resolve().parent
ROOT = TOOLS.parent                       # gfserver/
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

import stc_patch  # noqa: E402


def _inside(path):
    """规范化并确认 path 在 ROOT 内（防路径穿越）。"""
    path = Path(path).resolve()
    root = Path(ROOT).resolve()
    if not (path == root or path.is_relative_to(root)):
        raise SystemExit("path outside allowed root: %s" % path)
    return path


STC_JSON = _inside(ROOT / "server" / "data" / "stc" / "5016.json")
CONFIG_JSON = _inside(ROOT / "server" / "data" / "stc" / "5073.json")
MAPS_JSON = _inside(ROOT / "server" / "data" / "map_spots.json")
ZIP = _inside(ROOT / "server" / "data" / "cdn" / "stc_package.zip")
VERSION_JSON = _inside(ROOT / "server" / "data" / "cdn" / "stc_version.json")
BAK_JSON = _inside(STC_JSON.with_name(STC_JSON.name + ".pre_winrules.bak"))
BAK_ZIP = _inside(ZIP.with_name(ZIP.name + ".pre_winrules.bak"))

TABLE = "5016"
COL_WIN_SPOT = 16
COL_TURN_LIMIT = 27
COL_CAMPAIGN = 4
COL_NAME = 9
COL_WIN_TYPE = 72
COL_WIN_STEP = 79
COL_LOSE_TYPE = 83
ALLOWED_COLS = (COL_WIN_SPOT, COL_WIN_TYPE, COL_WIN_STEP)

SUPPORTED_TYPES = {
    1101, 1102, 1103, 1106, 1301, 1303, 1305, 1306,
    1401, 1402, 1404, 2302,
}
WIN_TYPE_1305 = "3"                 # 5073 id=3, type=1305, args=0
WIN_TYPE_1402_1 = "58000502"        # 5073 id=58000502, type=1402, args=1
WIN_TYPE_1402_2 = "13501"           # 5073 id=13501, type=1402, args=2
GRAY_ZONE_CAMPAIGN = -404


# ------------------------------------------------------------------ 基础
def load_json(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def as_int(value, default=0):
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return default


def first_int(text, default=0):
    m = re.search(r"\d+", str(text or ""))
    return int(m.group(0)) if m else default


def write_json_atomic(path, payload, indent=None):
    path = _inside(path)
    tmp = _inside(path.with_name(path.name + ".tmp"))
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=indent),
                   encoding="utf-8")
    os.replace(str(tmp), str(path))
    return path


def sha256_32(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()[:32]


def index_rows(table, what):
    out = {}
    for row in table.get("rows") or []:
        mid = as_int(row[0], -1)
        if mid < 0:
            raise SystemExit("%s 行首列不是 mission id: %r" % (what, row[:1]))
        if mid in out:
            raise SystemExit("%s mission id 重复: %s" % (what, mid))
        out[mid] = row
    return out


def load_inputs():
    table = load_json(STC_JSON)
    if "rows" not in table or table.get("ncols") != 95:
        raise SystemExit("%s 不是预期的 5016 表" % STC_JSON)
    rows = table["rows"]
    for row in rows:
        if len(row) != 95:
            raise SystemExit("5016 行列数不是 95: id=%r ncols=%d"
                             % (row[0], len(row)))
    by_id = index_rows(table, "5016")

    cfg_table = load_json(CONFIG_JSON)
    cfg = index_rows(cfg_table, "5073")
    for cid, row in cfg.items():
        if len(row) < 3:
            raise SystemExit("5073 行列数不足: id=%s" % cid)

    maps_raw = load_json(MAPS_JSON)
    maps = {int(k): v for k, v in maps_raw.items()}
    return table, rows, by_id, cfg, maps


def enemy_spots(spots):
    return [s for s in spots if as_int(s[4], 0) != 0]


def own_spots(spots):
    return [s for s in spots if as_int(s[1], -1) == 1]


def route_bfs(mid, spots):
    """从 belong==1 点位沿 route 做有向 BFS，返回 (敌军点位, 不可达敌军点位)。"""
    adj = {}
    for s in spots:
        sid = as_int(s[0], -1)
        if sid < 0:
            continue
        adj[sid] = [as_int(t, -1) for t in str(s[3]).split(",") if t.strip()]
    starts = [as_int(s[0], -1) for s in own_spots(spots)]
    seen = set(starts)
    queue = deque(starts)
    while queue:
        cur = queue.popleft()
        for nxt in adj.get(cur, ()):
            if nxt >= 0 and nxt not in seen:
                seen.add(nxt)
                queue.append(nxt)
    enemies = [as_int(s[0], -1) for s in enemy_spots(spots)]
    return enemies, [sid for sid in enemies if sid not in seen]


# ------------------------------------------------------------------ 规则
def normalize_win_spot(raw):
    """→ (新字符串值, 是否为数值候选, 说明)。

    可用 = >0 且在本图点位表；本函数只看值本身，点位表校验在 decide 里。
    """
    text = "" if raw is None else str(raw).strip()
    if not text:
        return "", False, "empty"
    if ";" in text:
        candidate = 0
        for part in text.split(";"):
            value = as_int(part, 0)
            if value != 0:
                candidate = value
                break
        if candidate > 0:
            return str(candidate), True, "semicolon_first_nonzero=%d" % candidate
        return "0", False, "semicolon_no_nonzero"
    value = as_int(text, 0)
    if value > 0:
        return str(value), True, "single=%d" % value
    if value == 0:
        return "0", False, "zero"
    return "0", False, "unparsable"


def parse_win_type(raw, cfg, spots, turn_limit):
    """→ (保留组 [[token,...]], 丢弃组 [{tokens,reason}])。"""
    kept, dropped = [], []
    enemies = enemy_spots(spots)
    for group in str(raw or "").split("|"):
        tokens = [t.strip() for t in group.split(",") if t.strip()]
        if not tokens:
            continue
        reason = ""
        for token in tokens:
            if not token.isdigit():
                reason = "nondigit:%s" % token
                break
            tid = int(token)
            crow = cfg.get(tid)
            if not crow:
                reason = "missing:%d" % tid
                break
            ctype = as_int(crow[1], 0)
            if ctype not in SUPPORTED_TYPES:
                reason = "unsupported_type:%d" % ctype
                break
            if ctype == 1305 and not enemies:
                reason = "1305_no_enemy"
                break
            if ctype == 1402:
                need = first_int(crow[2], 0)
                if need <= 0:
                    reason = "1402_bad_args:%r" % (crow[2],)
                    break
                if turn_limit > 0 and need > turn_limit:
                    reason = "1402_N%d>turn_limit_%d" % (need, turn_limit)
                    break
        if reason:
            dropped.append({"tokens": tokens, "reason": reason})
        else:
            kept.append(tokens)
    return kept, dropped


def decide(row, spots, cfg):
    mid = as_int(row[0], -1)
    turn_limit = as_int(row[COL_TURN_LIMIT], 0)
    spot_ids = {as_int(s[0], -1) for s in spots}
    old_spot = "" if row[COL_WIN_SPOT] is None else str(row[COL_WIN_SPOT])
    old_type = "" if row[COL_WIN_TYPE] is None else str(row[COL_WIN_TYPE])
    old_step = "" if row[COL_WIN_STEP] is None else str(row[COL_WIN_STEP])

    new_spot, spot_candidate, spot_note = normalize_win_spot(old_spot)
    spot_valid = False
    if spot_candidate:
        spot_value = as_int(new_spot, 0)
        if spot_value > 0 and spot_value in spot_ids:
            spot_valid = True
        else:
            spot_note = "not_in_map:%s" % new_spot
            new_spot = "0"

    kept, dropped = parse_win_type(old_type, cfg, spots, turn_limit)
    new_type = "|".join(",".join(group) for group in kept)

    if spot_valid:
        if new_type:
            new_type = ""
            note = "win_spot kept; win_type cleared"
        else:
            note = "win_spot kept"
        category = "capture"
    elif new_type:
        category = "retained"
        note = "win_type groups kept"
    else:
        enemies, unreachable = route_bfs(mid, spots)
        if enemies and not unreachable:
            new_type = WIN_TYPE_1305
            category = "1305"
            note = "fallback: all %d enemy spots reachable" % len(enemies)
        else:
            new_type = (WIN_TYPE_1402_1 if turn_limit == 1
                        else WIN_TYPE_1402_2)
            category = "1402"
            if not enemies:
                note = "fallback: 0 enemy spots"
            else:
                note = ("fallback: %d/%d enemy spots unreachable"
                        % (len(unreachable), len(enemies)))

    new_step = ""
    changed = (new_spot != old_spot or new_type != old_type
               or new_step != old_step)
    return {
        "mission_id": mid,
        "campaign": as_int(row[COL_CAMPAIGN], 0),
        "name": "" if row[COL_NAME] is None else str(row[COL_NAME]),
        "turn_limit": turn_limit,
        "old": {"win_spot_id": old_spot, "win_type": old_type,
                "win_step": old_step},
        "new": {"win_spot_id": new_spot, "win_type": new_type,
                "win_step": new_step},
        "category": category,
        "changed": changed,
        "note": note,
        "spot_note": spot_note,
        "spot_valid": spot_valid,
        "kept_groups": [",".join(g) for g in kept],
        "dropped_groups": dropped,
    }


# ------------------------------------------------------------------ 写盘
def backup_inputs():
    created = []
    for src, dst in ((STC_JSON, BAK_JSON), (ZIP, BAK_ZIP)):
        if not dst.exists():
            shutil.copy2(str(src), str(dst))
            created.append(str(dst))
    return created


def build_new_rows(rows, decisions):
    changed_by_id = {d["mission_id"]: d for d in decisions if d["changed"]}
    new_rows = [list(r) for r in rows]
    for idx, row in enumerate(new_rows):
        d = changed_by_id.get(as_int(row[0], -1))
        if not d:
            continue
        row[COL_WIN_SPOT] = d["new"]["win_spot_id"]
        row[COL_WIN_TYPE] = d["new"]["win_type"]
        row[COL_WIN_STEP] = d["new"]["win_step"]
    return new_rows


def write_stc_json(table, new_rows):
    payload = dict(table)
    payload["rows"] = new_rows
    # 原文件由 json.dump 默认分隔符写出（无缩进、无换行）；保持一致。
    return write_json_atomic(STC_JSON, payload)


def patch_zip(new_rows_by_id):
    blob = stc_patch.load_table(str(ZIP), TABLE)
    fid, types, blocks = stc_patch.parse_container(blob)
    if fid != int(TABLE):
        raise SystemExit("zip 内表号 %s != %s" % (fid, TABLE))
    zip_rows = {}
    for _first, block_rows in blocks:
        for row in block_rows:
            rid = as_int(row[0], -1)
            if rid in zip_rows:
                raise SystemExit("zip 5016 行 id 重复: %s" % rid)
            zip_rows[rid] = row
    if len(zip_rows) != len(new_rows_by_id):
        raise SystemExit("zip 5016 行数 %d != JSON %d"
                         % (len(zip_rows), len(new_rows_by_id)))

    changed = 0
    for rid, nrow in new_rows_by_id.items():
        zrow = zip_rows.get(rid)
        if zrow is None:
            raise SystemExit("zip 5016 缺行: %s" % rid)
        if len(zrow) != len(nrow):
            raise SystemExit("zip 5016 行 %s 列数 %d != %d"
                             % (rid, len(zrow), len(nrow)))
        for col in ALLOWED_COLS:
            value = nrow[col]
            if zrow[col] != value:
                zrow[col] = value
                changed += 1
    new_blob = stc_patch.build_container(fid, types, blocks)

    # 自检：重建后按同样块划分能解析回来，且逐格等于 JSON。
    fid2, types2, blocks2 = stc_patch.parse_container(new_blob)
    if fid2 != fid or types2 != types:
        raise SystemExit("5016 重建后表头漂移")
    if [len(r) for _, r in blocks2] != [len(r) for _, r in blocks]:
        raise SystemExit("5016 重建后行块划分漂移")
    for _first, block_rows in blocks2:
        for row in block_rows:
            rid = as_int(row[0], -1)
            expected = new_rows_by_id[rid]
            if row != expected:
                raise SystemExit("5016 重建后行 %s 与 JSON 不一致" % rid)

    tmp = _inside(ZIP.with_name(ZIP.name + ".tmp_winrules"))
    if tmp.exists():
        tmp.unlink()
    stc_patch.rewrite_zip(str(ZIP), str(tmp), TABLE, new_blob)
    return tmp, new_blob, changed


def verify_zip_cells(zip_path, new_rows_by_id):
    blob = stc_patch.load_table(str(zip_path), TABLE)
    fid, types, blocks = stc_patch.parse_container(blob)
    got = {}
    for _first, block_rows in blocks:
        for row in block_rows:
            got[as_int(row[0], -1)] = row
    if len(got) != len(new_rows_by_id):
        raise SystemExit("最终 zip 5016 行数 %d != %d"
                         % (len(got), len(new_rows_by_id)))
    for rid, expected in new_rows_by_id.items():
        if got.get(rid) != expected:
            raise SystemExit("最终 zip 5016 行 %s 与 JSON 不一致" % rid)
    return len(got), len(types)


def write_version():
    digest = sha256_32(ZIP)
    if len(digest) != 32 or any(c not in "0123456789abcdef" for c in digest):
        raise SystemExit("data_version 非 32 位小写十六进制: %r" % digest)
    now = int(time.time())
    payload = {
        "data_version": digest,
        "updated_at": now,
        "updated_at_text": time.strftime("%Y-%m-%d %H:%M:%S",
                                         time.localtime(now)),
        "source": "tools/normalize_mission_win.py",
        "zip_size": ZIP.stat().st_size,
    }
    write_json_atomic(VERSION_JSON, payload, indent=1)
    return payload


# ------------------------------------------------------------------ 汇总
def summarize(decisions, rows, maps, cfg, table):
    categories = Counter(d["category"] for d in decisions)
    dropped_reasons = Counter()
    for d in decisions:
        for item in d["dropped_groups"]:
            dropped_reasons[item["reason"]] += 1

    map_ids = set(maps)
    row_ids = {as_int(r[0], -1) for r in rows}

    skip_no_map = 0
    skip_gray = 0
    for row in rows:
        mid = as_int(row[0], -1)
        if as_int(row[COL_CAMPAIGN], 0) == GRAY_ZONE_CAMPAIGN:
            skip_gray += 1
        elif mid not in maps or not maps[mid]:
            skip_no_map += 1
    map_only = sorted(map_ids - row_ids)

    special = {
        "semicolon_win_spot": [
            d["mission_id"] for d in decisions
            if ";" in d["old"]["win_spot_id"]],
        "invalid_single_win_spot_zeroed": [
            d["mission_id"] for d in decisions
            if d["old"]["win_spot_id"].strip()
            and ";" not in d["old"]["win_spot_id"]
            and as_int(d["old"]["win_spot_id"], 0) > 0
            and not d["spot_valid"]],
        "win_step_cleared": [
            d["mission_id"] for d in decisions
            if d["old"]["win_step"].strip()],
        "capture_cleared_win_type": [
            d["mission_id"] for d in decisions
            if d["spot_valid"] and d["old"]["win_type"].strip()],
        "audit_conflict_groups": [
            d["mission_id"] for d in decisions
            if any(item["reason"].startswith("1305_no_enemy")
                   or item["reason"].startswith("1402_N")
                   for item in d["dropped_groups"])],
        "missing_token_groups": [
            d["mission_id"] for d in decisions
            if any(item["reason"].startswith("missing:")
                   for item in d["dropped_groups"])],
        "fallback_1402_no_enemy": [
            d["mission_id"] for d in decisions
            if d["category"] == "1402"
            and not enemy_spots(maps.get(d["mission_id"], []))],
        "fallback_1402_unreachable": [
            d["mission_id"] for d in decisions
            if d["category"] == "1402"
            and enemy_spots(maps.get(d["mission_id"], []))],
        "fallback_1402_turn_limit_1": [
            d["mission_id"] for d in decisions
            if d["category"] == "1402" and d["turn_limit"] == 1],
        "fallback_1402_no_own_spots": [
            d["mission_id"] for d in decisions
            if d["category"] == "1402"
            and not own_spots(maps.get(d["mission_id"], []))],
    }
    return {
        "playable_non_gray": len(decisions),
        "changed": sum(1 for d in decisions if d["changed"]),
        "categories": dict(categories),
        "dropped_groups_total": sum(len(d["dropped_groups"])
                                    for d in decisions),
        "dropped_groups_after_capture_cleared": sum(
            len(d["dropped_groups"]) for d in decisions
            if not d["spot_valid"]),
        "dropped_reasons": dict(dropped_reasons),
        "skipped": {"no_map": skip_no_map,
                    "gray_zone": skip_gray,
                    "map_only_without_5016": map_only},
        "special": special,
        "row_count": len(rows),
        "map_count": len(maps),
        "config_rows": len(cfg),
        "table_keys": sorted(table.keys()),
    }


# ------------------------------------------------------------------ 主流程
def collect():
    table, rows, _by_id, cfg, maps = load_inputs()
    decisions = []
    for row in rows:
        mid = as_int(row[0], -1)
        if as_int(row[COL_CAMPAIGN], 0) == GRAY_ZONE_CAMPAIGN:
            continue
        spots = maps.get(mid) or []
        if not spots:
            continue
        decisions.append(decide(row, spots, cfg))
    decisions.sort(key=lambda d: d["mission_id"])
    summary = summarize(decisions, rows, maps, cfg, table)
    return table, rows, cfg, maps, decisions, summary


def print_dry_run(decisions, summary):
    print("MISSION\tCAMPAIGN\tTURN_LIMIT\tOLD_SPOT\tNEW_SPOT\t"
          "OLD_TYPE\tNEW_TYPE\tOLD_STEP\tNEW_STEP\tCATEGORY\tNOTE")
    for d in decisions:
        print("%d\t%d\t%d\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s"
              % (d["mission_id"], d["campaign"], d["turn_limit"],
                 d["old"]["win_spot_id"], d["new"]["win_spot_id"],
                 d["old"]["win_type"], d["new"]["win_type"],
                 d["old"]["win_step"], d["new"]["win_step"],
                 d["category"], d["note"]))
    print("")
    print("[dry-run] 可开战非灰域 %d；改动 %d；分类 %s"
          % (summary["playable_non_gray"], summary["changed"],
             summary["categories"]))
    print("[dry-run] 跳过：无图 %d，灰域 %d；有图无 5016 行 %s"
          % (summary["skipped"]["no_map"],
             summary["skipped"]["gray_zone"],
             summary["skipped"]["map_only_without_5016"]))
    print("[dry-run] win_step 清空 %d；分号归一 %d；单值越界置 0 %d；"
          "占点清空 win_type %d"
          % (len(summary["special"]["win_step_cleared"]),
             len(summary["special"]["semicolon_win_spot"]),
             len(summary["special"]["invalid_single_win_spot_zeroed"]),
             len(summary["special"]["capture_cleared_win_type"])))
    print("[dry-run] 剔除分支 %d 组（占点优先后 %d 组）；原因 %s"
          % (summary["dropped_groups_total"],
             summary["dropped_groups_after_capture_cleared"],
             summary["dropped_reasons"]))
    print("[dry-run] 兜底 1402：0 敌人 %d，不可达 %d，turn_limit=1 %d；"
          "兜底 1305 %d"
          % (len(summary["special"]["fallback_1402_no_enemy"]),
             len(summary["special"]["fallback_1402_unreachable"]),
             len(summary["special"]["fallback_1402_turn_limit_1"]),
             summary["categories"].get("1305", 0)))


def main(argv=None):
    ap = argparse.ArgumentParser(description="归一化 5016 胜利条件")
    ap.add_argument("--dry-run", action="store_true",
                    help="逐关打印决策，不写盘")
    ap.add_argument("--apply", action="store_true",
                    help="写 5016.json / zip / stc_version")
    args = ap.parse_args(argv)
    if args.dry_run == args.apply:
        ap.error("必须且只能指定 --dry-run 或 --apply")

    table, rows, cfg, maps, decisions, summary = collect()

    if args.dry_run:
        print_dry_run(decisions, summary)
        return 0

    created = backup_inputs()
    print("[apply] 备份：%s" % (created or "已存在，不覆盖"))

    new_rows = build_new_rows(rows, decisions)
    new_rows_by_id = {as_int(r[0], -1): r for r in new_rows}

    # 先写 zip 临时文件并自检，再原子替换；JSON 最后写。
    tmp_zip, new_blob, cells = patch_zip(new_rows_by_id)
    verify_zip_cells(str(tmp_zip), new_rows_by_id)
    os.replace(str(tmp_zip), str(ZIP))
    rows_in_zip, ncols = verify_zip_cells(str(ZIP), new_rows_by_id)
    print("[apply] zip 5016：%d 行 / %d 列 / %d 字节；改 %d 格"
          % (rows_in_zip, ncols, len(new_blob), cells))

    write_stc_json(table, new_rows)
    print("[apply] 写 %s" % STC_JSON)

    version = write_version()
    print("[apply] data_version=%s zip_size=%d"
          % (version["data_version"], version["zip_size"]))

    # 内部跑一次审计，供退出码使用。
    import audit_mission_win as audit_mod
    failures, warnings, astats = audit_mod.run_audit()
    for item in failures:
        print("[apply][AUDIT-FAIL] %s" % item)
    for item in warnings:
        print("[apply][AUDIT-WARN] %s" % item)
    print("[apply] 审计：%s（failures=%d warnings=%d）"
          % ("PASS" if not failures else "FAIL", len(failures),
             len(warnings)))
    print("[apply] 汇总：改动 %d / 可开战 %d；分类 %s"
          % (summary["changed"], summary["playable_non_gray"],
             summary["categories"]))
    print("[apply] 审计统计：%s"
          % json.dumps(astats, ensure_ascii=False, sort_keys=True))
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
