#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""E4：给 30 个没有 mall_info.gift 行的 source1 皮肤补商城行。

背景（docs/INDEX_SKIN_CONTRACT.md §7.1/§7.2 复核 2026-10-31）：
  * 商城目录是**服务端下发**的：Mall/staticTables 用 stc("mall_info") 逐行
    生成 mall_list（type=9 除外，客户端 CreateGood 必炸），所以只要在
    server/data/stc/mall_info.json 补行，客户端商城就能查到。
  * 219 个 skin_source==1 皮肤里 189 个的 5087 皮肤礼物已被 mall_info 出售；
    30 个没有（207/209/210/546-549/587-594/8602/8603/10001/10004/10005/
    10007/10008/10902/11206/11609/50001-50005）。
  * 这 30 个皮肤在 5087 各有且仅有一个同名 gift 行（gift id == skin id）。

补行规则（对齐现有 type=8 皮肤礼包行，如 id 128/138-140）：
  id 99101..99130（现有最大 99007，不冲突）；type=8；
  event_code=dailyGiftbag、classification_id=3003、quota=2001（202 行皮肤
  礼物全同款）；gift="<giftid>-1"；gemprice=2588（3003 类最常见价位）；
  item_ids 空（不夹带，最小改动）；icon 空（2904 行同款，避免缺资源）；
  其余数值列 0 / 字符串列空。

用法：
    python tools/_e4_add_mall_skin_gifts.py --dry   # 只打印
    python tools/_e4_add_mall_skin_gifts.py         # 写盘（自动备份 .bak_e4）
"""
import json
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SERVER = HERE.parent / "server"
MALL = SERVER / "data" / "stc" / "mall_info.json"
GIFT = SERVER / "data" / "stc" / "5087.json"

UNCOVERED = [207, 209, 210, 546, 547, 548, 549,
             587, 588, 589, 590, 591, 592, 593, 594,
             8602, 8603, 10001, 10004, 10005, 10007, 10008,
             10902, 11206, 11609, 50001, 50002, 50003, 50004, 50005]

TEMPLATE = {
    "type": "8", "sort": "0", "item_ids": "", "gem": "0",
    "mp": "0", "ammo": "0", "mre": "0", "part": "0", "bp_pay": "0",
    "skin": "0", "gemprice": "2588", "original_price": "0",
    "pointprice": "0", "if_cheap": "0", "quota": "2001",
    # giftbag_name 必须与现有 4609 行同构：全表唯一格式 = "mall-100<id>"
    # （如 128→mall-10000128、30016→mall-10030016、99001→mall-10099001）。
    # round1 g7 实机：商城首次进入 MallGoodController.UpdateGoodUI 每行级
    # NRE 4375 次；本脚本首版漏了该键（全表唯一缺键的 30 行就是 E4 新行），
    # 补齐后与基线行 schema 完全一致。
    "giftbag_name": "",
    "event_code": "dailyGiftbag", "icon": "", "daily_quota": "0",
    "tips": "", "discount": "1.00", "sale_starttime": "0",
    "sale_endtime": "0", "label": "0", "prize_id": "0", "pay_type": "0",
    "itemprice": "0", "on_sale_days": "0", "price_up": "0",
    "classification_id": "3003", "description": "",
    "special_daily_quota": "0", "increasing_price": "",
}


def main():
    dry = "--dry" in sys.argv
    mall = json.loads(MALL.read_text(encoding="utf-8"))
    gift_rows = json.loads(GIFT.read_text(encoding="utf-8"))["rows"]
    skin_of_gift = {str(r[0]): int(r[6] or 0) for r in gift_rows}
    sold = set()
    for m in mall:
        g = str(m.get("gift") or "")
        if g:
            sold.add(g.split("-")[0])
    ids = {str(m.get("id")) for m in mall}
    # 幂等补丁：首版已写入的 99101..99130 缺 giftbag_name，按 mall-100<id> 补齐
    # （全表其余 4609 行都有该键，格式一致）。
    patched = 0
    for m in mall:
        mid = str(m.get("id") or "")
        if mid.startswith("991") and len(mid) == 5 and not m.get("giftbag_name"):
            m["giftbag_name"] = "mall-100%s" % mid
            patched += 1
    if patched:
        print("回填 giftbag_name: %d 行" % patched)
    next_id = 99101
    added = []
    for sid in UNCOVERED:
        gifts = [g for g, sk in skin_of_gift.items() if sk == sid]
        if len(gifts) != 1:
            print("!! skin %s: 5087 gift rows = %r（应恰 1 个），跳过"
                  % (sid, gifts))
            continue
        gid = gifts[0]
        if gid in sold:
            print("!! skin %s: gift %s 已在售，跳过" % (sid, gid))
            continue
        while str(next_id) in ids:
            next_id += 1
        row = dict(TEMPLATE)
        row["id"] = str(next_id)
        row["gift"] = "%s-1" % gid
        row["giftbag_name"] = "mall-100%s" % row["id"]
        ids.add(row["id"])
        added.append(row)
        next_id += 1
    print("待补 %d 行:" % len(added))
    for r in added:
        print("  id=%s gift=%s skin=%s" % (r["id"], r["gift"],
                                           skin_of_gift[r["gift"].split("-")[0]]))
    if dry:
        print("dry run，不写盘")
        return 0
    if not added and not patched:
        print("没有需要补的行")
        return 0
    bak = MALL.with_suffix(".json.bak_e4")
    if not bak.exists():
        shutil.copyfile(MALL, bak)
        print("备份 -> %s" % bak)
    mall.extend(added)
    MALL.write_text(json.dumps(mall, ensure_ascii=False), encoding="utf-8")
    print("已写入 新增 %d 行 / giftbag_name 回填 %d 行 -> %s（共 %d 行）"
          % (len(added), patched, MALL, len(mall)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
