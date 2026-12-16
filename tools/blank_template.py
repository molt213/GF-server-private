#!/usr/bin/env python3
"""把 official_template.json 从「导出者存档切片」改写成中性空态。

背景
----
tools/savepack/official_template.json 的 32 个本地移植专有键原本是早期本地移植
l1（user_id=1000001）的切片：20 键与 save-2184747-20261112.gfsave.zip
逐字节相同，12 键只有时间戳差异。把它当模板导出，会把导出者自己的家具、
预设实例 id、灰域进度、战令/兵棋/宿舍/咖啡店进度一起塞进别人的存档。
（2026-12-15 新增 `quest_progress` / `battle_exp_log` 两个空账本键，模板共 34 键。）

本工具只做一件事：**按处置表把值改空，键名一个不删、类型一个不改**。
真正的家具重建（按目标号 furniture_collect_info 生成 N 行）不在这里做，
那是导出管线 sanitize 环节的职责；这里只保证模板本身是中性空态。

用法::

    python tools/blank_template.py            # 改写 + 读回打印
    python tools/blank_template.py --dry-run  # 只打印，不落盘

幂等：连跑两次，第二次写出的字节与第一次完全一致。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
TEMPLATE = HERE / "savepack" / "official_template.json"

# 处置表：键 -> (目标值, 期望类型名)。
# 类型名是硬约束 —— 服务端对空态有类型要求，写成错类型会让请求 500：
#   dorm_build_coin 必须 dict、battlepass_with_user 必须 list、
#   battlepass_pt_base 必须 dict（见任务说明「服务端空态类型约束」）。
DISPOSITION = {
    # 1) 家具：模板里 3205 行是导出者的收藏。置空；重建在 sanitize 里按
    #    目标号自己的 furniture_collect_info 生成，这里不能留半份假数据。
    #    注意：留空是安全的（collect_info 为空 = 目标号真没家具），
    #    但**导出管线**不能给有家具的号留空，否则会触发 handlers
    #    _ensure_furniture 生成 2544 行默认家具并覆盖 collect_info。
    "furniture_with_user_info": ([], "list"),
    "furniture_id_seq": (0, "int"),
    # 2) 预设/技能槽：带 gun_with_user_id / sangvis_with_user_id /
    #    equips.equipN 实例 id，normalize 只改行级 user_id，碰不到这些嵌套
    #    实例 id，跨号必错。squad_skill_slot 服务端无消费点（死键）。
    "equip_preset_info": ([], "list"),
    "sangvis_preset_info": ([], "list"),
    "squad_skill_slot": ({}, "dict"),
    # 3) 灰域：进度绑 cycle/map，跨号不可迁移（协议限制）。
    #    三个键必须一起空 —— daily_data._install_run 只要发现任一为空就会
    #    重建并清掉 completed_spots，留一半只会得到自相矛盾的状态。
    #    daily_status_with_user_info 不在 34 键里（它属于官方 83 键），
    #    本工具遇到缺失只报告、不新增。
    "daily_cycle": ({}, "dict"),
    "daily_map_with_user_info": ([], "list"),
    "daily_status_with_user_info": ({}, "dict"),
    "daily_map_route_with_user_info": ({}, "dict"),
    "daily_point_claimed": ({}, "dict"),
    "daily_first_clear": ({}, "dict"),
    "daily_exmission_log": ([], "list"),
    "daily_event_state": ({}, "dict"),
    # 4) 战令
    "battlepass_with_user": ([], "list"),
    "battlepass_pt_item": ({}, "dict"),
    "battlepass_pt_base": ({}, "dict"),
    # 5) 兵棋：服务端会补默认 8 人 / 100 票
    "chess_team": ({}, "dict"),
    "chess_gasha_acquired": ([], "list"),
    "chess_ticket_daily": ({}, "dict"),
    # 6) 宿舍：dorm_spare_info 里有「复核房A」「复核B313」测试残留
    "dorm_spare_info": ({}, "dict"),
    "dorm_build_coin": ({}, "dict"),
    "dorm_build_coin_current_room": ("1", "str"),
    # 7) 咖啡店：comic 1-4 / pv 1-2 是导出者的解锁进度
    "coffeeshop_unlocked": ({}, "dict"),
    # 8) 黑卡：模板值 1 = 该号已领过；导出包给新号，必须清零。
    #    to_private 里也强制清零，两处一致。
    "blackcard_granted": (0, "int"),
}

# 必须保持空结构、但本来就已为空的键（键名不能删，值不能变）。
KEEP_EMPTY = {
    "_build_pending": "dict",
    "_equip_build_pending": "dict",
    "_fairy_build_pending": "dict",
    "event_prize_got": "dict",
    "event_score_prize_got": "dict",
    "friend_with_user_info": "list",
    "battle_exp_log": "dict",
    "quest_progress": "dict",
    "sangvis_duplicate_win": "dict",
    "sangvis_exchange_with_user": "dict",
    "sangvis_gasha_with_user": "dict",
}

# 导出者身份残留：改写后这些串在模板里必须 0 命中。
RESIDUE = ("1000001", "2184747", "419284751", "450429007", "11808446",
           "loc_openid", "复核")


def type_name(value) -> str:
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, int):
        return "int"
    if isinstance(value, float):
        return "float"
    if isinstance(value, str):
        return "str"
    if isinstance(value, list):
        return "list"
    if isinstance(value, dict):
        return "dict"
    return type(value).__name__


def scale(value) -> str:
    """规模：容器给长度，标量给值。"""
    if isinstance(value, (list, dict)):
        return "len=%d" % len(value)
    if isinstance(value, str):
        return "len=%d %r" % (len(value), value)
    return repr(value)


def load(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SystemExit("读不了模板 %s：%s" % (path, exc))
    if not isinstance(data, dict) or not data:
        raise SystemExit("模板不是非空 dict：%s" % path)
    return data


def apply_disposition(data: dict) -> tuple:
    """就地改值，返回 (改动列表, 缺失键列表, 类型冲突列表)。"""
    changed, missing, conflicts = [], [], []
    for key, (target, want) in DISPOSITION.items():
        if key not in data:
            missing.append((key, want))
            continue
        cur = data[key]
        got = type_name(cur)
        # 类型守卫：模板里的现有类型必须与处置表声明的一致，
        # 否则说明模板结构已经变了，直接报冲突而不是盲目覆盖。
        if got != want:
            conflicts.append((key, want, got))
            continue
        if cur != target:
            changed.append((key, scale(cur), scale(target)))
        data[key] = target
    return changed, missing, conflicts


def check_keep_empty(data: dict) -> list:
    bad = []
    for key, want in KEEP_EMPTY.items():
        if key not in data:
            bad.append((key, want, "缺失"))
            continue
        got = type_name(data[key])
        if got != want:
            bad.append((key, want, got))
        elif len(data[key]) != 0:
            bad.append((key, "空 " + want, "%s len=%d" % (got, len(data[key]))))
    return bad


def residue_hits(text: str) -> dict:
    return {s: text.count(s) for s in RESIDUE if s in text}


def dump(data: dict) -> str:
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"))


def print_table(data: dict, before: dict) -> None:
    print("%-32s %-6s %-14s %s" % ("key", "type", "size", "changed"))
    print("-" * 78)
    for key in data:
        cur = data[key]
        note = ""
        if key in DISPOSITION:
            old = before.get(key)
            note = ("%s -> %s" % (scale(old), scale(cur))
                    if old != cur else "(already blank)")
        elif key in KEEP_EMPTY:
            note = "(kept empty)"
        print("%-32s %-6s %-14s %s"
              % (key, type_name(cur), scale(cur), note))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dry-run", action="store_true", help="只打印，不写回")
    ap.add_argument("--path", default=str(TEMPLATE), help="模板路径")
    args = ap.parse_args(argv)

    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass

    path = Path(args.path)
    before_bytes = path.stat().st_size
    data = load(path)
    before = json.loads(json.dumps(data))  # 深拷贝一份做对比
    keys_before = list(data.keys())

    print("模板：%s" % path)
    print("改前：%d 字节，%d 键" % (before_bytes, len(data)))
    print()

    changed, missing, conflicts = apply_disposition(data)
    bad_empty = check_keep_empty(data)

    # 键名集合必须一字不变
    if list(data.keys()) != keys_before:
        raise SystemExit("键名集合被改动了：%r -> %r"
                         % (keys_before, list(data.keys())))
    if conflicts:
        for key, want, got in conflicts:
            print("类型冲突：%s 期望 %s，实际 %s（未改动）" % (key, want, got))
        raise SystemExit("有 %d 个键类型与处置表不符，拒绝写回" % len(conflicts))
    if bad_empty:
        for key, want, got in bad_empty:
            print("应保持空：%s 期望 %s，实际 %s" % (key, want, got))
        raise SystemExit("有 %d 个键不是预期的空结构，拒绝写回" % len(bad_empty))

    text = dump(data)
    # 自检：写出的串必须能原样 loads 回来
    if json.loads(text) != data:
        raise SystemExit("序列化自检失败：json.loads 结果与原 dict 不一致")

    print("本次改动 %d 键：" % len(changed))
    for key, old, new in changed:
        print("  %-32s %s -> %s" % (key, old, new))
    if missing:
        print()
        print("处置表里但模板中不存在的键（不新增，属于官方 83 键）：")
        for key, want in missing:
            print("  %-32s 期望 %s —— 跳过" % (key, want))
    print()

    if not args.dry_run:
        path.write_text(text, encoding="utf-8")

    # 读回：重新从磁盘（或内存串）解析，逐键打印
    reread = json.loads(Path(path).read_text(encoding="utf-8")
                        if not args.dry_run else text)
    print("读回校验：json.loads 成功，%d 键" % len(reread))
    print()
    print_table(reread, before)
    print()

    hits = residue_hits(text)
    if hits:
        print("残留命中（应全为 0）：%s" % hits)
        return 1
    print("残留扫描：%s 全部 0 命中" % "、".join(RESIDUE))

    if not args.dry_run:
        after_bytes = path.stat().st_size
        print()
        print("改后：%d 字节（减少 %d 字节，%.1f%%）"
              % (after_bytes, before_bytes - after_bytes,
                 100.0 * (before_bytes - after_bytes) / before_bytes))
    else:
        print()
        print("dry-run：未写盘（预计 %d 字节）" % len(text.encode("utf-8")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
