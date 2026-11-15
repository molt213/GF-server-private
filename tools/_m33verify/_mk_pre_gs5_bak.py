# -*- coding: utf-8 -*-
"""从当前 handlers.py 还原出 G-S5 修改前的版本，落成 handlers.py.pre_gs5.bak。

三处块（_gift_favor/_gift_consume、dorm_gift_to_gun、dorm_gift_to_sangvis）分别
换回原文；每块必须恰好匹配 1 次才写盘。
"""
import pathlib

P = pathlib.Path(r"D:\claude\gf\gfserver\server\handlers.py")
PAIRS = []

PAIRS.append((
'''def _gift_favor(item_id):
    """5087 favor 列（第 5 列）。

    返回 None = **表里没有这件礼物**（调用方应拒绝：不要白送、也不要扣货）；
    返回 0 = 表里有这行但 favor 列是 0（合法口径，照常吃礼物）；表读不出来也回 None。"""
    try:
        table = stc("5087")
    except (OSError, ValueError):
        return None
    rows = table.get("rows") if isinstance(table, dict) else table
    for r in rows or []:
        if r and str(r[0]) == str(item_id):
            try:
                return int(r[4] or 0)
            except (TypeError, ValueError):
                return 0
    return None


def _gift_consume(d, item_id, num):
    """礼物库存扣减；库存不足/无该行/无 gift_with_user_info 键 → False 且**不改动**
    （不 setdefault、不写负数）。gift_with_user_info 行 {item_id, number}，实测
    2026-10-11：蛋奶草莓芝士 100003 在这里，不在 item_with_user_info。"""
    gifts = d.get("gift_with_user_info")
    if not isinstance(gifts, list):
        return False
    for r in gifts:
        if not isinstance(r, dict) or str(r.get("item_id")) != str(item_id):
            continue
        try:
            have = int(r.get("number") or 0)
            want = int(num)
        except (TypeError, ValueError):
            return False
        if have < want:
            return False
        r["number"] = str(have - want)
        return True
    return False
''',
'''def _gift_favor(item_id):
    """5087 favor 列（第 5 列）；表缺行回 0。"""
    try:
        table = stc("5087")
    except (OSError, ValueError):
        return 0
    rows = table.get("rows") if isinstance(table, dict) else table
    for r in rows or []:
        if r and str(r[0]) == str(item_id):
            try:
                return int(r[4] or 0)
            except (TypeError, ValueError):
                return 0
    return 0


def _gift_consume(d, item_id, num):
    """礼物库存扣减（gift_with_user_info 行 {item_id, number}，实测 2026-10-11：
    蛋奶草莓芝士 100003 在这里，不在 item_with_user_info）。"""
    for r in d.setdefault("gift_with_user_info", []) or []:
        if str(r.get("item_id")) == str(item_id):
            r["number"] = str(int(r.get("number") or 0) - int(num))
            return True
    return False
'''))

PAIRS.append((
'''def dorm_gift_to_gun(uid, req):
    """送礼好感（17:27 实抓 {item_id, gun_with_user_id, num, new}）。
    favor += 5087 favor 列 × num，封顶后仍扣道具。

    G-S5 加固（2026-10-12 复核）：
      · 参数解析包 try/except，脏参数（item_id='abc'、num='1.5'）回 {"status": 0}
        而不是 ValueError→HTTP 500；num<1 也拒绝（旧代码 max(1,·) 会把 num=0 当 1）；
      · 未知道具（5087 无该行）拒绝，不再静默成功；
      · **先扣库存再加好感**，库存不足/无 gift 行 → 回 {"status": 0} 且零改动
        （旧代码把库存写成负数、或行缺失时白送好感）；
      · 封顶仍扣礼物是**有意口径**（客户端 RequestGiveGiftToGun::SuccessJsonHandleData
        在 0x2e96b74 无条件 Gift::GetGift(-num) 本地扣减，不看响应；服务端不扣就会
        与本地计数脱勾），见 2026-10-12 反汇编。"""
    try:
        item_id = int(req.get("item_id") or 0)
        num = int(req.get("num") or 1)
    except (TypeError, ValueError):
        return {"status": 0}
    if num < 1:
        return {"status": 0}
    gun_key = str(req.get("gun_with_user_id") or "")
    favor = _gift_favor(item_id)
    if favor is None:
        return {"status": 0}
    add = favor * num

    def apply(d):
        gun = _gun_row_by_id(d, gun_key)
        if gun is None:
            return None
        if not _gift_consume(d, item_id, num):
            return None
        if add:
            _favor_add(gun, add)
        return gun
''',
'''def dorm_gift_to_gun(uid, req):
    """送礼好感（17:27 实抓 {item_id, gun_with_user_id, num, new}）。
    favor += 5087 favor 列 × num，封顶后扣道具。"""
    item_id = int(req.get("item_id") or 0)
    gun_key = str(req.get("gun_with_user_id") or "")
    num = max(1, int(req.get("num") or 1))
    add = _gift_favor(item_id) * num

    def apply(d):
        gun = _gun_row_by_id(d, gun_key)
        if gun is None:
            return None
        if add:
            _favor_add(gun, add)
        _gift_consume(d, item_id, num)
        return gun
'''))

PAIRS.append((
'''def dorm_gift_to_sangvis(uid, req):
    """铁血送礼（17:35 实抓 {user_id, item_id, sangvis_with_user_id, num}）。

    G-S5 加固同 dorm_gift_to_gun：脏参数/未知道具/库存不足 → {"status": 0} 且零改动；
    先扣库存再加好感；封顶仍扣礼物（客户端本地无条件扣减，服务端须同步）。"""
    try:
        item_id = int(req.get("item_id") or 0)
        num = int(req.get("num") or 1)
    except (TypeError, ValueError):
        return {"status": 0}
    if num < 1:
        return {"status": 0}
    sv_key = str(req.get("sangvis_with_user_id") or "")
    favor = _gift_favor(item_id)
    if favor is None:
        return {"status": 0}
    add = favor * num

    def apply(d):
        row = None
        for s in d.get("sangvis_with_user_info") or []:
            if str(s.get("id")) == sv_key:
                row = s
                break
        if row is None:
            return None
        if not _gift_consume(d, item_id, num):
            return None
        if add:
            _favor_add(row, add)
        return row
''',
'''def dorm_gift_to_sangvis(uid, req):
    """铁血送礼（17:35 实抓 {user_id, item_id, sangvis_with_user_id, num}）。"""
    item_id = int(req.get("item_id") or 0)
    sv_key = str(req.get("sangvis_with_user_id") or "")
    num = max(1, int(req.get("num") or 1))
    add = _gift_favor(item_id) * num

    def apply(d):
        row = None
        for s in d.get("sangvis_with_user_info") or []:
            if str(s.get("id")) == sv_key:
                row = s
                break
        if row is None:
            return None
        if add:
            _favor_add(row, add)
        _gift_consume(d, item_id, num)
        return row
'''))

src = P.read_text(encoding="utf-8")
out = src
for i, (new, old) in enumerate(PAIRS, 1):
    n = out.count(new)
    print("块 %d 匹配 %d 次" % (i, n))
    if n != 1:
        raise SystemExit("块 %d 不唯一，未写盘" % i)
    out = out.replace(new, old)
bak = P.with_name(P.name + ".pre_gs5.bak")
bak.write_text(out, encoding="utf-8")
print("已写", bak)
