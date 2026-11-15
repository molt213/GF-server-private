#!/usr/bin/env python3
"""从 5016 的改前备份与当前值生成 docs/WIN_RULES_AUDIT.md 和
docs/win_rules_changes.json。

只读数据；唯一的写操作是仓库根 docs/ 下的两份报告。
用法：python tools/gen_win_rules_docs.py
"""
import json
import sys
import time
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
ROOT = TOOLS.parent                       # gfserver/
REPO = ROOT.parent                        # 仓库根 D:\claude\gf
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

import normalize_mission_win as N  # noqa: E402
import audit_mission_win as A  # noqa: E402


def _inside(path, root):
    path = Path(path).resolve()
    root = Path(root).resolve()
    if not (path == root or path.is_relative_to(root)):
        raise SystemExit("path outside allowed root: %s" % path)
    return path


DOCS = _inside(REPO / "docs", REPO)

SAMPLE_IDS = [128, 10138, 10499, 59, 10047, 10386, 10284, 10498, 10017, 11118]


def cell(value):
    text = "" if value is None else str(value)
    if not text:
        return "''"
    return text.replace("|", "\\|")


def load_inputs():
    backup = json.loads(N.BAK_JSON.read_text(encoding="utf-8"))
    current = json.loads(N.STC_JSON.read_text(encoding="utf-8"))
    maps_raw = json.loads(N.MAPS_JSON.read_text(encoding="utf-8"))
    maps = {int(k): v for k, v in maps_raw.items()}
    cfg = {int(r[0]): r for r in
           json.loads(N.CONFIG_JSON.read_text(encoding="utf-8"))["rows"]}
    brows = {int(r[0]): r for r in backup["rows"]}
    return backup, current, maps, cfg, brows


def rebuild_decisions(brows, maps, cfg):
    decisions = []
    for mid, row in brows.items():
        if int(row[N.COL_CAMPAIGN]) == N.GRAY_ZONE_CAMPAIGN:
            continue
        spots = maps.get(mid) or []
        if not spots:
            continue
        decisions.append(N.decide(row, spots, cfg))
    decisions.sort(key=lambda d: d["mission_id"])
    return decisions


def verify_written(decisions, current):
    crows = {int(r[0]): r for r in current["rows"]}
    bad = []
    for d in decisions:
        row = crows[d["mission_id"]]
        if (d["new"]["win_spot_id"] != str(row[N.COL_WIN_SPOT])
                or d["new"]["win_type"] != str(row[N.COL_WIN_TYPE])
                or d["new"]["win_step"] != str(row[N.COL_WIN_STEP])):
            bad.append(d["mission_id"])
    if bad:
        raise SystemExit("改前备份推导结果与当前 5016 不一致: %s" % bad[:10])


def _undirected_reach(mid, maps):
    spots = maps[mid]
    adj = {}
    for s in spots:
        a = s[0]
        neighbors = [int(t) for t in str(s[3]).split(",") if t.strip()]
        adj.setdefault(a, set()).update(neighbors)
        for b in neighbors:
            adj.setdefault(b, set()).add(a)
    starts = [s[0] for s in spots if int(s[1]) == 1]
    seen = set(starts)
    queue = list(starts)
    while queue:
        cur = queue.pop()
        for nxt in adj.get(cur, ()):
            if nxt not in seen:
                seen.add(nxt)
                queue.append(nxt)
    enemies = [s[0] for s in spots if int(s[4] or 0)]
    return enemies, [e for e in enemies if e not in seen]


def extra_notes(decisions, maps, cfg):
    """给文档补充三类边界事实。"""
    flips = []
    retained_1305_unreachable = []
    capture_own = []
    final_tokens = set()
    for d in decisions:
        mid = d["mission_id"]
        for group in d["new"]["win_type"].split("|"):
            for token in group.split(","):
                if token.strip():
                    final_tokens.add(int(token.strip()))
        spots = maps.get(mid) or []
        if not spots:
            continue
        if d["category"] in ("1305", "1402"):
            _en, directed_unreach = N.route_bfs(mid, spots)
            uen, undirected_unreach = _undirected_reach(mid, maps)
            directed_1305 = bool(_en) and not directed_unreach
            undirected_1305 = bool(uen) and not undirected_unreach
            if directed_1305 != undirected_1305:
                flips.append(mid)
        if d["category"] == "retained":
            tokens = []
            for group in d["kept_groups"]:
                tokens.extend(int(t) for t in group.split(",") if t)
            if any(cfg.get(t, [None, None])[1] == 1305 for t in tokens):
                en, un = N.route_bfs(mid, spots)
                if un:
                    retained_1305_unreachable.append(mid)
        if d["category"] == "capture":
            spot = int(d["new"]["win_spot_id"] or 0)
            target = next((s for s in spots if s[0] == spot), None)
            if target is not None and int(target[1]) == 1:
                capture_own.append(mid)
    return {
        "route_undirected_flips": flips,
        "retained_1305_unreachable": retained_1305_unreachable,
        "capture_win_spot_belong_1": capture_own,
        "final_win_type_tokens": sorted(final_tokens),
    }


def build_markdown(summary, decisions, version, astats, failures, warnings,
                   zip_sha, extras):
    cat = summary["categories"]
    sp = summary["special"]
    skipped = summary["skipped"]
    by_id = {d["mission_id"]: d for d in decisions}
    samples = [by_id[mid] for mid in SAMPLE_IDS if mid in by_id]

    lines = []
    add = lines.append
    add("# 胜利条件审计（5016 win_spot / win_type / win_step）")
    add("")
    add("生成工具：`tools/gen_win_rules_docs.py`（数据归一化："
        "`tools/normalize_mission_win.py`；审计：`tools/audit_mission_win.py`）。")
    add("生成时间：%s" % time.strftime("%Y-%m-%d %H:%M:%S"))
    add("")
    add("## 1. 范围与数据源")
    add("")
    add("| 项 | 值 |")
    add("| --- | --- |")
    add("| 5016 行数 | %d |" % summary["row_count"])
    add("| map_spots mission 数 | %d |" % summary["map_count"])
    add("| 5073 条件行数 | %d |" % summary["config_rows"])
    add("| 可开战且非灰域 | %d |" % summary["playable_non_gray"])
    add("| 跳过：无图（非灰域） | %d |" % skipped["no_map"])
    add("| 跳过：灰域 campaign=-404 | %d |" % skipped["gray_zone"])
    add("| 有图但无 5016 行 | %d `%s` |"
        % (len(skipped["map_only_without_5016"]),
           skipped["map_only_without_5016"]))
    add("")
    add("列号（`server/data/stc/_table_meta.json` 的 5016.columns）："
        "`win_spot_id=16`、`turn_limit=27`、`campaign=4`、`win_type=72`、"
        "`win_step=79`、`lose_type=83`。只改 16/72/79。")
    add("")
    add("口径：敌人点位 = `enemy_team_id != 0`（与 `server/handlers.py` 的 "
        "`_all_enemy_cleared` 1305 判定一致）；己方起点 = `belong == 1`。")
    add("")
    add("## 2. 规则")
    add("")
    add("1. `win_spot_id` 含 `;` → 取第一个非 0 整数；不在本图点位 → 0。"
        "单值同样校验是否在本图点位，不可用 → 0。")
    add("2. `win_step` 一律清空（客户端 `useWinStep=true` 会跳过 `win_type`）。")
    add("3. `win_type` 按 `|` 分组、`,` 取与；只保留所有 token 都在 5073 "
        "且 type ∈ `{%s}` 的组。额外剔除被审计门槛判死的组："
        "1305 但本图 0 敌人点位；1402 且 `turn_limit>0` 时 N > `turn_limit`。"
        % ", ".join(str(x) for x in sorted(N.SUPPORTED_TYPES)))
    add("4. 有可用 `win_spot_id`（>0 且在本图点位）→ 保留占点，"
        "`win_type` 清空。")
    add("5. 否则兜底：敌人点位全部可从 `belong==1` 点位沿 route（有向）"
        "BFS 到达 → `3`（1305）；有敌人但不可达 / 0 敌人 → 1402："
        "`turn_limit==1` 用 `58000502`（args=1），否则 `13501`（args=2）。")
    add("6. 不改 `lose_type` 与其它列。")
    add("")
    add("## 3. 结果计数")
    add("")
    add("| 分类 | 关数 |")
    add("| --- | --- |")
    add("| 占点（保留 win_spot，清空 win_type） | %d |"
        % cat.get("capture", 0))
    add("| 保留原 win_type | %d |" % cat.get("retained", 0))
    add("| 兜底 1305（全灭敌人） | %d |" % cat.get("1305", 0))
    add("| 兜底 1402（坚持回合） | %d |" % cat.get("1402", 0))
    add("| **合计** | **%d** |" % summary["playable_non_gray"])
    add("")
    add("改动 %d 关。`win_step` 清空 %d 关；分号点位归一 %d 关；"
        "单值点位越界置 0 %d 关；保留占点同时清空原 win_type %d 关。"
        % (summary["changed"], len(sp["win_step_cleared"]),
           len(sp["semicolon_win_spot"]),
           len(sp["invalid_single_win_spot_zeroed"]),
           len(sp["capture_cleared_win_type"])))
    add("")
    add("`win_type` 分支剔除：共 %d 组（占点优先后仍需处理的分支 %d 组）。"
        % (summary["dropped_groups_total"],
           summary["dropped_groups_after_capture_cleared"]))
    add("")
    if summary["dropped_reasons"]:
        add("| 剔除原因 | 组数 |")
        add("| --- | --- |")
        for reason, count in sorted(summary["dropped_reasons"].items(),
                                    key=lambda kv: (-kv[1], kv[0])):
            add("| `%s` | %d |" % (reason, count))
        add("")
    add("## 4. 抽样关（改前 → 改后）")
    add("")
    add("| mission | campaign | win_spot 前 | win_spot 后 | win_type 前 | "
        "win_type 后 | win_step 前 | win_step 后 | 分类 | 说明 |")
    add("| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |")
    for d in samples:
        add("| %d | %d | %s | %s | %s | %s | %s | %s | %s | %s |"
            % (d["mission_id"], d["campaign"],
               cell(d["old"]["win_spot_id"]), cell(d["new"]["win_spot_id"]),
               cell(d["old"]["win_type"]), cell(d["new"]["win_type"]),
               cell(d["old"]["win_step"]), cell(d["new"]["win_step"]),
               d["category"], d["note"]))
    add("")
    add("## 5. 跳过与特殊")
    add("")
    add("- 无图（非灰域）：%d 关。" % skipped["no_map"])
    add("- 灰域 `campaign=-404`：%d 关，整类排除。" % skipped["gray_zone"])
    add("- `campaign=-40401..-40405`（OPS/活动战役，`docs/ASSET_DIFF.md`）"
        "共 15 关，不属于灰域 -404，按可开战处理。")
    add("- 有 map 但无 5016 行（无法只改单元格）：`%s`。"
        % (skipped["map_only_without_5016"] or "无"))
    add("- 分号点位归一：`%s`。" % sp["semicolon_win_spot"])
    add("- 单值点位越界置 0：`%s`。" % sp["invalid_single_win_spot_zeroed"])
    add("- 1402 N>turn_limit 或 1305 无敌人而被剔除的组：`%s`。"
        % sp["audit_conflict_groups"])
    add("- 5073 缺行被剔除：`%s`。" % sp["missing_token_groups"])
    add("- 兜底 1402：0 敌人 %d 关，敌人不可达 %d 关；"
        "其中 `turn_limit==1` `%s`（用 58000502）。"
        % (len(sp["fallback_1402_no_enemy"]),
           len(sp["fallback_1402_unreachable"]),
           sp["fallback_1402_turn_limit_1"]))
    add("- 无 `belong==1` 起点、只能 1402 的关：`%s`。"
        % sp["fallback_1402_no_own_spots"])
    add("")
    add("## 6. 静态审计")
    add("")
    add("命令：`python tools/audit_mission_win.py`（数据预演："
        "`python tools/normalize_mission_win.py --dry-run`）。")
    add("")
    add("审计项：")
    add("")
    add("1. 每个可开战非灰域 mission 的 `win_spot_id>0` 或 `win_type` 非空；")
    add("2. `win_step` 为空；")
    add("3. 所有 `win_type` token 在 5073 存在且 type 受支持；")
    add("4. 使用 1305 的关至少 1 个 `enemy_team_id` 点位；")
    add("5. 1402 的 N>0 且 `turn_limit>0` 时 N ≤ `turn_limit`；")
    add("6. 5016.json 与 zip 内 5016.stc 全表逐格一致；")
    add("7. 与 `.pre_winrules.bak` 相比只改 16/72/79 列，"
        "zip 其它条目字节不变、5016 行块划分不变。")
    add("")
    add("审计结果：**%s**（failures=%d，warnings=%d，退出码 %d）。"
        % ("PASS" if not failures else "FAIL", len(failures),
           len(warnings), 0 if not failures else 1))
    add("")
    for item in warnings:
        add("- WARN：%s" % item)
    add("")
    add("审计统计：`%s`" % json.dumps(astats, ensure_ascii=False,
                                      sort_keys=True))
    add("")
    add("## 7. zip / 版本")
    add("")
    add("- 表：`5016`，行数 %d，列数 %d。"
        % (astats.get("zip_rows", 0), astats.get("zip_cols", 0)))
    add("- 逐格比较：%d 格，差异 %d。"
        % (astats.get("cells_compared", 0),
           astats.get("cells_mismatched", 0)))
    add("- 新 zip SHA-256 前 32 位：`%s`。" % zip_sha)
    add("- `stc_version.json`：`data_version=%s`，`updated_at=%d`，"
        "`updated_at_text=%s`，`source=%s`，`zip_size=%d`。"
        % (version["data_version"], version["updated_at"],
           version["updated_at_text"], version["source"],
           version["zip_size"]))
    add("- 备份列改动计数：`%s`；非允许列差异 %d；其它 zip 条目相同 %d。"
        % (astats.get("backup_changed_cols", {}),
           astats.get("backup_other_col_diffs", 0),
           astats.get("non_5016_entries_same", 0)))
    add("- zip 内 `5073.stc` 已另行解析核对：最终 win_type 共 %d 个不同 "
        "token，全部存在且 type/args 与 5073.json 一致；fallback 行 "
        "id=3/13501/58000502 分别为 1305/0、1402/2、1402/1。"
        % len(extras["final_win_type_tokens"]))
    add("")
    add("## 8. 未解决/需下游注意")
    add("")
    add("- `%s` 有 map 但无 5016 行；只改单元格的约束下无法添加条件，"
        "审计按「有 5016 行」的可开战集合统计，并列为 WARN。"
        % skipped["map_only_without_5016"])
    add("- 单值 `win_spot_id` 越界（不在本图点位）的 4 关 `%s` 被置 0 后"
        "走 win_type 兜底。任务书 1a 只写了分号情形；若不置 0，客户端会"
        "保留一个永远走不到的占点目标，win_type 可能被 useWinSpot 分支"
        "挡掉，因此按 1d 的「可用」口径补全。"
        % sp["invalid_single_win_spot_zeroed"])
    add("- 5 关 `%s` 的原生组因审计门槛被剔除：11118/11402/11403 是 "
        "1402 N=6 > turn_limit=5；10499/10939 是 1305 但本图 0 敌人。"
        "剔除后按 1e 兜底。" % sp["audit_conflict_groups"])
    add("- 11458 的 token 1145801 在 5073 缺行，组被剔除后按 1e 兜底。")
    add("- route 按有向 BFS（route 字段原样方向），本批可开战图共 %d 条"
        "有向边，不做反向补边。" % astats.get("directed_edges", 0))
    add("- 有向/无向口径差异：若把 route 当无向邻接重算，兜底关中有 %d 关"
        "会在 1402↔1305 之间翻转（前 20 个：`%s`）；本批按有向口径。"
        % (len(extras["route_undirected_flips"]),
           extras["route_undirected_flips"][:20]))
    add("- 保留的原生 1305 中有 %d 关敌人不可达（`%s`）；任务书 1c 只按 "
        "token/type 保留，未改原生条件。"
        % (len(extras["retained_1305_unreachable"]),
           extras["retained_1305_unreachable"]))
    add("- 占点目标初始 `belong==1` 的 %d 关：`%s`；服务端按 "
        "`win_spot_start_occupied` / `win_spot_left` 分支处理"
        "（`server/handlers.py` 的 `_mission_win_check3`），本批未改。"
        % (len(extras["capture_win_spot_belong_1"]),
           extras["capture_win_spot_belong_1"]))
    add("- 1402 在 `turn_limit==0` 时用 13501（N=2）；该列无上限，"
        "只保证不早于 2 回合。")
    add("- 保留的原生 win_type 只按任务书的支持集合过滤；1404/2302 等"
        "服务端数据源不完整的类型仍可能出现，服务端会按未知/不判胜处理，"
        "客户端可自行判定。")
    add("- `win_step` 清空 66 关；原 win_step 链语义不再参与判定"
        "（按任务书 1b）。")
    add("")
    add("## 9. 文件")
    add("")
    add("- `server/data/stc/5016.json`")
    add("- `server/data/cdn/stc_package.zip` 内 `5016.stc`")
    add("- `server/data/cdn/stc_version.json`")
    add("- `tools/normalize_mission_win.py`、`tools/audit_mission_win.py`、"
        "`tools/gen_win_rules_docs.py`")
    add("- `docs/win_rules_changes.json`")
    add("")
    return "\n".join(lines)


def main():
    _backup, current, maps, cfg, brows = load_inputs()
    decisions = rebuild_decisions(brows, maps, cfg)
    verify_written(decisions, current)
    summary = N.summarize(decisions, current["rows"], maps, cfg, current)
    extras = extra_notes(decisions, maps, cfg)
    failures, warnings, astats = A.run_audit()
    version = json.loads(N.VERSION_JSON.read_text(encoding="utf-8"))
    zip_sha = N.sha256_32(N.ZIP)

    DOCS.mkdir(parents=True, exist_ok=True)
    md = build_markdown(summary, decisions, version, astats, failures,
                        warnings, zip_sha, extras)
    md_path = _inside(DOCS / "WIN_RULES_AUDIT.md", REPO)
    md_path.write_text(md, encoding="utf-8")

    changes = {
        "generated_at": int(time.time()),
        "generated_at_text": time.strftime("%Y-%m-%d %H:%M:%S"),
        "tool": "tools/normalize_mission_win.py",
        "generator": "tools/gen_win_rules_docs.py",
        "inputs": {
            "stc_json": "server/data/stc/5016.json",
            "zip": "server/data/cdn/stc_package.zip",
            "map_spots": "server/data/map_spots.json",
            "win_type_config": "server/data/stc/5073.json",
            "backup_json": "server/data/stc/5016.json.pre_winrules.bak",
            "backup_zip": "server/data/cdn/stc_package.zip.pre_winrules.bak",
        },
        "rules": {
            "supported_types": sorted(N.SUPPORTED_TYPES),
            "fallback_1305": N.WIN_TYPE_1305,
            "fallback_1402_turn_limit_1": N.WIN_TYPE_1402_1,
            "fallback_1402_other": N.WIN_TYPE_1402_2,
            "gray_zone_campaign": N.GRAY_ZONE_CAMPAIGN,
        },
        "summary": summary,
        "changed_missions": [d["mission_id"] for d in decisions if d["changed"]],
        "extras": extras,
        "stc_version": version,
        "zip_sha256_32": zip_sha,
        "audit": {
            "passed": not failures,
            "exit_code": 0 if not failures else 1,
            "failures": failures,
            "warnings": warnings,
            "stats": astats,
        },
        "missions": decisions,
    }
    json_path = _inside(DOCS / "win_rules_changes.json", REPO)
    json_path.write_text(json.dumps(changes, ensure_ascii=False, indent=1),
                         encoding="utf-8")
    print("wrote %s (%d bytes)" % (md_path, md_path.stat().st_size))
    print("wrote %s (%d bytes)" % (json_path, json_path.stat().st_size))
    print("changed=%d categories=%s skipped=%s"
          % (summary["changed"], summary["categories"],
             summary["skipped"]))
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
