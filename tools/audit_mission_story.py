"""剧情/任务显示审计（只读）。

检查项：
  1. STC 5016 每个任务的 mission_describe / mission_tip / guide_cdn /
     draw_event_s_id / win_type / win_step / lose_type 字段；
  2. draw_event_s_id 按 `;`（兼容 `,`/`|`）拆分后，每个 id 是否存在于
     server/data/stc/draw_event_info.json；
  3. 本地化文本：从 data/cdn/android3060/*assettexttable.ab 的 `mission`
     TextAsset 读取（UnityPy），对 key 做 MISSING / EMPTY 标记；
     **不猜文案、不自动补文本**；
  4. L1 server/content/player/l1.json 的 mission_with_user_info /
     mission_key_with_user_info / mission_guide_info 重复/缺失/类型检查；
     5016 里未解锁的任务只记「无进度」，不算错误；
  5. 单列服务端剧情数据缺口：handlers.py 的 Mission/drawEvent 恒返回 []。

输出：
  docs/MISSION_STORY_AUDIT.md
  server/data/mission_story_audit.json

脚本只读；不修改 L1/STC/客户端资源。
"""
import glob
import json
import os
from collections import Counter
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STC = ROOT / "server" / "data" / "stc"
L1 = ROOT / "server" / "content" / "player" / "l1.json"
TEXT_AB = ROOT / "server" / "data" / "cdn" / "android3060" / \
    "7e2f43c11be5882912e64c4708df74aeassettexttable.ab"
OUT_MD = ROOT / "docs" / "MISSION_STORY_AUDIT.md"
OUT_JSON = ROOT / "server" / "data" / "mission_story_audit.json"


def load_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return default


def split_ids(text):
    out = []
    for part in str(text or "").replace("|", ";").replace(",", ";").split(";"):
        part = part.strip()
        if part and part not in ("0", "-1"):
            out.append(part)
    return out


def load_mission_text():
    """assettexttable.ab 的 mission TextAsset → {key: text}。失败回 {}。"""
    try:
        import UnityPy  # noqa: WPS433
    except ImportError:
        return {}, "UnityPy 不可用"
    if not TEXT_AB.exists():
        return {}, "缺少 %s" % TEXT_AB
    try:
        env = UnityPy.load(str(TEXT_AB))
        for obj in env.objects:
            if obj.type.name != "TextAsset":
                continue
            data = obj.read()
            if getattr(data, "m_Name", "") != "mission":
                continue
            text = data.m_Script
            out = {}
            for line in text.replace("\r\n", "\n").split("\n"):
                if "," in line:
                    key, value = line.split(",", 1)
                    out[key] = value
            return out, ""
    except Exception as exc:  # noqa: BLE001
        return {}, "解析失败: %s" % exc
    return {}, "assettexttable.ab 里没有 mission TextAsset"


def main():
    stc5016 = load_json(STC / "5016.json", {}) or {}
    meta = load_json(STC / "_table_meta.json", {}) or {}
    draw_events = load_json(STC / "draw_event_info.json", []) or []
    l1 = load_json(L1, {}) or {}
    columns = (meta.get("5016") or {}).get("columns") or []
    rows = stc5016.get("rows") or []

    draw_ids = set()
    for row in draw_events:
        if isinstance(row, dict) and row.get("id") is not None:
            draw_ids.add(str(row.get("id")))
        elif isinstance(row, list) and row:
            draw_ids.add(str(row[0]))

    locale, locale_error = load_mission_text()

    def col(row, name):
        try:
            return row[columns.index(name)]
        except (ValueError, IndexError):
            return ""

    missions = []
    summary = {
        "missions": len(rows),
        "draw_event_missions": 0,
        "draw_event_missing_refs": 0,
        "desc_missing_key": 0, "desc_empty": 0,
        "tip_missing_key": 0, "tip_empty": 0,
        "guide_missing_key": 0, "guide_empty": 0,
        "name_missing_key": 0, "name_empty": 0,
        "win_type_missing_ref": 0, "lose_type_missing_ref": 0,
        "l1_mission_rows": 0, "l1_missions_without_row": 0,
        "l1_rows_unknown_mission": 0,
        "l1_duplicate_missions": 0,
        "issues": 0,
    }
    win_cfg_ids = set()
    for r in (load_json(STC / "5073.json", {}) or {}).get("rows") or []:
        if r:
            win_cfg_ids.add(str(r[0]))
    missing_win_refs = Counter()
    missing_lose_refs = Counter()

    for row in rows:
        if not row:
            continue
        mid = str(row[0])
        rec = {
            "mission_id": mid,
            "name_key": col(row, "name"),
            "mission_describe_key": col(row, "mission_describe"),
            "mission_tip_key": col(row, "mission_tip"),
            "guide_cdn_key": col(row, "guide_cdn"),
            "draw_event_s_id": col(row, "draw_event_s_id"),
            "win_type": col(row, "win_type"),
            "win_step": col(row, "win_step"),
            "lose_type": col(row, "lose_type"),
            "issues": [],
        }
        for field in ("name", "mission_describe", "mission_tip", "guide_cdn"):
            key = rec[field + "_key"] if field != "name" else rec["name_key"]
            if not str(key or "").strip():
                summary[("desc" if field == "mission_describe"
                         else "tip" if field == "mission_tip"
                         else "guide" if field == "guide_cdn"
                         else "name") + "_missing_key"] += 1
                rec["issues"].append("%s_key_empty" % field)
                continue
            if locale:
                if key not in locale:
                    summary[("desc" if field == "mission_describe"
                             else "tip" if field == "mission_tip"
                             else "guide" if field == "guide_cdn"
                             else "name") + "_missing_key"] += 1
                    rec["issues"].append("%s_locale_missing" % field)
                elif not locale[key].strip():
                    summary[("desc" if field == "mission_describe"
                             else "tip" if field == "mission_tip"
                             else "guide" if field == "guide_cdn"
                             else "name") + "_empty"] += 1
                    rec["issues"].append("%s_locale_empty" % field)
                else:
                    rec[field + "_text"] = locale[key]
        drefs = split_ids(rec["draw_event_s_id"])
        if drefs:
            summary["draw_event_missions"] += 1
            missing = [x for x in drefs if x not in draw_ids]
            rec["draw_event_ids"] = drefs
            if missing:
                rec["missing_draw_event_ids"] = missing
                summary["draw_event_missing_refs"] += len(missing)
                rec["issues"].append("draw_event_missing")
        for cond, bucket in (("win_type", missing_win_refs),
                             ("lose_type", missing_lose_refs)):
            for cid in split_ids(rec[cond]):
                if win_cfg_ids and cid not in win_cfg_ids:
                    bucket[cid] += 1
                    rec["issues"].append("%s_missing_%s" % (cond, cid))
        summary["issues"] += len(rec["issues"])
        missions.append(rec)

    summary["win_type_missing_ref"] = sum(missing_win_refs.values())
    summary["lose_type_missing_ref"] = sum(missing_lose_refs.values())

    # ---- L1 审计 ----
    mwu = l1.get("mission_with_user_info")
    l1_ids = []
    l1_dup = []
    l1_type_errors = []
    if isinstance(mwu, list):
        summary["l1_mission_rows"] = len(mwu)
        for i, r in enumerate(mwu):
            if not isinstance(r, dict):
                l1_type_errors.append("mission_with_user_info[%d] 不是对象" % i)
                continue
            mid = str(r.get("mission_id") or "")
            if not mid:
                l1_type_errors.append("mission_with_user_info[%d] 缺 mission_id" % i)
                continue
            l1_ids.append(mid)
        counts = Counter(l1_ids)
        l1_dup = sorted(k for k, v in counts.items() if v > 1)
        summary["l1_duplicate_missions"] = len(l1_dup)
        known = {r["mission_id"] for r in missions}
        l1_known = set(l1_ids)
        summary["l1_missions_without_row"] = len(
            [m for m in missions if m["mission_id"] not in l1_known])
        summary["l1_rows_unknown_mission"] = len(l1_known - known)
    else:
        l1_type_errors.append("mission_with_user_info 不是 list")

    key_info = l1.get("mission_key_with_user_info")
    guide_info = l1.get("mission_guide_info")
    l1_meta = {
        "mission_with_user_info_type": type(mwu).__name__,
        "mission_with_user_info_count": len(mwu) if isinstance(mwu, list) else None,
        "duplicate_mission_ids": l1_dup[:50],
        "missions_without_5016_row": summary["l1_rows_unknown_mission"],
        "5016_missions_without_l1_row": summary["l1_missions_without_row"],
        "mission_key_with_user_info_type": type(key_info).__name__,
        "mission_key_with_user_info_count": len(key_info)
        if hasattr(key_info, "__len__") else None,
        "mission_guide_info_type": type(guide_info).__name__,
        "mission_guide_info_count": len(guide_info)
        if hasattr(guide_info, "__len__") else None,
        "type_errors": l1_type_errors,
    }

    # ---- 服务端剧情数据缺口 ----
    handler_gap = {
        "route": "Mission/drawEvent",
        "behaviour": "恒返回 []",
        "missions_with_draw_event": summary["draw_event_missions"],
        "conclusion": "带 draw_event_s_id 的任务在服务端没有剧情抽奖/剧情入口数据；"
                      "本审计不臆造 draw event 内容。",
    }

    report = {
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "sources": {
            "stc5016": str(STC / "5016.json"),
            "draw_event_info": str(STC / "draw_event_info.json"),
            "l1": str(L1),
            "locale": str(TEXT_AB) if not locale_error else locale_error,
        },
        "summary": summary,
        "missing_win_type_refs": dict(missing_win_refs),
        "missing_lose_type_refs": dict(missing_lose_refs),
        "l1": l1_meta,
        "draw_event_handler": handler_gap,
        "missions": missions,
    }
    OUT_JSON.write_text(json.dumps(report, ensure_ascii=False,
                                   separators=(",", ":")), encoding="utf-8")

    lines = []
    lines.append("# 任务/剧情显示审计")
    lines.append("")
    lines.append("生成时间：%s  " % report["generated_at"])
    lines.append("数据源：`5016.json` / `draw_event_info.json` / `l1.json` / "
                 "`assettexttable.ab`（mission TextAsset）")
    lines.append("")
    lines.append("## 摘要")
    lines.append("")
    lines.append("| 项 | 数量 |")
    lines.append("| --- | ---: |")
    lines.append("| 5016 任务数 | %d |" % summary["missions"])
    lines.append("| 带 draw_event_s_id 的任务 | %d |" % summary["draw_event_missions"])
    lines.append("| draw event 缺失引用 | %d |" % summary["draw_event_missing_refs"])
    lines.append("| mission_describe 缺 key / 空文本 | %d / %d |"
                 % (summary["desc_missing_key"], summary["desc_empty"]))
    lines.append("| mission_tip 缺 key / 空文本 | %d / %d |"
                 % (summary["tip_missing_key"], summary["tip_empty"]))
    lines.append("| guide_cdn 缺 key / 空文本 | %d / %d |"
                 % (summary["guide_missing_key"], summary["guide_empty"]))
    lines.append("| mission name 缺 key / 空文本 | %d / %d |"
                 % (summary["name_missing_key"], summary["name_empty"]))
    lines.append("| win_type 缺失引用 | %d |" % summary["win_type_missing_ref"])
    lines.append("| lose_type 缺失引用 | %d |" % summary["lose_type_missing_ref"])
    lines.append("| L1 mission_with_user_info 行数 | %d |"
                 % summary["l1_mission_rows"])
    lines.append("| L1 重复 mission_id | %d |" % summary["l1_duplicate_missions"])
    lines.append("")
    if locale_error:
        lines.append("> 本地化表未解析：%s（只做 key 级检查）。" % locale_error)
        lines.append("")
    lines.append("## 服务端剧情数据缺口")
    lines.append("")
    lines.append("- `Mission/drawEvent` 当前恒返回 `[]`（%s）。"
                 % handler_gap["behaviour"])
    lines.append("- %d 个任务带 `draw_event_s_id`，因此这些任务的剧情抽奖/剧情"
                 "入口数据在服务端为空。" % handler_gap["missions_with_draw_event"])
    lines.append("- 本审计不猜文案、不补 draw event 内容。")
    lines.append("")
    lines.append("## L1")
    lines.append("")
    lines.append("- `mission_with_user_info`: %s，%s 行"
                 % (l1_meta["mission_with_user_info_type"],
                    l1_meta["mission_with_user_info_count"]))
    lines.append("- `mission_key_with_user_info`: %s，%s 项"
                 % (l1_meta["mission_key_with_user_info_type"],
                    l1_meta["mission_key_with_user_info_count"]))
    lines.append("- `mission_guide_info`: %s，%s 项"
                 % (l1_meta["mission_guide_info_type"],
                    l1_meta["mission_guide_info_count"]))
    lines.append("- 5016 有但 L1 无进度的任务只记为「未解锁/无进度」，不算错误：%d"
                 % summary["l1_missions_without_row"])
    lines.append("- L1 有但 5016 无对应任务行的记录：%d"
                 % summary["l1_rows_unknown_mission"])
    if l1_meta["type_errors"]:
        lines.append("- 类型/结构错误：%d 条（见 JSON）"
                     % len(l1_meta["type_errors"]))
    lines.append("")
    lines.append("## 问题明细（按任务）")
    lines.append("")
    problem = [m for m in missions if m["issues"]]
    lines.append("有标记的任务：%d / %d。" % (len(problem), len(missions)))
    lines.append("")
    lines.append("| mission_id | name | issues |")
    lines.append("| --- | --- | --- |")
    for m in problem[:300]:
        lines.append("| %s | %s | %s |"
                     % (m["mission_id"], m.get("name_key", ""),
                        ", ".join(m["issues"])))
    if len(problem) > 300:
        lines.append("")
        lines.append("（仅显示前 300 条；完整明细见 "
                     "`server/data/mission_story_audit.json`。）")
    lines.append("")
    lines.append("## 抽查")
    lines.append("")
    for mid in ("151", "117", "131"):
        m = next((x for x in missions if x["mission_id"] == mid), None)
        if not m:
            continue
        lines.append("- %s: name=%s; describe=%r; tip=%r; guide=%r"
                     % (mid, m.get("name_text") or m.get("name_key"),
                        m.get("mission_describe_text", ""),
                        m.get("mission_tip_text", ""),
                        m.get("guide_cdn_text", "")))
    OUT_MD.parent.mkdir(parents=True, exist_ok=True)
    OUT_MD.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("wrote %s" % OUT_MD)
    print("wrote %s" % OUT_JSON)
    print("summary: %s" % json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
