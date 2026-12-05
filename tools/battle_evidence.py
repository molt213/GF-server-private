#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判读战斗硬指标（H1 / H2 / H4 / H5 / H6）。

用法：
    python tools/battle_evidence.py --dir .tmp/evidence/baseline_m5
    python tools/battle_evidence.py --dir .tmp/evidence/baseline_m5 --json

证据目录约定文件名：
    endturn_diag.log     [YYYY-MM-DD HH:MM:SS] mid=N turn=T keys=[...] len=... body={...}
    mission_bodies.log   [MM-DD HH:MM:SS] Module/endpoint NB + body
                         [resp MM-DD HH:MM:SS] Module/endpoint + response body
    battle_settle.log    [YYYY-MM-DD HH:MM:SS] event=start|capture|surround|win|lose
                         mid=N turn=T endpoint=<触发端点> spots=[...] result=<...>

只读证据文件，文件缺失/无条目时对应指标记入 skipped，不做猜测。
输出契约（--json）：只向 stdout 打印
    {"ok": bool, "checks": [{"id", "name", "pass", "detail"}], "skipped": [str]}
ok = 没有任何一项 pass 为 false。
"""

import argparse
import json
import os
import re
import sys
from datetime import datetime

# ---------------------------------------------------------------------------
# 日志行解析
# ---------------------------------------------------------------------------

# endturn_diag.log：每个条目一行（body 也可能因换行续行）。
ENDTURN_HEADER_RE = re.compile(r"^\[(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})\]\s*(.*)$")

# mission_bodies.log：条目头。行尾可带 " 32B"。
MB_HEADER_RE = re.compile(
    r"^\[(resp\s+)?(\d{2}-\d{2} \d{2}:\d{2}:\d{2})\]\s+(\S+?)(?:\s+(\d+)B)?\s*$"
)
MB_SEP_RE = re.compile(r"^-{5,}\s*$")

# battle_settle.log：行头 + 若干 key=value。
BS_LINE_RE = re.compile(r"^\[(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})\]\s*(.*)$")
BS_EVENT_RE = re.compile(r"(?:^|\s)event=([A-Za-z_]+)")
BS_MID_RE = re.compile(r"(?:^|\s)mid=(\d+)")
BS_TURN_RE = re.compile(r"(?:^|\s)turn=(\d+)")
BS_ENDPOINT_RE = re.compile(r"(?:^|\s)endpoint=([^\s]+)")

MISSION_TS_RE = re.compile(r"^(\d{2})-(\d{2}) (\d{2}):(\d{2}):(\d{2})$")

DETAIL_LIMIT = 360


def _open_text(path):
    """统一用 UTF-8 读，坏字节替换，避免日志里偶发脏字节炸掉判读。"""
    return open(path, "r", encoding="utf-8", errors="replace")


def _clip(text, limit=DETAIL_LIMIT):
    text = " ".join(str(text).split())
    if len(text) <= limit:
        return text
    return text[:limit] + " …"


def _around(text, needle, before=90, after=170, limit=DETAIL_LIMIT):
    """截取 needle 附近的一小段原文作为证据。"""
    text = " ".join(str(text).split())
    pos = text.find(needle)
    if pos < 0:
        return _clip(text, limit)
    start = max(0, pos - before)
    end = min(len(text), pos + len(needle) + after)
    prefix = "…" if start > 0 else ""
    suffix = "…" if end < len(text) else ""
    snippet = prefix + text[start:end] + suffix
    if len(snippet) > limit:
        snippet = snippet[:limit] + " …"
    return snippet


def _raw_line(text, limit=DETAIL_LIMIT):
    return _clip(text, limit)


# ---------------------------------------------------------------------------
# endturn_diag.log
# ---------------------------------------------------------------------------


def parse_endturn(path):
    """返回 [{'ts', 'header', 'body'}]；header 为时间戳后、body= 前的部分。"""
    entries = []
    cur = None
    with _open_text(path) as fh:
        for line in fh:
            line = line.rstrip("\r\n")
            match = ENDTURN_HEADER_RE.match(line)
            if match:
                if cur is not None:
                    entries.append(cur)
                rest = match.group(2)
                if " body=" in rest:
                    header, body_head = rest.split(" body=", 1)
                else:
                    header, body_head = rest, ""
                cur = {
                    "ts": match.group(1),
                    "header": header,
                    "body": [body_head],
                }
            elif cur is not None:
                cur["body"].append(line)
    if cur is not None:
        entries.append(cur)
    return entries


def check_h1(evidence_dir):
    path = os.path.join(evidence_dir, "endturn_diag.log")
    if not os.path.isfile(path):
        return None, "H1: 缺少 endturn_diag.log，无法判读 endTurn 响应"

    entries = parse_endturn(path)
    if not entries:
        return None, "H1: endturn_diag.log 无 endTurn 条目，无法判读"

    bad = []
    for entry in entries:
        blob = "\n".join(entry["body"])
        if "mission_win_result" in blob:
            bad.append((entry, blob))

    if bad:
        entry, blob = bad[0]
        snippet = _around(blob, "mission_win_result")
        detail = (
            "发现 %d/%d 条 endTurn 记录 body 含 mission_win_result；原文: [%s] %s body=…%s"
            % (
                len(bad),
                len(entries),
                entry["ts"],
                _clip(entry["header"], 160),
                snippet,
            )
        )
        return False, detail

    last = entries[-1]
    detail = (
        "endturn_diag.log 共 %d 条 endTurn 记录，body 均未出现 mission_win_result；"
        "末条原文: [%s] %s body=…"
        % (len(entries), last["ts"], _clip(last["header"], 160))
    )
    return True, detail


# ---------------------------------------------------------------------------
# mission_bodies.log
# ---------------------------------------------------------------------------


def parse_mission_bodies(path):
    """返回 [{'resp': bool, 'ts': 'MM-DD HH:MM:SS', 'endpoint': str, 'body': [str]}]。

    只有 H2/H4 需要的响应体（startEnemyTurn / abortMission）会保留，其余条目的
    body 边读边丢，避免大日志占用内存。
    """
    entries = []
    cur = None
    with _open_text(path) as fh:
        for line in fh:
            line = line.rstrip("\r\n")
            match = MB_HEADER_RE.match(line)
            if match:
                if cur is not None:
                    entries.append(cur)
                endpoint = match.group(3)
                cur = {
                    "resp": bool(match.group(1)),
                    "ts": match.group(2),
                    "endpoint": endpoint,
                    "body": [],
                    "keep_body": endpoint
                    in ("Mission/startEnemyTurn", "Mission/abortMission"),
                }
                continue
            if cur is None:
                # 条目外的噪声行（轮转标记、空行）忽略。
                continue
            if MB_SEP_RE.match(line):
                entries.append(cur)
                cur = None
                continue
            if cur["keep_body"]:
                cur["body"].append(line)
    if cur is not None:
        entries.append(cur)
    return entries


def _entry_body(entry):
    return "\n".join(entry["body"])


def check_h2(mb_entries):
    if mb_entries is None:
        return None, "H2: 缺少 mission_bodies.log，无法判读敌方回合开始响应"
    if not mb_entries:
        return None, "H2: mission_bodies.log 无条目，无法判读"

    requests = [
        e
        for e in mb_entries
        if not e["resp"] and e["endpoint"] == "Mission/startEnemyTurn"
    ]
    responses = [
        e
        for e in mb_entries
        if e["resp"] and e["endpoint"] == "Mission/startEnemyTurn"
    ]

    if not requests and not responses:
        return None, "H2: 无 Mission/startEnemyTurn 请求，无法判读"

    if responses:
        first = responses[0]
        body = _entry_body(first)
        with_win = sum(1 for e in responses if "mission_win_result" in _entry_body(e))
        if "mission_win_result" in body:
            snippet = _around(body, "mission_win_result")
        else:
            snippet = _clip(body) if body.strip() else "(空响应体)"
        detail = (
            "发现 %d 条 [resp …] Mission/startEnemyTurn（请求 %d 条，其中 %d 条响应体含 "
            "mission_win_result）；原文: [resp %s] Mission/startEnemyTurn %s"
            % (len(responses), len(requests), with_win, first["ts"], snippet)
        )
        return False, detail

    detail = (
        "mission_bodies.log 中 %d 条 Mission/startEnemyTurn 请求，0 条 [resp …] "
        "Mission/startEnemyTurn 响应记录" % len(requests)
    )
    return True, detail


# ---------------------------------------------------------------------------
# battle_settle.log
# ---------------------------------------------------------------------------


def _parse_ts(ts_text):
    try:
        return datetime.strptime(ts_text, "%Y-%m-%d %H:%M:%S")
    except (ValueError, TypeError):
        return None


def parse_battle_settle(path):
    """返回 [{'ts_text','dt','event','mid','turn','endpoint','raw'}]。

    缺字段容错：event 缺失的行保留 event=''，后续检查忽略。
    """
    events = []
    with _open_text(path) as fh:
        for line in fh:
            line = line.rstrip("\r\n")
            match = BS_LINE_RE.match(line)
            if not match:
                continue
            ts_text, rest = match.group(1), match.group(2)
            event_match = BS_EVENT_RE.search(rest)
            event = event_match.group(1).lower() if event_match else ""
            mid_match = BS_MID_RE.search(rest)
            turn_match = BS_TURN_RE.search(rest)
            endpoint_match = BS_ENDPOINT_RE.search(rest)
            events.append(
                {
                    "ts_text": ts_text,
                    "dt": _parse_ts(ts_text),
                    "event": event,
                    "mid": mid_match.group(1) if mid_match else None,
                    "turn": turn_match.group(1) if turn_match else None,
                    "endpoint": endpoint_match.group(1) if endpoint_match else None,
                    "raw": line,
                }
            )
    return events


def _infer_dt(ts_text, battle_times):
    """mission_bodies 的时间戳没有年份，用 battle_settle 的时间范围推年份。"""
    match = MISSION_TS_RE.match(ts_text)
    if not match or not battle_times:
        return None
    month, day, hour, minute, second = (int(x) for x in match.groups())
    low, high = min(battle_times), max(battle_times)
    years = {
        low.year - 1,
        low.year,
        low.year + 1,
        high.year - 1,
        high.year,
        high.year + 1,
    }
    best = None
    best_distance = None
    for year in years:
        try:
            candidate = datetime(year, month, day, hour, minute, second)
        except ValueError:
            continue
        if low <= candidate <= high:
            distance = 0.0
        else:
            distance = min(
                abs((candidate - low).total_seconds()),
                abs((candidate - high).total_seconds()),
            )
        if best_distance is None or distance < best_distance:
            best_distance = distance
            best = candidate
    return best


def _is_start_turn(endpoint):
    if not endpoint:
        return False
    endpoint = endpoint.strip("\"' ,;")
    parts = [p for p in endpoint.replace("\\", "/").split("/") if p]
    if not parts:
        return False
    if parts[-1] != "startTurn":
        return False
    return len(parts) == 1 or parts[0] == "Mission"


def check_h4(bs_events, mb_entries):
    if bs_events is None:
        return (
            None,
            "H4: 缺少 battle_settle.log（修复后才有），无法判读胜利后是否再次终止作战",
        )

    wins = [(idx, e) for idx, e in enumerate(bs_events) if e["event"] == "win"]
    if not wins:
        return None, "H4: battle_settle.log 无 event=win，证据里没有胜利结算"

    if mb_entries is None:
        return None, "H4: 缺少 mission_bodies.log，无法检查 [resp] Mission/abortMission"
    if not mb_entries:
        return None, "H4: mission_bodies.log 无条目，无法确认 abortMission 记录"

    battle_times = [e["dt"] for e in bs_events if e["dt"] is not None]
    if not battle_times:
        return None, "H4: battle_settle.log 时间戳无法解析，无法与 mission_bodies.log 对齐"

    # 所有 abortMission 响应，按 mission_bodies 的时间戳推断年份。
    aborts = []
    for entry in mb_entries:
        if entry["resp"] and entry["endpoint"] == "Mission/abortMission":
            aborts.append(
                {
                    "ts": entry["ts"],
                    "dt": _infer_dt(entry["ts"], battle_times),
                    "entry": entry,
                }
            )

    hits = []
    checked = 0
    for idx, win in wins:
        if win["dt"] is None:
            return (
                None,
                "H4: 有 event=win 行缺少可解析时间戳，无法对齐 mission_bodies.log：%s"
                % _raw_line(win["raw"]),
            )
        next_start = None
        for later in bs_events[idx + 1 :]:
            if later["event"] == "start":
                next_start = later
                break
        if next_start is not None and next_start["dt"] is None:
            return (
                None,
                "H4: 胜利后的下一条 event=start 缺少可解析时间戳，无法确定检查区间：%s"
                % _raw_line(next_start["raw"]),
            )
        end_dt = next_start["dt"] if next_start is not None else None
        checked += 1
        for abort in aborts:
            if abort["dt"] is None:
                continue
            if abort["dt"] < win["dt"]:
                continue
            if end_dt is not None and abort["dt"] >= end_dt:
                continue
            hits.append((win, abort, next_start))

    if hits:
        win, abort, next_start = hits[0]
        body = _entry_body(abort["entry"])
        snippet = _around(body, "mission_win_result")
        if snippet == _clip(body) and "mission_win_result" not in body:
            snippet = _clip(body) if body.strip() else "(空响应体)"
        boundary = (
            "下一条 event=start: %s" % _raw_line(next_start["raw"], 200)
            if next_start is not None
            else "之后无 event=start（到文件末尾）"
        )
        detail = (
            "发现 %d 条胜利后的 [resp] Mission/abortMission（检查了 %d 条 event=win）；"
            "win 原文: %s；%s；abort 原文: [resp %s] Mission/abortMission %s"
            % (
                len(hits),
                checked,
                _raw_line(win["raw"], 260),
                boundary,
                abort["ts"],
                snippet,
            )
        )
        return False, detail

    win = wins[0][1]
    detail = (
        "battle_settle.log 共 %d 条 event=win；逐条检查其后至下一条 event=start 的区间，"
        "mission_bodies.log 中 0 条 [resp] Mission/abortMission。win 原文: %s"
        % (len(wins), _raw_line(win["raw"], 300))
    )
    return True, detail


def check_h5(bs_events):
    if bs_events is None:
        return None, "H5: 缺少 battle_settle.log（修复后才有），无法判读胜利结算端点"

    wins = [e for e in bs_events if e["event"] == "win"]
    if not wins:
        return None, "H5: battle_settle.log 无 event=win，无法判读胜利结算端点"

    bad = [e for e in wins if not _is_start_turn(e["endpoint"])]
    if bad:
        first = bad[0]
        detail = (
            "发现 %d/%d 条 event=win 的 endpoint 不是 Mission/startTurn；原文: %s"
            % (len(bad), len(wins), _raw_line(first["raw"], 340))
        )
        return False, detail

    detail = (
        "battle_settle.log 共 %d 条 event=win，endpoint 全部为 Mission/startTurn；"
        "原文: %s" % (len(wins), _raw_line(wins[0]["raw"], 300))
    )
    return True, detail


def _session_groups(bs_events):
    """按 event=start 分隔的会话分「同一局」，mid 只作标签。

    同一 mid 重开一局时不会把两局事件混在一起；mid 缺失也能按 start 边界分组。
    """
    groups = {}
    order = []
    session_id = 0
    current_mid = None
    for idx, event in enumerate(bs_events):
        if event["event"] == "start":
            session_id += 1
            current_mid = event["mid"] or None
        elif event["mid"]:
            current_mid = event["mid"]
        mid = event["mid"] or current_mid
        key = ("mid", mid, session_id) if mid else ("session", session_id)
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append((idx, event))
    return [(key, groups[key]) for key in order]


def _session_label(key):
    if key[0] == "mid":
        return "mid=%s/session=%s" % (key[1], key[2])
    return "session=%s" % key[1]


def check_h6(bs_events):
    if bs_events is None:
        return None, "H6: 缺少 battle_settle.log（修复后才有），无法判读合围与判胜的先后"

    surrounds = [e for e in bs_events if e["event"] == "surround"]
    if not surrounds:
        return None, "H6: battle_settle.log 无 event=surround，无法判读合围与判胜的先后"

    evaluated = 0
    no_win_sessions = []
    failures = []
    sample_surround = None
    sample_win = None

    for key, items in _session_groups(bs_events):
        session_surrounds = [(idx, e) for idx, e in items if e["event"] == "surround"]
        session_wins = [(idx, e) for idx, e in items if e["event"] == "win"]
        if not session_surrounds:
            continue
        if not session_wins:
            no_win_sessions.append(_session_label(key))
            continue
        evaluated += 1
        first_win_idx, first_win = session_wins[0]
        if sample_surround is None:
            sample_surround = session_surrounds[0][1]
            sample_win = first_win
        before = [
            (sur_idx, sur) for sur_idx, sur in session_surrounds if sur_idx < first_win_idx
        ]
        after = [
            (sur_idx, sur) for sur_idx, sur in session_surrounds if sur_idx > first_win_idx
        ]
        if not before:
            failures.append((key, "before", session_surrounds[0][1], first_win))
        elif after:
            failures.append((key, "after", after[0][1], first_win))

    if failures:
        key, kind, surround, win = failures[0]
        if kind == "after":
            verdict = "event=surround 行出现在 event=win 行之后（判胜后仍在结算合围）"
        else:
            verdict = "event=win 之前没有 event=surround（合围未先于判胜）"
        detail = (
            "%s: %s；win 原文: %s；surround 原文: %s"
            % (
                _session_label(key),
                verdict,
                _raw_line(win["raw"], 260),
                _raw_line(surround["raw"], 260),
            )
        )
        return False, detail

    if evaluated == 0:
        return (
            None,
            "H6: 有 event=surround 但同一局无 event=win，无法比较先后"
            + ("（%s）" % "、".join(no_win_sessions) if no_win_sessions else ""),
        )

    detail = (
        "battle_settle.log 中 %d 局同时含 surround 与 win，surround 行均先于 win 行；"
        "原文: %s | %s"
        % (
            evaluated,
            _raw_line(sample_surround["raw"], 220),
            _raw_line(sample_win["raw"], 220),
        )
    )
    return True, detail


# ---------------------------------------------------------------------------
# 报告组装
# ---------------------------------------------------------------------------


def analyze(evidence_dir):
    checks = []
    skipped = []

    def add(check_id, name, result):
        passed, detail = result
        if passed is None:
            skipped.append(detail)
            return
        checks.append(
            {"id": check_id, "name": name, "pass": bool(passed), "detail": detail}
        )

    add("H1", "结束回合响应不带胜利结果", check_h1(evidence_dir))

    mb_path = os.path.join(evidence_dir, "mission_bodies.log")
    mb_entries = parse_mission_bodies(mb_path) if os.path.isfile(mb_path) else None
    add("H2", "敌方回合开始响应不带胜利结果", check_h2(mb_entries))

    bs_path = os.path.join(evidence_dir, "battle_settle.log")
    bs_events = parse_battle_settle(bs_path) if os.path.isfile(bs_path) else None

    add("H4", "胜利之后不再终止作战", check_h4(bs_events, mb_entries))
    add("H5", "胜利只在回合开始结算", check_h5(bs_events))
    add("H6", "合围先于判胜", check_h6(bs_events))

    ok = all(item["pass"] for item in checks)
    return {"ok": ok, "checks": checks, "skipped": skipped}


def print_human(report, evidence_dir):
    print("证据目录: %s" % evidence_dir)
    print()
    print("%-4s %-6s %s" % ("ID", "结果", "硬指标"))
    print("%-4s %-6s %s" % ("--", "------", "----------------------------------------"))
    for item in report["checks"]:
        print(
            "%-4s %-6s %s"
            % (item["id"], "PASS" if item["pass"] else "FAIL", item["name"])
        )
        print("     证据: %s" % item["detail"])
    if not report["checks"]:
        print("(无已判读指标)")
    if report["skipped"]:
        print()
        print("未判读:")
        for note in report["skipped"]:
            print("  - %s" % note)
    print()
    print("结论: %s" % ("PASS" if report["ok"] else "FAIL"))


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="判读战斗硬指标 H1/H2/H4/H5/H6（只读证据目录，缺文件记 skipped）"
    )
    parser.add_argument("--dir", required=True, help="证据目录")
    parser.add_argument("--json", action="store_true", help="只打印一个 JSON 对象")
    args = parser.parse_args(argv)

    evidence_dir = os.path.abspath(args.dir)
    if not os.path.isdir(evidence_dir):
        sys.stderr.write("证据目录不存在: %s\n" % evidence_dir)
        return 2

    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

    report = analyze(evidence_dir)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print_human(report, evidence_dir)
    return 0


if __name__ == "__main__":
    sys.exit(main())
