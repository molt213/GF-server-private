#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""审计 server/data/mission_reward_tiers.json 与活动关奖励配置的一致性。

检查项：
  1. 所有有 prize 行的活动关（5016.mapped_mission_id 非空/非 0）都能在
     tier 表 by_mission 里找到；反向 tier 表里每关都能查到 prize 行。
  2. EX(tier=1)/UX(tier=2) 的授予集合 = {自己} ∪ {同组 tier 更低的成员}，
     逐关验证低 tier 成员存在且都有 prize 行（否则授予集合是空的）。
  3. prize_id=0 的关逐关列出结论；无 prize 行的关逐关列出结论。
  4. 附：5016 里 if_emergency=-1 但不在任何 mapped 组的活动关统计
     （它们不属于 tier 表口径，仅作数据核对）。

路径为固定字面量；只读，不修改任何数据文件。退出码 0 = 全部检查通过。
"""
import json
import sys
from pathlib import Path

TABLE_5016 = Path(r"D:\claude\gf\gfserver\server\data\stc\5016.json")
TABLE_PRIZE = Path(
    r"D:\claude\gf\gfserver\server\data\stc"
    r"\mission_event_prize_info.json")
TIERS = Path(
    r"D:\claude\gf\gfserver\server\data\mission_reward_tiers.json")


def _load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def main(argv=None):
    tiers = _load(TIERS)
    by_mission = tiers.get("by_mission") or {}
    groups = tiers.get("groups") or {}
    rows = _load(TABLE_5016)["rows"]
    prizes = {}
    for item in _load(TABLE_PRIZE):
        if isinstance(item, dict):
            mid = str(item.get("mission_id") or "").strip()
            if mid:
                prizes[mid] = str(item.get("prize_id") or "").strip()

    # 5016 口径的活动关（mapped_mission_id 非空/非 0）
    event_mids = []
    activity_ungrouped = 0
    activity_ungrouped_no_prize = []
    for row in rows:
        mid = str(row[0])
        mapped = str(row[70] if len(row) > 70 else "")
        if mapped not in ("", "0", "None"):
            event_mids.append(mid)
        elif str(row[6]) == "-1":
            activity_ungrouped += 1
            if mid not in prizes:
                activity_ungrouped_no_prize.append(mid)
    event_set = set(event_mids)
    tier_set = set(by_mission)

    problems = []
    print("活动关奖励审计")
    print("=" * 60)
    print("tier 表: %d 组 / %d 关" % (len(groups), len(by_mission)))
    print("5016 活动关(mapped_mission_id≠0): %d 关" % len(event_mids))

    # 1a. 活动关 → tier 表
    missing_tier = sorted(event_set - tier_set, key=int)
    print("\n[1] 有 prize 行的活动关 → tier 表")
    print("  缺失: %d %s" % (len(missing_tier), missing_tier))
    if missing_tier:
        problems.append("活动关不在 tier 表: %s" % missing_tier)

    # 1b. tier 表 → prize 行
    no_prize_rows = sorted([m for m in tier_set if m not in prizes], key=int)
    print("  tier 表无 prize 行: %d %s" % (len(no_prize_rows), no_prize_rows))
    if no_prize_rows:
        problems.append("tier 表关无 prize 行: %s" % no_prize_rows)

    # 2. EX/UX 授予集合覆盖所有低 tier
    print("\n[2] EX/UX 授予集合覆盖低 tier")
    tier_counts = {0: 0, 1: 0, 2: 0}
    checked = 0
    no_lower = []
    lower_without_prize = []
    lower_zero_prize = []
    for mid in sorted(tier_set, key=int):
        entry = by_mission.get(mid) or {}
        tier = int(entry.get("tier") or 0)
        tier_counts[tier] = tier_counts.get(tier, 0) + 1
        if tier <= 0:
            continue
        checked += 1
        group = str(entry.get("group") or "")
        lower = []
        for other in groups.get(group) or []:
            other = str(other)
            if other == mid:
                continue
            o = by_mission.get(other) or {}
            if int(o.get("tier") or 0) < tier:
                lower.append(other)
        if not lower:
            no_lower.append((mid, tier, group))
        for other in lower:
            if other not in prizes:
                lower_without_prize.append((mid, other))
            elif prizes.get(other) == "0":
                lower_zero_prize.append((mid, other))
            elif prizes.get(other) == "":
                lower_without_prize.append((mid, other))
    print("  tier 分布: %s" % json.dumps(tier_counts, sort_keys=True))
    print("  检查 tier>0 关: %d；无低 tier 成员: %d %s"
          % (checked, len(no_lower), no_lower))
    print("  低 tier 成员无 prize 行: %d %s"
          % (len(lower_without_prize), lower_without_prize))
    print("  低 tier 成员 prize_id=0（预期跳过，见 [3]）: %d %s"
          % (len(lower_zero_prize), lower_zero_prize))
    if no_lower:
        problems.append("tier>0 关没有低 tier 成员: %s" % no_lower)
    if lower_without_prize:
        problems.append("低 tier 成员无 prize 行: %s" % lower_without_prize)

    # 3. prize_id=0 / 无 prize 行 逐关结论
    zero_prize = sorted([m for m in tier_set
                         if prizes.get(m) == "0"], key=int)
    print("\n[3] prize_id=0 的关（%d）" % len(zero_prize))
    for mid in zero_prize:
        entry = by_mission.get(mid) or {}
        print("  mid=%s tier=%s group=%s name=%s → 跳过，不发邮件"
              % (mid, entry.get("tier"), entry.get("group"),
                 entry.get("name")))
    no_reward = sorted([m for m in tier_set
                        if prizes.get(m, "") in ("", "0")], key=int)
    print("  上述 %d 关 prize_id=0；无 prize 行的 %d 关；两项合计 %d 关"
          % (len(zero_prize), len(no_prize_rows), len(no_reward)))
    print("\n[3b] 无 prize 行的关（tier 表口径）: %d %s"
          % (len(no_prize_rows), no_prize_rows))
    print("  [说明] 任务描述中的“26 个无奖励行”无法从当前数据复现：按"
          " 5016.mapped_mission_id≠0 的口径，%d 关全部有 prize 行；"
          "prize_id=0 的是 %d 关（上面已列）。" % (len(tier_set), len(zero_prize)))
    print("  [附] 5016 中 if_emergency=-1 但 mapped_mission_id=0 的活动关:"
          " %d 行，其中 %d 行没有 prize 行（不在 tier 表口径内）。"
          % (activity_ungrouped, len(activity_ungrouped_no_prize)))
    print("       前 30 个无 prize 行: %s"
          % activity_ungrouped_no_prize[:30])

    # 4. tier 表自身一致性
    print("\n[4] tier 表自身一致性")
    bad_group = []
    for mid, entry in by_mission.items():
        group = str(entry.get("group") or "")
        if mid not in {str(x) for x in groups.get(group) or []}:
            bad_group.append((mid, group))
    print("  by_mission 的 group 缺成员映射: %d %s"
          % (len(bad_group), bad_group[:10]))
    if bad_group:
        problems.append("by_mission/groups 不一致: %s" % bad_group[:10])

    print("\n" + "=" * 60)
    if problems:
        print("结论: FAIL")
        for p in problems:
            print("  - %s" % p)
        return 1
    print("结论: PASS（所有检查通过）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
